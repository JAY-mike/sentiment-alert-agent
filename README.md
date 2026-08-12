# AI 舆情风险告警服务

这是一个面向单一监控主题的舆情风险分析系统。它抓取新闻、输出带原文证据的初判结果，并可由受控 Agent 或 LLM Judge 进行后续评审。

## 当前能力

- 中英文主题自动分流：主题包含中文时，RSS 使用 `zh-CN`，GNews 使用 `lang=zh`；其他主题使用英文源。
- 三种数据源：离线 `fixture`、Google News RSS 与 GNews REST API。
- 两种初判方式：确定性的规则基线，以及 OpenAI 兼容的结构化 LLM 初判。LLM 失败时会回退到规则。
- 结果保存原始证据、告警判断、风险等级、摘要、分析器与降级原因。
- 每次抓取分析都会生成可查询的 `WorkflowRun` 和阶段事件，统一以 `workflow_run_id` 关联抓取、去重、初判、告警、强模型升级和失败信息。
- 高风险结果在显式配置 `RESPONSE_MODEL` 后由强模型生成结构化应对建议；未配置时会记录跳过原因，不产生额外模型费用。
- 高风险告警会写入邮件 outbox；独立 worker 通过 SMTP 发送并持久化发送、重试或最终失败状态。未配置 SMTP 时只记录跳过原因，不会尝试发送。
- 应用启动时通过 Alembic 执行数据库迁移；迁移版本与业务表结构一起纳入代码管理。
- `POST /judges/results/{result_id}` 让 LLM Judge 对既有初判进行质量评审，返回 `pass` 或 `needs_review`、两项 1-5 分数和理由。Judge 不会自行创建告警。
- 本地开发使用 SQLite；Docker Compose 使用 MySQL、Redis、worker 和 Streamlit 前端。

## 可观测性

`WorkflowRun.id` 是每次分析的 `correlation_id`。每个阶段都生成一条持久化的 `WorkflowEvent`，并同步输出 JSON 行日志。事件数据包含阶段、耗时、风险等级、模型、token、降级原因或错误类型，但不记录正文和密钥。

- `fetch`、`deduplication`、`triage`、`alert`、`response_escalation`、`notification` 和 `workflow` 由分析流程或通知 worker 写入。
- Judge 通过结果关联到原工作流，写入 `judge started/completed/failed` 事件。
- Agent 的 `AgentTrace.input_data.correlation_id` 指向工作流；工作流的 `agent` 事件包含 `trace_id`，可继续查询每一步工具调用。
- 异步 `AnalysisJob` 在入队时就创建同 ID 的 `WorkflowRun`，因此 queued、running、retry、failed 和 completed 均共享同一 `correlation_id`。

邮件通知采用持久化 outbox：分析事务只创建 `pending` 的 `NotificationDelivery`，不会直接连接 SMTP；`run_notification_worker.py` 负责投递。每次排队、发送、重试和最终失败都会写入同一 `correlation_id` 的 `notification` 事件。

## 本地运行

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

如果 Windows 上的 Conda Python 已升级、旧虚拟环境报 `pydantic_core` 二进制扩展错误，可使用仓库提供的本地运行脚本：

```powershell
.\scripts\run_local.ps1 api -Port 8010
```

在另一终端启动测试前端：

```powershell
cd backend
.\.venv\Scripts\streamlit.exe run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

打开 `http://127.0.0.1:8501`。前端默认使用“规则基线（快速）”，适合验证抓取、落库、去重、告警和 Judge 流程；选择“LLM 初判（较慢）”会逐篇调用模型，批量新闻更适合走异步 worker。

## 演示步骤

1. 输入主题，例如 `特斯拉召回` 或 `Tesla recall`。
2. 先选择 `fixture` 和“规则基线（快速）”，点击“抓取并分析”。
3. 展开任一结果，确认 `evidence` 是标题或正文中的精确片段。
4. 点击“LLM Judge 评审”，查看 `verdict`、`decision_score`、`evidence_score` 和 `evidence_is_exact`。
5. 使用 `rss` 测试公开新闻。真实新闻会被持久化到当前数据库，且结果数量可能较多。

## LLM 配置

服务兼容 OpenAI Chat Completions 接口：

```text
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=你的密钥
LLM_MODEL=deepseek-v4-flash
JUDGE_MODEL=deepseek-v4-flash
RESPONSE_MODEL=deepseek-v4-pro
```

2026-08-12 的实际接口验证显示，该 DeepSeek 端点接受 `deepseek-v4-flash`，并拒绝 `deepseek-v-flash`。因此本地配置使用前者。`RESPONSE_MODEL` 默认不配置，只有需要自动生成高风险应对建议时才显式设置为更强模型。不要提交 `.env`，也不要把密钥写进日志、文档或提交记录。

## 邮件配置

将以下配置写入本地 `.env` 后，新的高风险告警会创建邮件投递记录。`EMAIL_TO` 可用英文逗号分隔多个收件人；不要把 SMTP 密码提交到仓库。

```text
EMAIL_SMTP_HOST=smtp.example.com
EMAIL_SMTP_PORT=587
EMAIL_SMTP_USERNAME=your-account
EMAIL_SMTP_PASSWORD=your-password
EMAIL_FROM=alerts@example.com
EMAIL_TO=reviewer@example.com
EMAIL_USE_TLS=true
NOTIFICATION_MAX_ATTEMPTS=3
NOTIFICATION_RETRY_BASE_SECONDS=5
NOTIFICATION_LOCK_SECONDS=60
```

本地启动通知 worker：

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.run_notification_worker
```

兼容运行环境下使用：

```powershell
.\scripts\run_local.ps1 notification-worker
```

失败后的投递等待时间为 `NOTIFICATION_RETRY_BASE_SECONDS × 2^(attempt-1)`；worker 通过数据库租约领取任务，同一封邮件不会被并发 worker 同时发送。`NOTIFICATION_LOCK_SECONDS` 到期后，异常中断留下的发送记录可被其他 worker 接管。

## 数据库迁移

服务启动会自动执行 `alembic upgrade head`。在部署前也可以手动执行：

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe current
```

后续修改 SQLAlchemy 模型时，先创建新迁移再部署，不要恢复 `create_all`：

```powershell
.\.venv\Scripts\alembic.exe revision -m "describe schema change"
```

## MySQL 与完整容器栈

```powershell
cd backend
docker compose up --build
```

Compose 会启动：

- API：`http://127.0.0.1:8004`
- Streamlit：`http://127.0.0.1:8501`
- MySQL 8.4：业务数据
- Redis 7：异步分析作业队列
- worker：Redis Streams 消费者
- notification-worker：SMTP 邮件投递与重试消费者

容器内的 `DATABASE_URL` 已配置为 `mysql+aiomysql://agent:agent@mysql:3306/agent`。SQLite 仍保留给无需 Docker 的本地开发。首次切换已有 SQLite 数据到 MySQL 时，应单独编写数据迁移脚本；Alembic 负责结构迁移，不会搬运历史业务数据。

## 监控与部署验收

- `GET /health`：进程存活探针，不访问数据库。
- `GET /ready`：数据库查询和 Alembic 迁移版本都正常时才返回 200。
- `GET /metrics`：Prometheus 文本格式，包含工作流、异步作业、邮件投递状态和到期待发送数量。

最终失败的分析作业和邮件投递会输出带 `alert_type` 的 JSON 错误日志，可由日志平台按 `analysis_job_failed` 与 `notification_delivery_failed` 创建外部告警规则。

Compose 的 API 健康检查使用 `/ready`；前端只会在 API 就绪后启动。容器启动完成后执行：

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.verify_deployment --base-url http://127.0.0.1:8004
```

该脚本会验证 health、readiness、迁移版本和关键 metrics。**已在 Docker Compose 完整栈上实测通过**：

```text
{"health": {"status": "ok"}, "ready": {"status": "ready", "database": "ok", "migration_version": "0002_notification_retry"}}
deployment verification passed
```

### Docker 端到端验证记录（2026-08-12）

在 MySQL 8.4 + Redis 7 的容器栈上完成端到端验证：

- **Alembic 迁移在 MySQL 上成功**：`0001_baseline` 建 9 张表 + `0002_notification_retry` 加字段，`alembic_version` 停在 `0002_notification_retry`。
- **异步分析作业完整链路**：提交 `analysis-jobs` → `queued` → `completed`，worker 真实消费 Redis Stream 消息；重复 `Idempotency-Key` 返回同一 job（幂等生效）。
- **同步分析链路**：20 篇 fixture → 20 条结果 → 10 条告警，去重正确。
- **`/ready` 健康检查**：`database: ok` + 迁移版本正确，Docker healthcheck 判定 app healthy。

**验证中修复的生产环境 bug**（SQLite 无法暴露，Docker 才逼出）：

1. `models/base.py`：`id` 主键 `Mapped[str]` 未声明长度，MySQL 报 `VARCHAR requires a length` → 改为 `String(36)`。
2. `models/result.py`：`source_url` 为 `String(2048)`，参与唯一索引时超过 MySQL utf8mb4 索引键上限 → 改为 `String(512)`。

## 固定评测集

`evaluation/benchmark_zh_en_v1.jsonl` 包含 40 条人工审核的固定新闻样本，其中中文、英文各 20 条，覆盖低/中/高风险及否定语境。评测报告输出风险等级准确率、告警 precision/recall/F1、证据是否为原文片段、证据与人工 gold 的严格匹配率、LLM 降级次数、平均耗时和 token。

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.evaluate --dataset evaluation\benchmark_zh_en_v1.jsonl --strategy rules --output evaluation\results_rules_benchmark_zh_en_v1.json
.\.venv\Scripts\python.exe -m scripts.evaluate --dataset evaluation\benchmark_zh_en_v1.jsonl --strategy llm --output evaluation\results_llm_benchmark_zh_en_v1.json
```

`rules` 不调用外部模型；`llm` 会调用 `.env` 中配置的模型并产生费用。该数据集是可复现的工程回归基准，不可替代线上真实分布的评估。

## 常用接口

```text
POST /tasks
POST /tasks/{task_id}/run?source=fixture&analyzer_mode=rules
GET  /tasks/{task_id}/results?limit=100
GET  /tasks/{task_id}/workflow-runs
GET  /workflow-runs/{workflow_run_id}
GET  /alerts
GET  /health
GET  /ready
GET  /metrics
GET  /notifications
GET  /notifications/{delivery_id}
POST /judges/results/{result_id}
POST /tasks/{task_id}/analysis-jobs?source=fixture
GET  /analysis-jobs/{job_id}
POST /agents/tasks/{task_id}/runs
GET  /agents/traces/{trace_id}
```

## 测试

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

当前全量测试为 45 项通过；LangGraph 依赖会产生一条第三方弃用警告。
