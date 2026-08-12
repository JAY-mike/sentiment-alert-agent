# AI 舆情风险告警项目全源码精讲

> 一个基于 FastAPI、异步 SQLite、规则/LLM 分析和受控 ReAct Agent 的新闻风险告警系统。
> 本教程按“由地基到屋顶”的顺序，讲解当前项目中的每一个手写文件；讲解与代码均以本仓库实际实现为准。

---

## 阅读指南

### 本教程怎么读

每个文件的学习节奏与参考教程保持一致：

1. **完整代码**：每个文件讲解标题后先给出当前文件的完整源码，可直接与本地文件逐行对照。
2. **这段代码解决什么问题**：先理解它在整条业务链中的职责。
3. **关键代码逐句拆解**：重点解释输入、输出、状态变化、异常分支和设计取舍。
4. **面试答题要点**：说明这个文件最可能被追问的工程问题。
5. **动手验证**：用已有 API、测试或脚本确认自己没有只停在“看懂”。

### 推荐顺序

- 先读项目地图和第 1 层，再进入 ORM 数据模型；后续代码会反复引用配置、Session 和模型。
- 服务层读懂“新闻如何变成 Result”，再读 Agent，才能理解 Agent 为什么只处理已分析数据。
- 阅读时同时打开源码；每个文件的完整代码位于该文件讲解的最前面，可直接对照。
- 每完成一层，先运行对应测试或 API 路径，再进入下一层。

### 纳入与排除范围

本文覆盖手写 Python、测试、脚本、配置模板、Docker、fixture、评估与标注文档。`.env`、虚拟环境、`__pycache__`、SQLite 数据库以及 GNews 候选和既有评估结果等运行产物不复制进源码区，避免泄露密钥或把一次运行结果误当成源码。

### 项目文件总览

    backend/
    ├── app/
    │   ├── config.py                 # 【第 1 层】配置
    │   ├── database.py               # 【第 1 层】异步数据库与依赖注入
    │   ├── models/                   # 【第 2 层】Task / Result / Alert / Trace
    │   ├── schemas.py                # 【第 3 层】HTTP 响应契约
    │   ├── services/                 # 【第 4 层】抓取、分析、知识检索
    │   ├── routers/                  # 【第 5 层】任务、告警、Agent API
    │   ├── agent/                    # 【第 6 层】受控 ReAct 与 LangGraph
    │   ├── evaluation.py             # 【第 7 层】指标计算
    │   └── main.py                   # 【第 8 层】应用装配
    ├── knowledge/                    # 告警政策和固定新闻样本
    ├── evaluation/                   # smoke 数据与标注规范
    ├── scripts/                      # 评估与人工标注工具
    ├── tests/                        # 单元测试与 HTTP 集成测试
    ├── Dockerfile
    ├── docker-compose.yml
    ├── requirements.txt
    └── README.md

### 目录

- **第 0 章**：项目整体架构和全链路数据流。
- **第 1 层**：配置、数据库和应用启动。
- **第 2 层**：Task、Result、Alert、Trace、Step 数据模型。
- **第 3 层**：Pydantic API 契约。
- **第 4 层**：新闻获取、清洗、规则/LLM 分析和知识检索。
- **第 5 层**：HTTP 路由与事务边界。
- **第 6 层**：工具契约、手写 ReAct、LangGraph 对照。
- **第 7 层**：离线评估和人工标注。
- **第 8 层**：测试、Docker 与部署。
- **逐文件讲解**：每个文件先完整源码，后逐段拆解和常见问题。

## 0. 先建立全局地图

这个项目不是“给新闻打一个情感标签”这么简单，而是一条可以审计的风险处理链：

```mermaid
flowchart LR
    A[创建监控任务 Task] --> B[抓取新闻]
    B --> C[清洗、时效过滤、去重]
    C --> D[规则或 LLM 分析]
    D --> E[保存文章 Result]
    E --> F{是否走基线告警?}
    F -->|是| G[自动创建 Alert]
    F -->|否| H[受控 Agent]
    H --> I[搜索 / 检索政策 / 核验]
    I --> J[create_alert 工具]
    J --> G
    H --> K[Trace 与 Step 审计记录]
```

最重要的边界有三个：

1. **数据层边界**：`Task -> Result -> Alert` 使用外键和唯一约束，防止“无主数据”和重复告警。
2. **模型输出边界**：LLM 不能直接写数据库；它只能给出符合 Pydantic 契约的 JSON。
3. **行动边界**：创建告警只能经过 `create_alert` 工具；工具会验证文章归属、风险等级和证据原文，并要求同一次 Agent 运行已成功核验该文章。

把它想成一个新闻编辑部：抓取器是记者，分析器是初审，Agent 是调查记者，工具层是不能越过的编辑流程，数据库里的 Trace 则是完整采访记录。

### 建议阅读顺序

不要从 Agent 循环硬啃。更高效的顺序是：配置和数据库 -> 数据模型 -> 新闻与分析 -> API 编排 -> 工具 -> 手写 ReAct -> LangGraph 对照 -> 评估与部署。这样每次看到一个 `task_id`、`result_id` 或 `trace_id`，你都知道它从哪里来、最终要到哪里去。

---

## 1. 项目入口、依赖与本地配置

### `requirements.txt`

这个文件是环境的“采购单”。每行给出了依赖的大版本边界，允许补丁版本更新，但避免一次升级跨越主版本造成 API 突变。

| 依赖 | 在项目中的用途 |
| --- | --- |
| `fastapi`、`uvicorn` | HTTP API 与本地 ASGI 服务 |
| `sqlalchemy`、`aiosqlite` | 异步 ORM 与 SQLite 驱动 |
| `pydantic-settings` | 从环境变量和 `.env` 读取配置 |
| `httpx` | 异步请求 RSS、GNews、LLM 服务 |
| `pytest`、`pytest-anyio` | 普通及异步测试 |
| `langgraph` | 与手写 ReAct 的图编排对照实现 |

容易踩的坑：只安装 `fastapi` 而忘记 `uvicorn`，代码本身并不会报错，但服务无法启动；或者把依赖钉死到过于具体的版本，导致后续跨平台安装困难。当前写法适合学习项目，生产项目还应生成可复现的 lock 文件。

### `.env.example`

这是可提交的**配置说明书**，不是实际配置。它列出了：数据库 URL、新闻时效、GNews 参数、OpenAI 兼容 LLM 参数，以及 Agent 的步数、token 和超时上限。

真正的 `.env` 应从这个模板复制后填写，并保持在 `.gitignore` 中。文档、截图、日志和提交记录中都不能出现真实 API key。若密钥曾出现在公开对话或仓库历史中，应去对应平台轮换，而不是仅仅删除本地文件。

### `.gitignore`

这里排除了 `.env`、`.venv/`、Python 缓存、pytest 缓存和 `agent*.db`。这些内容不是源代码：前两类会污染仓库或泄露密钥，数据库则是运行时状态，提交它会让别人拿到过期数据和难以解释的差异。

### `app/config.py`

`Settings(BaseSettings)` 是所有可变参数的唯一入口。字段名会自动映射到大写环境变量，例如 `llm_model` 对应 `LLM_MODEL`。默认值让项目即使没有模型密钥也能运行规则基线。

`SettingsConfigDict(env_file=".env", extra="ignore")` 的含义是：读取当前工作目录下的 `.env`，忽略不认识的变量。`get_settings()` 上的 `@lru_cache` 则保证一次进程内复用同一份配置。

```python
@lru_cache
def get_settings() -> Settings:
    return Settings()
```

缓存是性能优化，也是测试中的小陷阱：用 `monkeypatch.setenv()` 改环境变量后，必须调用 `get_settings.cache_clear()`，否则仍会读到旧配置。`tests/test_sentiment.py` 正是在验证这个行为。

### `app/main.py`

这是 FastAPI 的总装配点。`lifespan` 在服务启动时调用 `init_db()` 创建尚不存在的表，在关闭时 `dispose()` 数据库连接。随后注册任务、告警和 Agent 三个路由模块，并暴露不依赖数据库状态的 `/health` 健康检查。

这里的价值不是“把文件 import 进来”，而是让资源生命周期显式化。常见错误是只在第一次请求时临时建表，开发时看似可用，部署并发启动时却可能竞争；或忘记关闭连接池，测试进程结束时留下资源警告。

### `README.md`

README 是项目的最短操作手册，覆盖了本地启动、MVP 调用顺序、Agent 运行、测试、评估、人工标注、Docker 以及可选 LLM 配置。它刻意强调两点：

- `source=fixture` 是稳定演示与测试数据；RSS 和 GNews 是外部网络路径。
- `llm` 和 `agent` 评估会消耗模型额度，`smoke.jsonl` 只能验证流程，不能写进简历当正式 benchmark。

一份可信的 README 不需要炫耀功能，而要让陌生人按步骤复现，并清楚知道哪些命令会访问外部服务、产生费用或依赖密钥。

### 本节自测

1. 为什么不能把真实 `.env` 直接作为 Docker 构建上下文的一部分？
2. 如果测试中修改了 `LLM_MODEL`，为何下一次 `get_settings()` 可能没有变化？
3. `/health` 为什么不应顺手去请求一次 LLM？

---

## 2. 数据库和领域模型

### `app/database.py`

`create_database_engine()` 创建异步 SQLAlchemy 引擎。对 SQLite，代码通过连接事件执行：

```python
cursor.execute("PRAGMA foreign_keys=ON")
```

这是一个很容易漏掉的细节。SQLite 默认**不保证**外键约束启用；模型里写了 `ForeignKey("tasks.id")` 不代表数据库一定拦截脏数据。这里把开关绑定到每一条新连接，确保连接池中的连接也遵守约束。

`SessionLocal = async_sessionmaker(..., expire_on_commit=False)` 创建会话工厂。关闭 `expire_on_commit` 后，提交事务后仍能读取刚创建对象的属性，避免 FastAPI 返回响应时对象被动重新加载。`get_db()` 作为依赖注入器，把每次请求包在独立异步 session 中。

`init_db()` 内部再导入 `app.models.Base`，看似绕一点，实际是为了保证模型模块已经注册到 `Base.metadata`，然后 `create_all()` 才知道应该创建哪些表。

### `app/models/base.py`

`Base(DeclarativeBase)` 是所有 ORM 表的根。`TimestampedModel` 是一层恰当的小复用：每张业务表都需要 UUID 主键、创建时间和更新时间，所以统一提供，而不会掺入业务字段。

`utc_now()` 返回带时区的 UTC 时间。存储 UTC 是跨地区系统的基本纪律：展示时再转换到用户时区，避免服务器在夏令时或跨时区部署后时间排序混乱。

### `app/models/task.py`

`Task` 表代表一个长期监控主题，例如 `Tesla reputation risk`。`topic` 同时设置 `unique=True` 与 `index=True`：前者禁止重复监控任务，后者加快按主题查找。`is_active` 为后续停用任务预留了软开关。

注意：唯一约束不是用户体验逻辑的替代品。API 仍需捕获并转换 `IntegrityError`，否则用户会得到难懂的数据库报错。

### `app/models/result.py`

`Result` 是“某个任务抓到并分析过的一篇文章”。`UniqueConstraint("task_id", "source_url")` 的意思是：同一文章 URL 在同一个任务下只能出现一次，不同主题仍可各自保存一份。

`analysis` 使用 JSON 保存分析快照，例如 `sentiment`、`risk_level`、分析器名称、降级原因和 token 数。这样很适合 MVP 的可演进字段；代价是当你日后需要按 JSON 中大量字段做复杂筛选、统计或索引时，应考虑拆出稳定列。

### `app/models/alert.py`

`Alert` 通过 `result_id` 连接 `Result`，且该列 `unique=True`，从结构上保证一篇结果最多一条告警。`summary` 是便于人阅读的结论，`evidence` 是可核验原文，`extra_info` 留给来源等附加审计信息。`is_read` 只表示读状态，不等同于问题已经处置。

### `app/models/agent_trace.py` 与 `app/models/agent_step.py`

它们共同记录 Agent 运行过程：

```mermaid
erDiagram
    TASK ||--o{ RESULT : has
    RESULT ||--o| ALERT : may_create
    TASK ||--o{ AGENT_TRACE : runs
    AGENT_TRACE ||--o{ AGENT_STEP : records
```

`AgentTrace` 保存一次运行的输入、整体状态和终止原因；`AgentStep` 保存每一步调用了什么工具、输入输出、耗时和错误。不要只存最后答案，否则模型为什么停下、是否超时、是否重复调用都无从追查。

`app/models/__init__.py` 把所有模型显式导出。它还承担一个实际作用：`database.init_db()` 导入该包时，会连带加载全部模型，让元数据完整。

### 模型层的关键坑

- **SQLite 外键并非天然开启**：没有 `PRAGMA foreign_keys=ON`，`Result(task_id="不存在")` 可能被写入。`tests/test_models.py` 专门做了回归测试。
- **只有 ORM 关系，没有数据库约束**：本项目选择直接存外键列而非声明 `relationship()`，因为当前读取模式简单。无论是否有 ORM relationship，数据库约束仍然必不可少。
- **把告警唯一性只交给代码判断**：两个并发请求可能同时“没查到告警”。`Alert.result_id` 的唯一约束才是最后防线。
- **把 JSON 当万能表结构**：灵活不等于可无限堆放；一旦某字段用于查询和报表，就应重新评估是否列化。

### 本节自测

1. 为什么 `Result` 的唯一键是 `(task_id, source_url)`，而不是单独 `source_url`？
2. `AgentTrace` 和 `AgentStep` 为什么不合并成一张表？
3. 哪一层负责最终防住并发下的重复 Alert？

---

## 3. 请求与响应契约

### `app/schemas.py`

Pydantic schema 是 API 世界的“海关”。数据库模型关心如何存储，schema 关心外部输入能否接受、外部输出允许泄露什么。

- `TaskCreate` 限制主题长度为 2 到 255，并在 `strip_topic()` 中去除空白后再次检查。只写 `Field(min_length=2)` 不够，`"  "` 原本也有两个字符。
- `TaskResponse`、`AlertResponse` 使用 `ConfigDict(from_attributes=True)`，允许从 ORM 对象读取属性，不必手动拼字典。
- `RunTaskResponse` 固定了批处理运行的统计字段。
- `AgentRunResponse`、`AgentTraceSummaryResponse` 和 `AgentTraceResponse` 划分了“列表概览”和“单条完整详情”。详情额外包含 `input_data` 和步骤数组。

`dict[str, Any]` 用于 JSON 形状可变的输入、输出和 trace 数据，这是审计记录的合理折中。对公共写接口则不能这么宽松，本项目用独立 Pydantic 模型限制了 Agent 工具输入。

常见错误是把 ORM 的 `analysis` 或 `extra_info` 不加选择地暴露为公共 API；目前响应只返回需要展示的字段，避免接口被内部存储细节绑死。

---

## 4. 新闻获取、清洗与知识检索

### `app/services/fetcher.py`

这是数据进入系统的第一道筛子。`NewsArticle` 是统一的内存数据结构，三个抓取器都最终返回它：

| 类 | 数据来源 | 用途 |
| --- | --- | --- |
| `FixtureFetcher` | `knowledge/seed_articles.json` | 可复现演示和测试 |
| `GoogleNewsRssFetcher` | Google News RSS | 无 API key 的实时试验 |
| `GNewsFetcher` | GNews REST API | 人工标注候选收集和可配置实时来源 |

`FixtureFetcher.fetch()` 使用 `asyncio.to_thread()` 读本地文件，避免同步文件操作占住事件循环。它刻意忽略主题匹配和时效限制，因为 fixture 是为教学场景手工挑选的固定数据，调用者改主题不应让演示结果忽然归零。

RSS 抓取器把主题用 `quote_plus()` 编码进 URL，用 `httpx.AsyncClient` 发请求，再用标准库 `ElementTree` 解析 XML。`parsedate_to_datetime(...).astimezone(timezone.utc)` 把 RSS 的发布时间统一为 UTC。

GNews 抓取器在构造时拒绝空 key；请求中传 `q`、英文语言、最大条数和 API key。`parse()` 不信任响应中的每一项：只要不是字典，或缺少标题/URL，就跳过。这样的边界防御比假设第三方 API 永不变动可靠得多。

所有来源最终经过 `normalize_articles()`：

1. `_canonical_url()` 检查 URL 只允许 `http/https`，去掉 fragment，例如 `a#section` 变为 `a`。
2. `_clean_text()` 反转义 HTML、移除标签、压缩空白。
3. 有时效要求时，过滤过期文章。
4. 有主题词时，要求标题或正文含至少一个三字符以上的英文/数字 token。
5. 按规范 URL 和不区分大小写标题双重去重。

这里的第 4 点有明确局限：正则 `[a-z0-9]{3,}` 不会给纯中文主题分词。因此中文主题的实时检索还不能声称完整支持，后续应引入分词或为中文查询设计明确匹配策略并补测试。

### `app/services/knowledge.py`

`KeywordKnowledgeRetriever` 是可解释的最小 RAG 基线。它遍历 `knowledge/*.md`，以查询词在文件中的命中数排序，返回文件名、前 1000 字符摘要和分数。它没有向量数据库，也正因如此你可以清楚解释每个返回片段为何出现。

初学 Agent 时，先让数据流、工具权限和评估可见，往往比一开始接向量库更重要。真正需要语义召回时，再用对比实验说明关键词检索的不足。

### `knowledge/seed_articles.json`

#### 完整代码

````json
[
  {"title":"Tesla issues recall after software safety investigation","source_url":"https://example.com/news/tesla-recall","content":"Regulators opened an investigation following complaints about a software safety issue.","published_at":"2026-08-01T08:00:00+00:00"},
  {"title":"Tesla opens a new charging station in Shanghai","source_url":"https://example.com/news/tesla-charging","content":"The new site adds chargers for local drivers and expands the public network.","published_at":"2026-08-01T09:00:00+00:00"},
  {"title":"Customers file complaint about delivery delay","source_url":"https://example.com/news/tesla-delivery","content":"Several customers reported a delay in delivery of their vehicles.","published_at":"2026-08-01T10:00:00+00:00"},
  {"title":"Tesla quarterly factory update is released","source_url":"https://example.com/news/tesla-factory-update","content":"The company shared its regular manufacturing update.","published_at":"2026-08-01T11:00:00+00:00"},
  {"title":"Regulator reviews a reported vehicle crash","source_url":"https://example.com/news/tesla-crash","content":"Officials are reviewing a crash report and collecting information.","published_at":"2026-08-01T12:00:00+00:00"},
  {"title":"Tesla supplier announces a battery material partnership","source_url":"https://example.com/news/tesla-supplier","content":"The partnership concerns material supply planning.","published_at":"2026-08-01T13:00:00+00:00"},
  {"title":"Consumer group raises a data breach complaint","source_url":"https://example.com/news/tesla-data","content":"The group asked the company to explain a possible data breach.","published_at":"2026-08-01T14:00:00+00:00"},
  {"title":"Tesla shares charging-network expansion update","source_url":"https://example.com/news/tesla-network","content":"More public charging locations are planned next year.","published_at":"2026-08-01T15:00:00+00:00"},
  {"title":"Lawsuit alleges delayed repairs","source_url":"https://example.com/news/tesla-lawsuit","content":"A lawsuit alleges that repair appointments faced long delays.","published_at":"2026-08-01T16:00:00+00:00"},
  {"title":"New service center opens for drivers","source_url":"https://example.com/news/tesla-service-center","content":"The service center expands local maintenance capacity.","published_at":"2026-08-01T17:00:00+00:00"},
  {"title":"Safety agency closes routine review","source_url":"https://example.com/news/tesla-review-closed","content":"The agency said its routine review is complete.","published_at":"2026-08-01T18:00:00+00:00"},
  {"title":"Protest targets delivery schedule","source_url":"https://example.com/news/tesla-protest","content":"A small protest cited delivery delays and customer complaints.","published_at":"2026-08-01T19:00:00+00:00"},
  {"title":"Tesla reports new energy storage installation","source_url":"https://example.com/news/tesla-storage","content":"The project adds storage capacity to the regional grid.","published_at":"2026-08-01T20:00:00+00:00"},
  {"title":"Investigation examines steering complaint","source_url":"https://example.com/news/tesla-steering","content":"An investigation is examining a steering complaint submitted by drivers.","published_at":"2026-08-01T21:00:00+00:00"},
  {"title":"Vehicle owners discuss software update","source_url":"https://example.com/news/tesla-update","content":"Owners discussed the latest navigation features.","published_at":"2026-08-01T22:00:00+00:00"},
  {"title":"Recall notice covers a limited vehicle batch","source_url":"https://example.com/news/tesla-recall-batch","content":"The recall notice describes a precautionary replacement process.","published_at":"2026-08-01T23:00:00+00:00"},
  {"title":"Tesla launches local driver education event","source_url":"https://example.com/news/tesla-event","content":"The event explains safe charging practices.","published_at":"2026-08-02T00:00:00+00:00"},
  {"title":"Complaint volume declines after service update","source_url":"https://example.com/news/tesla-complaints","content":"The company reported that complaint volume may decline after an update.","published_at":"2026-08-02T01:00:00+00:00"},
  {"title":"Charging stations add new accessibility features","source_url":"https://example.com/news/tesla-accessibility","content":"The update adds clearer instructions for drivers.","published_at":"2026-08-02T02:00:00+00:00"},
  {"title":"Regulators request information after a crash","source_url":"https://example.com/news/tesla-crash-request","content":"Regulators requested more information after a reported crash.","published_at":"2026-08-02T03:00:00+00:00"}
]
````


这是 20 篇固定新闻样本，字段包含标题、URL、正文和 ISO 时间。它不是“假装真实世界”的数据，而是确定性 test fixture：让不同机器、不同日期运行演示时得到相同结果。不要把真实新闻集和教学 fixture 混在一起，否则评估无法复现。

### `knowledge/alert_policy.md`

#### 完整代码

````markdown
# Evidence-Backed Alert Policy

Create an alert only when a source article is rated medium or high risk and the
alert evidence is an exact fragment from that article. An investigation, recall,
fraud allegation, data breach, or safety event may justify further verification.

Do not create an alert from an unsupported summary, a low-risk article, or an
article whose evidence cannot be located in the source text.
````


这是 Agent 可读取的业务政策文本。它区分通常应告警的调查、召回、诉讼等高风险事件，与产品进展、已澄清谣言、已解决轻微问题等通常不告警的情形。关键表述是“不确定时记录分歧并交由第二位标注者复核”，它避免 Agent 把自身判断伪装成确定事实。

### 抓取层常见坑

- 去掉 URL fragment 只是第一步；当前还会移除 `utm_*`、`gclid`、`fbclid`，同时保留业务 query 参数，避免 tracking URL 绕过去重。
- “标题相同”去重会误合并不同媒体的同名文章，这是 MVP 的准确性与简单性取舍。
- 网络抓取必须设置超时；没有超时，单个慢源可能占住整个请求。
- GNews 的 `topic` 和 `query` 应分开：前者是业务监控上下文，后者是更适合搜索引擎的实体词。过于长的业务句子可能得到零结果，密集请求还会触发 429 限流。

---

## 5. 情感分析与任务编排

### `app/services/sentiment.py`

`SentimentAnalysis` 是领域分析结果，包含情感、风险等级、是否告警、摘要、原文证据、分析器名称、降级原因和 token。它比裸字典更清晰，也让规则与 LLM 走同一条后续处理路径。

`RuleBasedSentimentAnalyzer` 是确定性基线：扫描 `NEGATIVE_TERMS` 中的风险词，按权重累加，分数至少 3 为 `high`，至少 1 为 `medium`，其余为 `low`。中高风险才触发基线告警。`_evidence()` 优先返回含风险词的标题，否则从正文句子中找证据，最后退回标题。

规则法并不聪明，但它稳定、免费、便于定位问题。它也会误判，例如“公司否认 fraud 谣言”仍包含 `fraud`，这正是后续真实标注集和 LLM 对比要回答的问题。

`OpenAICompatibleSentimentAnalyzer` 发送 OpenAI 风格 `chat/completions` 请求。模型必须返回 JSON，`LlmAnalysisPayload` 负责验证枚举值、摘要长度和证据长度；`_parse_content()` 还检查：

```python
if result.evidence not in source:
    raise ValueError("LLM evidence is not an exact source fragment")
```

这是项目最值得讲的可靠性设计之一。模型生成了一段听起来合理却不在新闻原文中的“证据”，在风控场景没有意义。要求精确子串不能证明新闻真实，却能证明系统没有把模型编造的话误当作引用。

`analyze_with_fallback()` 先检查三项 LLM 配置是否齐全。缺配置时直接用规则；HTTP 错误、JSON 错误、schema 错误或伪造证据时同样降级，并把原因截断后写进结果。这样 demo 和测试不需要花钱，线上异常也不会让整个任务崩溃。

### `app/services/analyzer.py`

`analyze_task()` 是阶段一的编排核心：选择数据源、抓文章、检查数据库是否已有同任务同 URL 的 `Result`、执行分析、写 `Result`，最后按模式决定是否写 `Alert`。

```mermaid
sequenceDiagram
    participant R as Router
    participant A as analyze_task
    participant F as Fetcher
    participant S as Sentiment
    participant DB as SQLite
    R->>A: task, source, create_alerts
    A->>F: fetch(topic)
    loop each article
        A->>DB: 是否已有相同 task_id + source_url
        A->>S: analyze_with_fallback
        A->>DB: 保存 Result
        alt create_alerts 且 should_alert
            A->>DB: 保存 Alert
        end
    end
    A->>DB: commit
```

`await session.flush()` 很关键：它把刚加入 session 的 `Result` 发到数据库以生成 `result.id`，但并不提交整个事务；随后 `Alert` 才能可靠引用这个 id。

`create_alerts=True` 是规则基线的默认行为。Agent 路径则先调用 `POST /tasks/{task_id}/run?create_alerts=false`，只写入分析后的 `Result`，再让 Agent 通过受限工具决定创建哪一条告警。这个分离避免“基线已经先告警、Agent 又自称做了决策”的语义混乱。

### 这一层最常见的坑

- 对每篇文章逐条查询去重，在小数据量很清楚；规模上来后会形成 N+1 查询，应批量查询已有 URL。
- 在循环中提交每篇文章会得到更细粒度持久化，却损失批处理原子性；当前实现选择统一提交。
- 规则分析的证据虽来自原文，但取句子的简单分割不适合缩写、多语言和复杂标点。
- LLM 失败降级是可用性策略，不是质量策略。报告时必须区分 `llm` 与 `rule_based_fallback`，不能把它们算成同一种模型表现。

---

## 6. HTTP 路由：把能力变成可调用接口

### `app/routers/tasks.py`

这里有三个端点：

| 端点 | 作用 |
| --- | --- |
| `POST /tasks` | 创建监控主题，重复主题返回 409 |
| `GET /tasks` | 按创建时间倒序列出任务 |
| `GET /tasks/{task_id}/results` | 分页查看该任务的文章、正文和分析结果 |
| `POST /tasks/{task_id}/run` | 选择 fixture/RSS/GNews，采集并分析 |

创建任务时，先添加再 `commit()`；捕获 `IntegrityError` 后必须 `rollback()`，否则 session 会处于失败事务状态，后续任何查询都可能继续报错。运行任务还会检查任务不存在（404）和任务停用（409）。

结果查询使用 `limit` 和 `offset` 分页，`limit` 被限制在 1 到 100，避免把大量正文一次性读入响应。分页参数用 `Annotated[int, Query(...)]` 声明：FastAPI 仍会执行 HTTP 参数校验，直接调用路由函数的单元测试也能拿到普通整数默认值。

### `app/routers/alerts.py`

`GET /alerts` 按时间倒序展示告警；`POST /alerts/{alert_id}/read` 改变读状态。它不提供“任意创建 Alert”的端点，刻意把创建权收在分析器和 Agent 工具中，这是权限模型的一部分，而不只是 API 少写一个接口。

### `app/routers/agents.py`

`POST /agents/tasks/{task_id}/runs?engine=manual|langgraph` 在运行 Agent 前检查两个前提：任务存在，且该任务至少已有一个 `Result`。Agent 的职责是调查已入库的分析结果，不是绕过采集层直接访问世界。

`ControlledReActEngine.from_settings()` 或 `LangGraphAgentEngine.from_settings()` 缺 LLM 配置会抛出 `AgentModelUnavailable`，路由把它转换为 HTTP 503，表达“服务能力目前不可用”，而不是把配置错误伪装成客户端请求错误。

另外两个 GET 端点提供 trace 列表与 trace 详情。详情按 `step_number` 排序读取步骤，体现审计日志必须保留顺序。trace 列表会先校验 Task 是否存在，未知 `task_id` 返回 404，而不是把“任务不存在”和“任务存在但尚未运行”都压成空列表。

### API 层常见坑

- 业务错误的状态码要有语义：不存在是 404，重复资源或当前状态不允许是 409，外部依赖/配置不可用是 503。
- `Literal["fixture", "rss", "gnews"]` 让 FastAPI 自动生成可验证参数，优于自己写字符串 if/else 后静默兜底。
- 不要把 `AsyncSession` 设为全局单例；每请求独立获取，才不会在并发中混合事务状态。

---

## 7. Agent 契约与工具层

### `app/agent/schemas.py`

这里定义模型只能做的两种决定：

```python
ToolDecision(kind="tool", tool_name="...", arguments={...})
FinalDecision(kind="final", summary="...")
```

`Annotated[..., Field(discriminator="kind")]` 让 Pydantic 根据 `kind` 选择联合类型。`agent_decision_adapter` 负责将模型 JSON 解析为这两种可信的 Python 对象。

四个工具各有输入模型：搜索和知识检索限制 query 与 `limit`；核验只接受 `result_id`；创建告警同时要求摘要和证据。让输入模型紧贴工具比做一个巨大通用 `arguments: dict` 更安全，也更适合生成 JSON schema 提示模型。

### `app/agent/tools.py`

`AgentTool` 是工具定义：名称、描述、输入 Pydantic 模型、异步处理函数。`schema` 把输入模型转为 JSON Schema，让模型知道“可选什么”和“参数长什么样”；`execute()` 在真正执行前再次 `model_validate()`，所以提示词从来不是安全边界。

四个默认工具形成从发现到行动的最小闭环：

1. `search_news`：仅在当前任务的 `Result` 标题和正文中检索。
2. `retrieve_context`：查询本地告警政策，不访问任意文件或互联网。
3. `verify_event`：按 `result_id` 取出完整文章与先前分析，并检查归属任务。
4. `create_alert`：检查文章归属、本次运行是否已核验、是否已有告警、风险等级是否为中/高、证据是否为原文子串，最后才写库。

最后一步尤其重要：系统提示说“先核验再告警”只是指导，运行时约束才是强制规则。`verify_event` 成功后会把该 `result_id` 加入本次运行的受限上下文；`create_alert` 会拒绝不在这个集合中的文章。这个状态不需要写入数据库，因为它只约束当前运行的工具调用顺序，而每一步工具结果仍由 `AgentStep` 持久化审计。

### 工具层常见坑

- 把工具描述当权限控制。模型可以不听描述，必须在 handler 中检查。
- `ilike("%query%")` 适合 MVP，却不是全文检索；用户输入 `%`、`_` 时还会被 SQL LIKE 当作通配符。
- `create_alert` 使用 `flush()` 生成 ID，但由 Engine 的 trace 持久化或最终提交完成事务；如果未来独立调用它，需明确谁负责提交。
- 一个工具返回过长正文会迅速吃掉上下文；当前 `verify_event` 截到 6000 字符，搜索摘要截到 300 字符，是成本和证据完整度的折中。

---

## 8. 手写受控 ReAct 引擎

### `app/agent/engine.py`

这是项目最适合面试讲解的文件。它没有把 Agent 神秘化为“一次模型调用”，而是明确实现了循环：模型决定 -> 校验决定 -> 调用一个工具 -> 将结果放回消息 -> 再决定。

`AgentModel` 是 `Protocol`，规定任何模型适配器只要提供 `decide()` 即可接入；真实实现 `OpenAICompatibleAgentModel` 调用 OpenAI 兼容接口，测试实现则可提供一个脚本化假模型。这个抽象很小，但极大降低了测试成本。

```mermaid
stateDiagram-v2
    [*] --> 创建Trace
    创建Trace --> 请求模型
    请求模型 --> 结束: final
    请求模型 --> 记录并停止: 模型超时/异常
    请求模型 --> 记录并停止: token超限
    请求模型 --> 记录并停止: 重复工具调用
    请求模型 --> 执行工具: 合法且未重复
    执行工具 --> 请求模型: 工具结果写入消息
    请求模型 --> 记录并停止: 达到最大步数
    结束 --> [*]
```

#### 模型适配器

`OpenAICompatibleAgentModel.__init__()` 先验证全部 LLM 配置存在；`decide()` 再构造系统提示与工具 schema，强制 JSON 输出、温度为 0，并使用 `agent_decision_adapter` 解析。没有解析成功的 JSON 不会被当作工具调用执行。

一个细节值得指出：`httpx.AsyncClient(timeout=20.0)` 是模型网络超时；外层 `asyncio.wait_for(..., timeout=self.llm_timeout_seconds)` 是 Agent 策略超时。两层目前都默认 20 秒，略有重复，但外层仍让运行策略的边界集中在 Engine 配置中。

#### `ControlledReActEngine.run()`

运行一开始就写入 `AgentTrace(status="running")` 并 `flush()` 获得 trace ID。每轮最多让模型输出 600 token；总量超过 `max_total_tokens` 停止。对于工具调用，`call_key = 工具名 + 排序后的参数 JSON` 被放入 `seen_calls`，相同调用第二次出现则停止，防止模型在同一问题上原地打转。

模型产生 `FinalDecision` 时记录最终步骤并完成；未知工具不会抛掉整个运行，而是记录错误工具结果，让模型仍有机会修正。已知工具则进入 `_execute_tool()`。

`_execute_tool()` 给工具单独加超时，并把模型耗时加上工具耗时后写到 `AgentStep`。工具参数错误、归属错误、证据错误均被转换为可观察结果，随后作为下一轮上下文供模型调整。

`_record_step()` 每次记录后就 `commit()`。这是为审计而做的取舍：即使进程在第 3 步崩掉，前两步也已留存；代价是多个步骤不再是一个原子大事务。`_finish()` 更新 Trace 的最终状态和截断后的终止原因。

### `app/agent/__init__.py`

这个包初始化文件当前为空，只用于把 `agent` 标记为 Python 包。不要为了“看起来完整”提前在这里聚合大量 import；随着依赖增长，那会增加循环导入风险。

### 受控 Agent 的典型误区

- `max_steps=5` 不是智能上限，而是成本与无限循环的保险丝。太低会让调查未完成，太高会放大费用和延迟，应由真实 trace 指标调整。
- 记录模型原始 JSON 很有用，但不要无控制地记录含敏感数据的完整提示和工具结果。
- 重复调用检测只识别“相同工具 + 完全相同参数”。语义相同、参数略变的循环仍可能发生。
- 目前 `except` 捕获的异常集合是有意有限的；新增工具时应重新检查它可能抛出的异常类型，避免意外错误让 Trace 永远停在 `running`。

---

## 9. LangGraph 对照实现

### `app/agent/langgraph_engine.py`

这份文件不是为了炫技替换手写循环，而是回答一个工程问题：当流程从一条循环扩展为分支、人工审批、重试、恢复和长期状态后，图编排是否更易维护？

`AgentGraphState(TypedDict)` 明确了图在节点之间传递的状态，包括消息、下一工具、累计 token、已见调用、审计记录和结束状态。`_build_graph()` 定义：

```text
START -> decide -> (execute 或 finish)
execute -> decide
finish -> END
```

`run()` 同样先建立 Trace，不过会立即 commit，使独立图节点的后续持久化能安全引用它。然后将 `task`、`session`、`trace_id` 通过 LangGraph `configurable` 传给节点，而不是错误地塞进可序列化状态。

`_decide()` 复用了和手写版相同的模型、步数、token、重复调用语义；`_execute()` 复用了完全相同的 `AgentTool` 契约；`_persist_record()` 在每次步骤后提交。因而两个 engine 的差异主要是编排形态，而不是悄悄换了工具权限或安全规则。

注意一个现状：手写 Engine 将一次模型调用和紧接工具调用的耗时合并进 `duration_ms`，LangGraph 版本对工具步骤只记录工具自身耗时。这会影响严格的延迟横向比较；若你要把引擎性能作为结论，应先统一计时定义。

### `tests/test_langgraph_engine.py`

该测试使用 `ScriptedModel` 依次返回 `verify_event` 和最终结论，验证 LangGraph 也能创建步骤并以 `final_answer` 完成。测试关注的是契约与终止行为，不访问真实模型，因此稳定、无额外成本。

---

## 10. 评估、候选收集与人工标注

### `app/evaluation.py`

`EvaluationExample` 是人工标注后的真值，`Prediction` 是某策略的预测。`load_examples()` 逐行读取 JSONL，给出行号明确的格式错误，并检查数据集不为空和 ID 唯一。

`summarize_predictions()` 强制预测 ID 集合与真值完全一致，随后计算：

| 指标 | 回答的问题 |
| --- | --- |
| Precision | 系统发出的告警有多少是真的值得告警？ |
| Recall | 真正值得告警的事件被找回了多少？ |
| F1 | Precision 与 Recall 的平衡值 |
| `risk_level_accuracy` | 风险等级是否判断正确？ |
| `evidence_citation_rate` | 已发告警的证据有多少可在原文中精确找到？ |
| `average_latency_ms`、`total_tokens` | 速度和成本是多少？ |

风险等级准确率目前对所有样本计算，包含低风险样本；这是清晰但必须在报告中说明的定义。证据率只对预测为告警的样本计算，避免“没有创建证据的正常文章”稀释该指标。

### `scripts/evaluate.py`

这是命令行评估入口，支持 `rules`、`llm`、`agent`：

- `evaluate_rules()` 完全离线、逐篇跑确定性规则。
- `evaluate_llm()` 调用配置好的模型，累计其 token。
- `evaluate_agent()` 为每个样本建立内存数据库、先做 LLM 预分析，再运行受控 Agent，最后以是否真的创建 `Alert` 作为预测。

最后报告还写入策略、数据集路径和按 `--cost-per-million-tokens` 估算的费用。估算成本是透明假设，不是云厂商的真实账单。

需要诚实指出：Agent 评估中的预分析也使用 LLM，因而它测到的是“LLM 预分析 + Agent 调用工具”的组合，而不是纯 Agent 独立能力。面试时主动说明这个设计，比把它包装成不公平比较更专业。

### `evaluation/smoke.jsonl` 与 `evaluation/results_rules_smoke.json`

`smoke.jsonl` 包含 12 条人造样本，刻意覆盖调查、投诉、已完成召回、否认谣言、已解决延迟等正反例。它检查评估管道是否会崩，不具备代表性。

`results_rules_smoke.json` 是该 smoke 集上规则策略的一次输出。它是运行产物而非手写代码，不应当成正式实验结论；正式数据、版本和模型参数变化后，结果应重新生成。

### `evaluation/annotation_guide.md`

这是数据质量协议：给出 `should_alert`、`risk_level`、`evidence` 的标注定义，规定不确定样本需要第二标注者复核，并要求正式集至少有 120 篇真实文章、划分开发集和独立测试集、记录数据版本和模型信息。评估不只是算公式，标注规则就是实验定义的一半。

### `scripts/collect_annotation_candidates.py`

该脚本用 GNews 收集**未标注候选**。`--topic` 保存业务主题，`--query` 可重复传入搜索关键词，脚本按 URL 去重，输出 JSONL 时补上 `topic`、`source_query` 和 `annotation_status="unlabeled"`。

它不生成标签。新闻来源不等于真值，必须由人按标注指南判断。连续快速运行可能遇到 GNews 429，应该等待并减少请求，而不是盲目重试。

### `scripts/prepare_annotation_sheet.py`

该脚本把候选 JSONL 转为 CSV，使用 `utf-8-sig` 编码以便 Excel 正确识别中文。ID 是 URL 的 SHA-256 前 12 位，便于不暴露冗长 URL 也能稳定追踪；它还预留了待填的告警、风险、证据和备注列。

哈希截断有极低概率碰撞；120 条规模可以接受，数据集上千或跨源融合时应改用完整哈希或 UUID，并在验证阶段报告碰撞。

### `scripts/validate_annotations.py`

这是人工标签进入评估前的质量闸门。它检查：行数下限、唯一 ID、布尔格式、合法风险等级、`should_alert` 与等级一致、证据是标题或正文的精确片段；通过后才生成评估 JSONL。

这种验证不能证明标注判断正确，却能消除大量格式和证据失真问题。它把“人应该小心”变成了“工具会阻止明显错误数据流入实验”。

### `scripts/split_evaluation_dataset.py`

#### 完整代码

````python
import argparse
import json
import random
from dataclasses import asdict
from pathlib import Path

from app.evaluation import EvaluationExample, load_examples


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="使用固定随机种子将已标注样本切分为开发集和测试集 JSONL。"
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--development-output",
        type=Path,
        default=Path("evaluation/development.jsonl"),
    )
    parser.add_argument("--test-output", type=Path, default=Path("evaluation/test.jsonl"))
    parser.add_argument("--test-ratio", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def split_examples(
    examples: list[EvaluationExample], test_ratio: float, seed: int
) -> tuple[list[EvaluationExample], list[EvaluationExample]]:
    if len(examples) < 2:
        raise ValueError("need at least two examples to create development and test sets")
    if not 0 < test_ratio < 1:
        raise ValueError("test_ratio must be between 0 and 1")

    shuffled = list(examples)
    random.Random(seed).shuffle(shuffled)
    test_count = min(len(shuffled) - 1, max(1, round(len(shuffled) * test_ratio)))
    return shuffled[test_count:], shuffled[:test_count]


def write_examples(path: Path, examples: list[EvaluationExample]) -> None:
    path.write_text(
        "\n".join(json.dumps(asdict(example), ensure_ascii=False) for example in examples) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    args = parse_args()
    examples = load_examples(args.input)
    development, test = split_examples(examples, args.test_ratio, args.seed)
    write_examples(args.development_output, development)
    write_examples(args.test_output, test)
    print(
        f"已使用种子 {args.seed} 将 {len(examples)} 条样本切分为 "
        f"{len(development)} 条开发集和 {len(test)} 条测试集。"
    )


if __name__ == "__main__":
    main()
````


这个脚本读取已经通过校验的 JSONL，用固定随机种子打乱后切出 development 和 test 两部分。`test_count` 至少为 1，同时保证 development 至少保留 1 条；这样即使输入很小，也不会生成空集合。固定 `seed` 的意义不是让数据“更真实”，而是让同一版本数据的切分可复现，避免每次运行都换一套测试题。

### 评估层的常见坑

- 不要用 12 条人造 smoke 数据宣称模型优于谁。
- 不要根据测试集不断改关键词、提示词或阈值；那会把测试集泄漏成开发集。
- 只报 F1 容易掩盖问题。风险告警通常更需要同时报告误报（precision）和漏报（recall）。
- LLM/Agent 的延迟和 token 必须在同一数据集、同一模型、同一价格假设下比较。

---

## 11. 自动化测试：每个测试在保护什么

测试并非“跑绿就好”，每个文件都在保护一个工程承诺。

| 文件 | 保护的行为 |
| --- | --- |
| `tests/test_config.py` | 无 `.env` 时仍有安全本地默认值 |
| `tests/test_models.py` | 五张核心表可建，SQLite 真正拒绝悬空外键 |
| `tests/test_fetcher.py` | fixture 稳定、RSS/GNews 可解析、清洗能去旧/去重/去无关项 |
| `tests/test_sentiment.py` | 规则分级、缺配置降级、LLM 证据必须来自原文 |
| `tests/test_analyzer_modes.py` | Agent 摄入模式不会被基线抢先创建告警 |
| `tests/test_agent_engine.py` | 核验后才能告警、重复调用停止、工具超时被记录 |
| `tests/test_langgraph_engine.py` | 图编排复用工具契约，并拒绝未经核验的告警 |
| `tests/test_evaluation.py` | 指标与证据率、token 汇总正确 |
| `tests/test_annotation_validation.py` | 伪造证据不能通过标注数据校验 |

`test_agent_engine.py` 中的 `ScriptedModel` 尤其值得学习。它不 mock 一大串 HTTP 细节，只实现 `AgentModel` 所需的 `decide()`，按脚本依次输出决策。这说明协议抽象的价值：真实模型可替换，核心编排逻辑仍可确定性测试。

测试常见陷阱：

- 异步测试需要 `@pytest.mark.anyio`；遗漏标记时协程可能不被正确执行。
- 内存 SQLite 并不自动复制生产环境的外键行为，所以测试仍通过 `create_database_engine()`，确保测试到实际的 PRAGMA 逻辑。
- subprocess 测试依赖 `.venv\\Scripts\\python.exe`，在非 Windows 或没有该虚拟环境时需要适配；这是当前项目的本地开发假设。

运行命令：

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

---

## 12. 容器化与包初始化文件

### `Dockerfile`

镜像基于 `python:3.12-slim`，先复制 `requirements.txt` 并安装依赖，再复制 `app`、`evaluation`、`knowledge`、`scripts` 和 README。把依赖安装放在代码复制之前，代码改动时 Docker 可以复用依赖层缓存。

`PYTHONPATH=/app` 使 `app.*` 导入在容器内可用；`PYTHONDONTWRITEBYTECODE=1` 减少容器内 `.pyc`；最终用 Uvicorn 对外监听 8000。`.env` 没有 `COPY` 进镜像，这是正确的密钥处理方式。

### `docker-compose.yml`

Compose 定义 `app`、`worker` 和 `redis` 三个服务。`app` 将容器 8000 映射到主机 8004，并通过 `env_file: .env` 在**运行时**注入配置；数据库 URL 指向 `/app/data/agent.db`，由命名卷 `agent_data` 持久化。worker 通过 Redis Streams 消费异步分析作业。

```mermaid
flowchart LR
    Host[主机:8004] --> App[容器 Uvicorn:8000]
    Env[本地 .env] -.运行时注入.-> App
    App --> Vol[agent_data 卷中的 SQLite]
    App --> Redis[Redis Streams]
    Worker --> Redis
    Worker --> Vol
```

这仍是最小部署：Redis 仅用于单 worker 的异步分析队列，SQLite 单卷仍保存业务数据。多 worker、MySQL、分布式锁和故障注入应由真实的并发/负载数据证明有必要后再引入。

### 空的 `__init__.py` 文件

`app/__init__.py`、`app/routers/__init__.py`、`app/services/__init__.py`、`scripts/__init__.py` 都是包边界标记。当前没有初始化逻辑是正常的，避免在 import 时做 I/O、创建连接或读取配置。尤其 `scripts/__init__.py` 让 `python -m scripts.evaluate` 这种模块化执行方式稳定工作。

---

## 13. 一次完整演示应该如何走

以下是最适合先理解再演示的无外部成本流程：

1. 启动服务，调用 `POST /tasks` 创建主题。
2. 调用 `POST /tasks/{task_id}/run`，默认 fixture 将文章清洗、分析、保存，并自动为中高风险项创建基线告警。
3. 调用 `GET /alerts`，核对每条 `evidence` 确实出现在文章标题或正文。
4. 为演示 Agent，另建一个任务，再调用 `POST /tasks/{task_id}/run?create_alerts=false`。
5. 配置好 LLM 后，调用 `POST /agents/tasks/{task_id}/runs?engine=manual`。
6. 调用 `GET /agents/traces/{trace_id}`，逐步解释模型选择了什么工具、工具返回了什么、为何最终创建或不创建告警。
7. 用 `engine=langgraph` 对照运行，比较 trace 语义，而不是先宣称哪个框架更先进。

### 当前阶段真实的限制

- 纯中文实时主题匹配尚不完善。
- URL 规范化会剔除 `utm_*`、`gclid`、`fbclid` 和 fragment，同时保留业务 query 参数。
- 正式评估集尚未完成：需要至少 120 篇真实文章、人工标注、开发/测试分离。
- 任务结果查询已支持 `limit`/`offset` 分页；异步分析作业支持 Redis Streams、幂等键、重试和死信流。仍暂无认证、权限、多 worker 锁和 MySQL 迁移，这些是 MVP 范围控制，不是遗漏后假装不存在。
- LangGraph 已用于对照编排，但没有 checkpointer 或中断恢复；在没有负载/恢复需求证据前不应堆叠基础设施。

---

## 14. 面试表达与下一步学习

完成当前版本后，你不应只说“我用了 FastAPI、LangGraph 和 DeepSeek”。更好的表达是：

> 我实现了一个可追溯的新闻风险告警 MVP。采集结果与告警决策解耦；规则和 LLM 共用证据约束；Agent 被限制在四个类型化工具内，重复调用、token、超时和每步审计都有明确处理；我还准备了人工标注和 precision/recall/evidence citation 的评估管道。当前正式评估集仍在收集，因此不会把 smoke 测试当性能结论。

这段话的可信度来自你能回答追问，而不是术语数量。当前主线已经暂停在“可演示、可测试、可审计”的完成状态；后续按需求选择：

1. 可选离线扩展：收集并人工标注至少 120 篇真实文章，严格区分开发集和测试集，再报告三种策略的真实指标。
2. 可扩展项：根据真实错误案例改进中文匹配、URL 去重或规则，而不是先接入更多框架。
3. 只有出现明确的吞吐、并发或恢复需求，才引入多 worker 锁、MySQL 或 LangGraph checkpointer。

当你能从一条 `Alert` 反向走到 `Result`、原始证据、`AgentStep` 和 `AgentTrace`，再正向解释每个约束为何存在，你就不再是在“调用 Agent 框架”，而是在完成一个可验证的 Agent 系统。

---

# 逐文件完整代码与讲解

> 每个文件均按“完整代码在前，讲解在后”的顺序组织。运行产物、密钥和虚拟环境仍不纳入。


前面的章节按系统链路组织，适合先建立全局理解。本附录换成“打开一个文件时，你应该如何读它”的视角。除明确标为运行产物、缓存或密钥文件外，当前项目中每个手写文件都会在这里出现。

## A.1 环境文件

### `requirements.txt`：运行时能力的边界

#### 完整代码

````text
fastapi>=0.115,<1.0
uvicorn[standard]>=0.30,<1.0
sqlalchemy>=2.0,<3.0
aiosqlite>=0.20,<1.0
pydantic-settings>=2.4,<3.0
pytest>=8.0,<9.0
pytest-anyio>=0.0.0,<1.0
httpx>=0.27,<1.0
langgraph>=0.2,<1.0
````


逐行读它，不要只把它当安装命令的输入：

```text
fastapi>=0.115,<1.0
uvicorn[standard]>=0.30,<1.0
sqlalchemy>=2.0,<3.0
aiosqlite>=0.20,<1.0
pydantic-settings>=2.4,<3.0
pytest>=8.0,<9.0
pytest-anyio>=0.0.0,<1.0
httpx>=0.27,<1.0
langgraph>=0.2,<1.0
```

- `>=0.115,<1.0` 不是锁死一个版本，而是接受同一大版本内的兼容更新。它降低安装冲突风险，但也意味着不同时间安装可能得到不同的小版本；正式交付要再配合 lock 文件。
- `uvicorn[standard]` 的方括号表示额外依赖组。它通常提供更快的事件循环、文件监听等开发体验，而 FastAPI 本身只负责定义 ASGI 应用。
- `sqlalchemy` 只提供 ORM/SQL 抽象，`aiosqlite` 才让 SQLite 能被异步引擎使用。少装后者时，`sqlite+aiosqlite://` 这种 URL 会失败。
- `pytest-anyio` 让 `@pytest.mark.anyio` 能运行协程测试；它不是生产依赖，却放在同一个最小依赖文件中以简化学习环境。
- `langgraph` 被限定在 `<1.0`，因为当前图 API 可能在主版本升级中变化。

**阅读问题**：如果代码只使用 `httpx.AsyncClient`，为什么不能用同步的 `requests` 直接替代？答：可以，但会在 FastAPI 的 async 路径中阻塞事件循环；除非把同步调用放进线程，当前方式更自然。

### `.env.example`：配置字段的字典

#### 完整代码

````text
APP_ENV=development
DATABASE_URL=sqlite+aiosqlite:///./agent.db
LOG_LEVEL=INFO
NEWS_MAX_AGE_HOURS=72
GNEWS_API_KEY=
GNEWS_API_BASE_URL=https://gnews.io/api/v4
GNEWS_MAX_RESULTS=10
# 可选的 OpenAI 兼容 LLM 配置。不填写时，仍可使用确定性规则降级方案进行本地演示和测试。
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
AGENT_MAX_STEPS=5
AGENT_MAX_TOTAL_TOKENS=4000
AGENT_LLM_TIMEOUT_SECONDS=20
AGENT_TOOL_TIMEOUT_SECONDS=10
````


模板中的每个字段都有代码归宿，不是“可有可无的注释”。

| 模板字段 | `Settings` 字段 | 实际消费者 | 含义 |
| --- | --- | --- | --- |
| `APP_ENV` | `app_env` | 当前仅供环境标记 | 不应在业务逻辑中偷偷改变安全策略 |
| `DATABASE_URL` | `database_url` | `database.py` | 选择本地 SQLite 或容器内 SQLite |
| `LOG_LEVEL` | `log_level` | 当前预留 | 尚未接入 logging 配置 |
| `NEWS_MAX_AGE_HOURS` | `news_max_age_hours` | RSS、GNews、分析编排 | 文章过期阈值 |
| `GNEWS_*` | `gnews_*` | `GNewsFetcher` | GNews 地址、key、条数 |
| `LLM_*` | `llm_*` | 情感分析、Agent 模型 | OpenAI 兼容接口的完整三元组 |
| `AGENT_*` | `agent_*` | 两个 Agent engine | 步数、token、模型/工具超时 |

空字符串与没有变量不是完全同一概念：Pydantic 会把空的 `LLM_API_KEY=` 读为 `""`，而 `analyze_with_fallback()` 通过 `all(...)` 将空字符串视为“不完整配置”。这正好符合模板默认无密钥也能跑规则的预期。

### `.gitignore`：哪些东西不属于源代码

#### 完整代码

````text
.env
.venv/
__pycache__/
.pytest_cache/
*.py[cod]
agent*.db
````


逐项解释：`.env` 防止密钥提交；`.venv/` 防止把本机解释器和二进制包提交；`__pycache__/` 与 `*.py[cod]` 是 Python 可再生成的字节码；`.pytest_cache/` 是测试缓存；`agent*.db` 则屏蔽演示数据库和历史备份。

一个常见误会是“写进 `.gitignore` 就等于安全”。若某密钥文件已经被 Git 跟踪，后来再加入 ignore 并不会把它从历史中移除。正确流程是撤销跟踪、清理历史（必要时）并轮换密钥。

### `Dockerfile`：一层一层地构建运行环境

#### 完整代码

````dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY evaluation ./evaluation
COPY knowledge ./knowledge
COPY scripts ./scripts
COPY README.md ./README.md

ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
````


按 Docker 构建顺序阅读：

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY evaluation ./evaluation
COPY knowledge ./knowledge
COPY scripts ./scripts
COPY README.md ./README.md
```

第一层确定基础 OS 和 Python；`WORKDIR` 让之后所有相对路径以 `/app` 为起点；先复制 requirements 再安装能复用依赖缓存。代码变化通常不会导致依赖层重建。之后复制的目录分别是服务、评估数据、政策与 fixture、命令脚本，以及文档。

```dockerfile
ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`EXPOSE` 是镜像元数据，不会真的把端口映射到宿主机；真正映射由 Compose 的 `ports` 负责。`--host 0.0.0.0` 则必须有，否则 Uvicorn 可能只监听容器内部的 loopback 地址，宿主机访问不到。

当前 Dockerfile 没有复制 `tests/`，这是正确的运行镜像取舍。测试应在 CI 或独立测试镜像运行，不应使生产运行镜像变大。它也没有复制 `.env`，密钥只应由运行环境注入。

### `docker-compose.yml`：把镜像变成一次可运行的服务

#### 完整代码

````yaml
services:
  app:
    build: .
    ports:
      - "8004:8000"
    env_file:
      - .env
    environment:
      DATABASE_URL: sqlite+aiosqlite:////app/data/agent.db
    volumes:
      - agent_data:/app/data

volumes:
  agent_data:
````


```yaml
services:
  app:
    build: .
    ports:
      - "8004:8000"
    env_file:
      - .env
    environment:
      DATABASE_URL: sqlite+aiosqlite:////app/data/agent.db
    volumes:
      - agent_data:/app/data
```

`build: .` 以当前 `backend` 目录为构建上下文；`8004:8000` 左侧是主机端口，右侧是容器端口；`env_file` 只在容器启动时读取本地密钥。`environment` 中的 `DATABASE_URL` 会覆盖 `.env` 里的同名变量，使容器不能意外写进镜像工作目录，而是写到卷挂载的 `/app/data`。

文件底部的 `volumes: agent_data:` 声明一个 Docker 管理的命名卷。删除容器后数据仍在；删除该命名卷才会删除数据。因此排查“为什么旧任务还存在”时，首先看是否复用了这个卷。

### `README.md`：用户的可执行入口

#### 完整代码

````markdown
# AI 舆情风险告警服务

## 本地运行

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

打开 `http://127.0.0.1:8000/docs`，按以下步骤演示 MVP：

1. 调用 `POST /tasks`，请求体为 `{"topic": "Tesla reputation risk"}`。
2. 调用 `POST /tasks/{task_id}/run`，默认使用 `source=fixture`。
3. 调用 `GET /tasks/{task_id}/results` 查看文章和分析结果。结果较多时使用
   `?limit=20&offset=0` 分页，`limit` 的取值范围为 1 到 100。
4. 调用 `GET /alerts` 查看带证据的告警。
5. 重复第 2 步，确认重复文章不会产生重复告警。

如果只想摄入和分析文章、不希望规则基线自动创建告警，可传入
`create_alerts=false`，再通过受控 Agent 的 `create_alert` 工具决定是否告警：

```text
POST /tasks/{task_id}/run?create_alerts=false
POST /agents/tasks/{task_id}/runs?engine=manual
```

## 运行受控 Agent

任务至少完成一篇文章的分析后，调用：

```text
POST /agents/tasks/{task_id}/runs
```

追加 `?engine=langgraph` 可运行 StateGraph 对照实现；默认的
`engine=manual` 使用手写 ReAct 循环。二者使用相同的工具和边界条件，便于比较 trace。

Agent 只能搜索任务结果、读取本地告警策略、核验文章和创建带证据的告警。同一次
Agent 运行必须先成功核验文章，才能为该文章创建告警。每次运行最多五步；重复工具调用、
超时或耗尽 token 预算都会停止。可通过以下接口查看记录的执行过程：

```text
GET /agents/traces/{trace_id}
```

Agent 接口会使用配置的 LLM，因此可能产生模型费用。自动化测试使用脚本化模型，
不会调用外部 API。

运行接口传入 `source=rss` 时会查询 Google News RSS。该路径依赖网络，且不在自动化测试范围内。

## 运行测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 评估策略

使用 smoke 数据集运行离线规则基线：

```powershell
.\.venv\Scripts\python.exe -m scripts.evaluate --strategy rules
```

`llm` 和 `agent` 策略会调用已配置的模型，可能产生费用。smoke 数据集只用于验证评估
管道，不能作为正式性能结论；报告 benchmark 前应遵循 `evaluation/annotation_guide.md`。

## 收集标注候选

GNews 只用于收集未标注候选，标签仍应由人工依据
`evaluation/annotation_guide.md` 给出：

```powershell
.\.venv\Scripts\python.exe -m scripts.collect_annotation_candidates --topic "Tesla reputation risk" --query "Tesla" --output evaluation\candidates.jsonl
```

监控主题与 GNews 查询词应分开。像 `Tesla` 这样的实体词通常比完整业务短语有更好的召回；
不要连续重复请求，因为 GNews 有短时限流。

将候选转为可在 Excel 或其他表格工具中标注的 CSV：

```powershell
.\.venv\Scripts\python.exe -m scripts.prepare_annotation_sheet --input evaluation\candidates.jsonl
```

人工审核后，至少验证 120 条完整记录并生成 benchmark 数据集：

```powershell
.\.venv\Scripts\python.exe -m scripts.validate_annotations --input evaluation\annotation_sheet.csv --output evaluation\test.jsonl
```

在调节规则或提示词前，使用记录的随机种子切分已验证数据。最终比较前不要修改测试集：

```powershell
.\.venv\Scripts\python.exe -m scripts.split_evaluation_dataset --input evaluation\labeled.jsonl --development-output evaluation\development.jsonl --test-output evaluation\test.jsonl --seed 42
```

## Docker

最小部署使用命名 SQLite 数据卷。在没有负载或并发测量证据前，项目不会启动 Redis 或 MySQL：

```powershell
docker compose up --build
```

API 将在 `http://127.0.0.1:8004` 提供服务。`.env` 只保留在本地；Compose 会读取它，
但镜像和仓库都不会包含它。

## 可选 LLM 配置

服务默认使用确定性规则，因此即使没有 API key 也能演示和测试。若要使用 OpenAI 兼容的
chat-completions API，在 `.env` 中配置以下三项：

```text
LLM_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=your-key
LLM_MODEL=your-model
```

LLM 输出必须通过 schema 校验，且引用的证据必须是输入原文的精确片段。发生超时、响应无效
或证据不合法时，系统会降级到规则分析，并在结果中记录降级原因。
````


README 的价值在于将正确调用顺序写出来：先创建 Task，再 run 产生 Result，之后才有 Alert 或 Agent。特别是以下两种路径不能混淆：

```text
基线路径：run(create_alerts=true) -> 自动告警
Agent 路径：run(create_alerts=false) -> Agent 工具决定告警
```

它还把付费边界写在命令旁边：`rules` 离线，`llm`/`agent` 会调用模型；RSS 和 GNews 依赖网络。好的 README 应当让用户在花钱、等待或操作真实数据前就知道后果。

## A.2 应用装配与数据库

### `app/config.py`：从环境变量到类型安全对象

#### 完整代码

````python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./agent.db"
    log_level: str = "INFO"
    news_max_age_hours: int = 72
    gnews_api_key: str | None = None
    gnews_api_base_url: str = "https://gnews.io/api/v4"
    gnews_max_results: int = 10
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    agent_max_steps: int = 5
    agent_max_total_tokens: int = 4000
    agent_llm_timeout_seconds: float = 20.0
    agent_tool_timeout_seconds: float = 10.0

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
````


```python
class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./agent.db"
    ...
```

继承 `BaseSettings` 后，Pydantic 会按字段名寻找环境变量；默认值只在变量不存在或未通过覆盖时使用。这里 `gnews_api_key`、`llm_base_url`、`llm_api_key`、`llm_model` 标为 `str | None`，表明它们在离线模式可以缺失，而 Agent 的数值限制有可运行默认值。

```python
model_config = SettingsConfigDict(env_file=".env", extra="ignore")
```

这行只定义“如何加载”，不在 import 时主动打印任何配置。`extra="ignore"` 的好处是同一 `.env` 有其他工具的变量也不会报错；坏处是拼错变量名时可能静默地使用默认值。因此启动真实 LLM 之前应观察 API 返回的 `analyzer`，而不是仅凭“我写了 .env”相信已经生效。

`@lru_cache` 使 `get_settings()` 在一个进程内只实例化一次。它适合不会热更新的服务配置；若你将来做动态配置中心，不能继续假设这个函数会反映每次文件改动。

### `app/database.py`：引擎、会话与资源生命周期

#### 完整代码

````python
from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

def create_database_engine(database_url: str):
    database_engine = create_async_engine(database_url, echo=False)
    if database_engine.url.get_backend_name() == "sqlite":
        event.listen(database_engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
    return database_engine


def _enable_sqlite_foreign_keys(dbapi_connection, _: object) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


settings = get_settings()
engine = create_database_engine(settings.database_url)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


async def init_db() -> None:
    # 导入模型会把对应的数据表注册到 Base.metadata。
    from app.models import Base  # noqa: PLC0415

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    await engine.dispose()
````


文件最先引入 `event`、异步 Session 工具和 `get_settings`。`create_database_engine(database_url)` 不直接只供全局变量使用，测试也能传入 `sqlite+aiosqlite:///:memory:` 创建隔离数据库。

```python
database_engine = create_async_engine(database_url, echo=False)
if database_engine.url.get_backend_name() == "sqlite":
    event.listen(database_engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
```

SQLAlchemy 的异步引擎内部仍有同步底层 engine，因此监听目标是 `sync_engine`。`connect` 会在每条 DBAPI 连接建立时触发，不是只在应用启动时触发一次。回调里取得 cursor、执行 PRAGMA、再 `close()`，防止 cursor 资源泄漏。

全局 `engine` 由配置 URL 建立，`SessionLocal` 是工厂而非 Session 实例。`get_db()` 的 `async with` 意味着 FastAPI 请求结束时 session 会关闭；路由拿到的是一个“本请求专用的工作台”。

`init_db()` 中延迟导入 `Base` 有两层原因：避免模块顶层的循环依赖，也让 `app.models.__init__` 载入各表定义。`connection.run_sync(Base.metadata.create_all)` 是把同步的建表动作桥接进异步连接。

### `app/main.py`：服务从启动到关闭

#### 完整代码

````python
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import close_db, init_db
from app.routers import agents, alerts, tasks


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(title="AI Sentiment Alert Service", lifespan=lifespan)
app.include_router(tasks.router)
app.include_router(alerts.router)
app.include_router(agents.router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
````


`@asynccontextmanager` 包住的 `lifespan` 有两个阶段：`yield` 前是启动，后是关闭。此处没有吞掉初始化异常，所以数据库建表失败时服务不会装作健康地启动。

```python
app = FastAPI(title="AI Sentiment Alert Service", lifespan=lifespan)
app.include_router(tasks.router)
app.include_router(alerts.router)
app.include_router(agents.router)
```

`include_router` 将每个领域的 URL 组合到同一个 ASGI 应用。`/health` 返回固定 `{"status": "ok"}`，这是 liveness 检查，而不是证明数据库、RSS、GNews、LLM 都可用的 readiness 检查。若日后需要区分，应新增明确的 readiness endpoint，并避免每次健康检查产生模型费用。

### `app/__init__.py`

#### 完整代码

````python
"""AI 舆情风险告警服务。"""
````


该文件为空。现代 Python 的 namespace package 有时不强制需要它，但显式保留能让包边界、测试导入和许多工具的行为更稳定。空文件本身没有执行逻辑，也不应成为放全局副作用的地方。

## A.3 ORM 表：从父子关系读出数据约束

### `app/models/base.py`

#### 完整代码

````python
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampedModel:
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: str(uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
````


```python
def utc_now() -> datetime:
    return datetime.now(timezone.utc)
```

这不是普通 `datetime.now()`：它返回带 `timezone.utc` 的 aware datetime。若把 naive 和 aware datetime 混存，比较发布时间时非常容易抛异常或产生错误排序。

`TimestampedModel` 不是 SQLAlchemy 的 `Base` 子类，而是 mixin。任何表按 `class Task(TimestampedModel, Base)` 继承时都会得到：

- UUID 字符串主键，默认通过 `uuid4()` 生成；
- `created_at`，插入时设定；
- `updated_at`，插入以及 ORM 更新时设定。

`onupdate=utc_now` 只会在 SQLAlchemy 执行相应 UPDATE 时触发；如果绕过 ORM 直接执行原生 SQL，需要自己维护更新时间。

### `app/models/task.py`

#### 完整代码

````python
from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class Task(TimestampedModel, Base):
    __tablename__ = "tasks"

    topic: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
````


`__tablename__ = "tasks"` 是真实表名。`topic` 是 `String(255)`，同时唯一和有索引；唯一性由数据库保底，索引服务于按主题的查找。`is_active` 默认 `True`，当前并没有停用 API，但 `run_task` 已为未来停用行为做好拒绝执行的分支。

### `app/models/result.py`

#### 完整代码

````python
from typing import Any

from sqlalchemy import ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class Result(TimestampedModel, Base):
    __tablename__ = "results"
    __table_args__ = (UniqueConstraint("task_id", "source_url", name="uq_result_task_source"),)

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    source_url: Mapped[str] = mapped_column(String(2048))
    title: Mapped[str] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
````


`__table_args__` 中的唯一约束命名为 `uq_result_task_source`。显式命名在数据库报错、迁移和跨数据库排障时比匿名约束更可读。

`analysis` 可空的原因是领域上允许文章先被保存、后续再补分析；当前流程会立即填入。它的类型注解 `dict[str, Any] | None` 描述 Python 侧形状，`JSON` 描述数据库侧存储格式，两者都需要。

### `app/models/alert.py`

#### 完整代码

````python
from typing import Any

from sqlalchemy import ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class Alert(TimestampedModel, Base):
    __tablename__ = "alerts"

    result_id: Mapped[str] = mapped_column(ForeignKey("results.id"), unique=True)
    risk_level: Mapped[str] = mapped_column(String(32), index=True)
    summary: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    extra_info: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    is_read: Mapped[bool] = mapped_column(default=False)
````


`result_id` 是外键且唯一，形成 `Result 0..1 -> Alert`。`risk_level` 加索引预备按风险筛选，但当前 API 还没有筛选参数。`extra_info` 当前写入 `{"created_by": "agent"}`，用于区分 Agent 告警与基线告警；不要依赖 summary 的文字猜来源。

### `app/models/agent_trace.py`

#### 完整代码

````python
from typing import Any

from sqlalchemy import ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class AgentTrace(TimestampedModel, Base):
    __tablename__ = "agent_traces"

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON)
    termination_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
````


Trace 不保存“模型完整思考过程”，而保存结构化输入、状态、终止原因。这样既能审计控制流，又避免把不可验证的内部推理当作系统事实。`termination_reason` 可空，正好表示还在 running 或异常中断前未写最终原因的状态。

### `app/models/agent_step.py`

#### 完整代码

````python
from typing import Any

from sqlalchemy import ForeignKey, JSON, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class AgentStep(TimestampedModel, Base):
    __tablename__ = "agent_steps"

    trace_id: Mapped[str] = mapped_column(ForeignKey("agent_traces.id"), index=True)
    step_number: Mapped[int] = mapped_column(Integer)
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
````


Step 的 `tool_name`、输入输出、耗时和错误都允许空：最终回答步骤没有工具名和工具输入；重复工具调用步骤可能没有输出；模型超时则可能没有一个可写入的步骤。这种可空设计是由状态机分支决定的，不是随意放宽字段。

目前 `AgentStep` 没有 `(trace_id, step_number)` 唯一约束。正常 Engine 每轮递增且单运行是串行的，所以能工作；未来加入并发恢复/重试时，应考虑在数据库层增加该约束。

### `app/models/__init__.py`

#### 完整代码

````python
from app.models.agent_step import AgentStep
from app.models.agent_trace import AgentTrace
from app.models.alert import Alert
from app.models.base import Base
from app.models.result import Result
from app.models.task import Task

__all__ = ["AgentStep", "AgentTrace", "Alert", "Base", "Result", "Task"]
````


它按顺序导入 `AgentStep`、`AgentTrace`、`Alert`、`Base`、`Result`、`Task`，并在 `__all__` 声明公开导出。两处功能分别是：保证导入包时模型注册到 metadata；限制 `from app.models import *` 时对外暴露的名字。前者是本项目真正依赖的行为，后者是可读性约定。

## A.4 API Schema：存储模型之外的第二份契约

### `app/schemas.py`

#### 完整代码

````python
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskCreate(BaseModel):
    topic: str = Field(min_length=2, max_length=255)

    @field_validator("topic")
    @classmethod
    def strip_topic(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("topic must contain at least two non-space characters")
        return stripped


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    topic: str
    is_active: bool
    created_at: datetime


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    result_id: str
    risk_level: str
    summary: str
    evidence: str
    is_read: bool
    created_at: datetime


class RunTaskResponse(BaseModel):
    fetched_articles: int
    new_results: int
    created_alerts: int
    skipped_duplicates: int
    analyzer: str


class AgentRunResponse(BaseModel):
    trace_id: str
    status: str
    termination_reason: str
    total_tokens: int
    summary: str | None


class AgentStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_number: int
    tool_name: str | None
    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | None
    duration_ms: int | None
    error_message: str | None
    created_at: datetime


class AgentTraceSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    status: str
    termination_reason: str | None
    created_at: datetime


class AgentTraceResponse(AgentTraceSummaryResponse):
    input_data: dict[str, Any]
    steps: list[AgentStepResponse]
````


`TaskCreate` 的 `topic` 有两层验证。`Field(min_length=2, max_length=255)` 先验证原始字符串长度，`strip_topic()` 再去掉两端空格后检查至少两个字符。这避免 `"  a"` 和 `"  "` 等边界输入滑过。

所有 `*Response` 不直接返回完整 SQLAlchemy 表字段。例如 `TaskResponse` 没有 `updated_at`，`AlertResponse` 没有 `extra_info`，这是 API 版本稳定性的开始：内部字段可以演进，不必立刻变成外部承诺。

`AgentTraceResponse(AgentTraceSummaryResponse)` 使用继承，复用 ID、任务、状态、终止原因、创建时间，再增加输入与步骤；不要在列表接口返回每步完整 JSON，否则 trace 多时会造成不必要的查询与响应膨胀。

## A.5 服务层：把外部世界变成可分析对象

### `app/services/fetcher.py`

#### 完整代码

````python
import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import quote_plus, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

from app.config import get_settings


@dataclass(frozen=True)
class NewsArticle:
    title: str
    source_url: str
    content: str
    published_at: datetime | None = None

 
class FixtureFetcher:
    def __init__(self, fixture_path: Path | None = None) -> None:
        backend_dir = Path(__file__).resolve().parents[2]
        self.fixture_path = fixture_path or backend_dir / "knowledge" / "seed_articles.json"

    async def fetch(self, topic: str) -> list[NewsArticle]:
        payload = await asyncio.to_thread(self.fixture_path.read_text, encoding="utf-8")
        articles = json.loads(payload)
        loaded = [
            NewsArticle(
                title=item["title"],
                source_url=item["source_url"],
                content=item["content"],
                published_at=datetime.fromisoformat(item["published_at"]),
            )
            for item in articles
        ]
        # fixture 按场景预先整理，因此主题措辞变化不会改变离线演示结果。
        return normalize_articles(loaded, topic="", max_age=None)


class GoogleNewsRssFetcher:
    base_url = "https://news.google.com/rss/search"

    def __init__(self, max_age_hours: int = 72) -> None:
        self.max_age = timedelta(hours=max_age_hours)

    async def fetch(self, topic: str) -> list[NewsArticle]:
        url = f"{self.base_url}?q={quote_plus(topic)}&hl=en-US&gl=US&ceid=US:en"
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        return normalize_articles(self.parse(response.text), topic, self.max_age)

    @staticmethod
    def parse(xml_content: str) -> list[NewsArticle]:
        root = ElementTree.fromstring(xml_content)
        articles: list[NewsArticle] = []
        for item in root.findall("./channel/item"):
            title = item.findtext("title", default="").strip()
            source_url = item.findtext("link", default="").strip()
            description = unescape(item.findtext("description", default=""))
            published = item.findtext("pubDate")
            published_at = parsedate_to_datetime(published).astimezone(timezone.utc) if published else None
            if title and source_url:
                articles.append(NewsArticle(title, source_url, description, published_at))
        return articles


class GNewsFetcher:
    def __init__(self, api_key: str, base_url: str, max_results: int = 10) -> None:
        if not api_key:
            raise ValueError("GNews API key is not configured")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.max_results = max_results

    async def fetch(self, topic: str) -> list[NewsArticle]:
        params = {
            "q": topic,
            "lang": "en",
            "max": self.max_results,
            "apikey": self.api_key,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{self.base_url}/search", params=params)
            response.raise_for_status()
        return normalize_articles(
            self.parse(response.json()), topic, timedelta(hours=get_settings().news_max_age_hours)
        )

    @staticmethod
    def parse(payload: dict[str, object]) -> list[NewsArticle]:
        articles: list[NewsArticle] = []
        for item in payload.get("articles", []):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "")
            source_url = str(item.get("url") or "")
            content = str(item.get("description") or "")
            published = item.get("publishedAt")
            published_at = None
            if isinstance(published, str):
                published_at = datetime.fromisoformat(published.replace("Z", "+00:00"))
            if title and source_url:
                articles.append(NewsArticle(title, source_url, content, published_at))
        return articles


def normalize_articles(
    articles: list[NewsArticle], topic: str, max_age: timedelta | None
) -> list[NewsArticle]:
    """移除过期、重复、格式错误和与主题无关的新闻条目。"""
    topic_terms = set(re.findall(r"[a-z0-9]{3,}", topic.lower()))
    cutoff = datetime.now(timezone.utc) - max_age if max_age else None
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    normalized: list[NewsArticle] = []

    for article in articles:
        source_url = _canonical_url(article.source_url)
        title = _clean_text(article.title)
        content = _clean_text(article.content)
        searchable = f"{title} {content}".lower()
        if not source_url or not title:
            continue
        if max_age and article.published_at and article.published_at.astimezone(timezone.utc) < cutoff:
            continue
        if topic_terms and not any(term in searchable for term in topic_terms):
            continue
        title_key = title.casefold()
        if source_url in seen_urls or title_key in seen_titles:
            continue
        seen_urls.add(source_url)
        seen_titles.add(title_key)
        normalized.append(
            NewsArticle(title, source_url, content, article.published_at)
        )
    return normalized


def _canonical_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))


def _clean_text(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", unescape(value))
    return re.sub(r"\s+", " ", without_tags).strip()
````


这个文件可以按四段来读：数据结构、三个来源适配器、统一规范化、两个私有清洗函数。

#### `NewsArticle`

    @dataclass(frozen=True)
    class NewsArticle:
        title: str
        source_url: str
        content: str
        published_at: datetime | None = None

`frozen=True` 表明抓取结果在进入分析前不应被某个下游模块偷偷修改。抓取器返回的是“事实快照”；需要改变文本时应创建新对象或在 `normalize_articles()` 中统一处理。

#### `FixtureFetcher`

构造函数通过 `Path(__file__).resolve().parents[2]` 找到 `backend` 根目录，再拼接 `knowledge/seed_articles.json`。这比依赖当前 shell 的工作目录稳定：从项目根、backend 目录或测试运行时都能找到 fixture。

`asyncio.to_thread(self.fixture_path.read_text, encoding="utf-8")` 把阻塞的文件读取放入线程池。文件很小，性能收益有限，但它建立了一个正确的异步习惯：async 函数内部不要直接进行可能阻塞的 I/O。

JSON 被转换成 `NewsArticle` 时使用 `datetime.fromisoformat()`；fixture 时间格式错误会让任务失败，这比吞掉坏数据更容易发现。最后调用 `normalize_articles(loaded, topic="", max_age=None)`，故意关闭主题和时效筛选，只保留 URL、标题、文本清洗及去重。

#### `GoogleNewsRssFetcher`

`base_url` 是类级常量，构造时只保存时效窗口。`fetch()` 的 URL 同时带 `q`、语言、地区和订阅标识：`hl=en-US` 是页面语言，`gl=US` 是地区，`ceid=US:en` 是 RSS 客户端标记，并不是业务主题过滤。

`response.raise_for_status()` 让 4xx/5xx 变成异常而不是把错误页面当 XML。`parse()` 对每个 `<item>` 提取标题、link、description、pubDate；HTML description 先 `unescape()`，之后由统一清洗器移除标签。没有标题或 URL 的 item 会跳过，因为后续 Result 必须具备这两个字段。

#### `GNewsFetcher`

构造时 `.rstrip("/")` 防止 `base_url` 已有尾斜杠时生成 `//search`；空 key 立刻抛 `ValueError`，把配置错误放在任务开始之前暴露。请求参数使用字典交给 httpx 编码，避免手拼 URL 时遗漏转义。

`parse(payload: dict[str, object])` 对第三方 JSON 做了保守读取：`payload.get("articles", [])` 中的子项不是字典就跳过。`publishedAt` 的 `Z` 被替换为 `+00:00`，兼容 `datetime.fromisoformat()`。

#### `normalize_articles()`

    topic_terms = set(re.findall(r"[a-z0-9]{3,}", topic.lower()))
    cutoff = datetime.now(timezone.utc) - max_age if max_age else None

主题词集合只保留长度至少 3 的英文/数字 token，目的是过滤 RSS 中无关 item，但这也是中文检索的已知限制。时效比较前调用 `astimezone(timezone.utc)`，避免 feed 使用不同偏移量时直接比较出错。

循环内的顺序很有讲究：先 canonicalize URL 和清洗文本，再做格式、时间、主题、去重判断。这样“同一 URL 只差 fragment”能在去重前合并；标题去重使用 `casefold()` 而非简单 `lower()`，对非 ASCII 文本更适合。

#### `_canonical_url()` 与 `_clean_text()`

`urlsplit()` 把 URL 拆分，scheme 和 netloc 不合法时返回空字符串，后续统一 `if not source_url` 丢弃。规范化会过滤 `utm_*`、`gclid`、`fbclid` 和 fragment，但保留业务 query 参数，避免追踪参数制造重复文章。

`_clean_text()` 先把 HTML 实体反解，再用正则替换标签为空格，最后压缩连续空白。标签替换为空格而不是空字符串，是为了避免 `<b>data</b><i>breach</i>` 变成 `databreach`，破坏风险词匹配。

### `app/services/sentiment.py`

#### 完整代码

````python
from dataclasses import dataclass, replace
import json
import re
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings


NEGATIVE_TERMS = {
    "fraud": 3,
    "investigation": 3,
    "recall": 3,
    "lawsuit": 2,
    "crash": 2,
    "data breach": 3,
    "protest": 2,
    "delay": 1,
    "complaint": 1,
    "decline": 1,
}


@dataclass(frozen=True)
class SentimentAnalysis:
    sentiment: str
    risk_level: str
    should_alert: bool
    summary: str
    evidence: str
    analyzer: str = "rule_based"
    fallback_reason: str | None = None
    total_tokens: int | None = None


class LlmAnalysisPayload(BaseModel):
    sentiment: Literal["negative", "neutral", "positive"]
    risk_level: Literal["low", "medium", "high"]
    should_alert: bool
    summary: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)


class RuleBasedSentimentAnalyzer:
    """当 LLM 不可用或输出无效时使用的确定性降级方案。"""

    def analyze(self, title: str, content: str) -> SentimentAnalysis:
        text = f"{title} {content}".lower()
        matched_terms = [term for term in NEGATIVE_TERMS if term in text]
        score = sum(NEGATIVE_TERMS[term] for term in matched_terms)
        evidence = self._evidence(title, content, matched_terms)

        if score >= 3:
            risk_level = "high"
        elif score >= 1:
            risk_level = "medium"
        else:
            risk_level = "low"

        return SentimentAnalysis(
            sentiment="negative" if score else "neutral",
            risk_level=risk_level,
            should_alert=risk_level in {"high", "medium"},
            summary=f"Matched risk terms: {', '.join(matched_terms) or 'none'}.",
            evidence=evidence,
        )

    @staticmethod
    def _evidence(title: str, content: str, terms: list[str]) -> str:
        if not terms:
            return title
        if any(term in title.lower() for term in terms):
            return title
        for sentence in re.split(r"(?<=[.!?])\s+", content):
            if any(term in sentence.lower() for term in terms):
                return sentence[:500]
        return title


class OpenAICompatibleSentimentAnalyzer:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def analyze(self, title: str, content: str) -> SentimentAnalysis:
        source = f"TITLE: {title}\nCONTENT: {content[:6000]}"
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Assess reputation risk. Return JSON only with sentiment, risk_level, "
                        "should_alert, summary, and evidence. evidence must be an exact substring "
                        "from the supplied source."
                    ),
                },
                {"role": "user", "content": source},
            ],
            "temperature": 0,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            response.raise_for_status()

        response_json = response.json()
        content_json = response_json["choices"][0]["message"]["content"]
        return self._parse_content(
            content_json,
            source,
            total_tokens=response_json.get("usage", {}).get("total_tokens"),
        )

    @staticmethod
    def _parse_content(
        content_json: str, source: str, total_tokens: int | None = None
    ) -> SentimentAnalysis:
        result = LlmAnalysisPayload.model_validate(json.loads(content_json))
        if result.evidence not in source:
            raise ValueError("LLM evidence is not an exact source fragment")
        return SentimentAnalysis(
            **result.model_dump(), analyzer="llm", total_tokens=total_tokens
        )


async def analyze_with_fallback(title: str, content: str) -> SentimentAnalysis:
    settings = get_settings()
    fallback = RuleBasedSentimentAnalyzer()
    if not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
        return fallback.analyze(title, content)

    try:
        return await OpenAICompatibleSentimentAnalyzer(
            settings.llm_base_url, settings.llm_api_key, settings.llm_model
        ).analyze(title, content)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        return replace(
            fallback.analyze(title, content),
            analyzer="rule_based_fallback",
            fallback_reason=str(error)[:500],
        )
````


#### 领域结果与风险词

`SentimentAnalysis` 用 dataclass 承载规则和 LLM 的共同输出；`analyzer`、`fallback_reason`、`total_tokens` 是可观测性字段，不应被下游忽略。`NEGATIVE_TERMS` 的值是权重而不是概率，它只是一个可解释阈值基线。

#### `RuleBasedSentimentAnalyzer.analyze()`

函数把标题和正文拼接为小写文本，计算每个词是否出现。这里是“每个词最多计一次”，同一篇文章出现三次 `complaint` 不会累计三分；如果你想按次数计分，需要改变逻辑并重新做标注集验证。

分级分支先决定 `risk_level`，再用 `risk_level in {"high", "medium"}` 决定 `should_alert`，避免出现 `high` 却不告警的矛盾状态。摘要列出命中的词，为人工排查保留解释入口。

#### `_evidence()`

它先看风险词是否直接出现在标题，随后用 `re.split(r"(?<=[.!?])\\s+", content)` 简单按英文句末切分正文，命中后截断到 500 字符。最后退回标题，因此即使正文没有标准句号，也能返回一个输入片段。

这段代码的强约束不是“证据一定最完整”，而是“证据一定来自输入”。复杂语言、引号和中文句号会让分句质量下降；改进时应补充多语言测试，而非只改正则后凭感觉上线。

#### `LlmAnalysisPayload`

`Literal` 把 `sentiment` 限制为 negative/neutral/positive，把 `risk_level` 限制为 low/medium/high。`Field(min_length=1, max_length=500)` 让空摘要和过长证据在解析阶段失败。模型返回字符串 `"high "` 也不会被自动 trim，这种严格性有利于发现提示词或供应商格式问题。

#### `OpenAICompatibleSentimentAnalyzer.analyze()`

发送给模型的 `source` 明确加上 `TITLE:` 和 `CONTENT:`，并将正文截到 6000 字符，避免超长文章无限消耗上下文。system message 同时要求 JSON 字段和精确证据；`temperature=0` 追求同一输入的相对稳定性，但不等于绝对确定。

响应读取路径 `choices[0].message.content` 是 OpenAI Chat Completions 的约定。任何缺字段都会在 `KeyError` 或 Pydantic 验证错误中暴露给上层 fallback。`usage.total_tokens` 可能缺失，解析时保留 `None`。

#### `analyze_with_fallback()`

先构造规则分析器，保证无论配置是否完整都有 fallback。只要三项 LLM 设置不全，就不发网络请求；配置完整时再 try/except 捕获网络、响应结构、JSON 和验证错误。`dataclasses.replace()` 复制规则结果，仅修改 `analyzer="rule_based_fallback"` 和原因，不会破坏原有证据和风险结论。

### `app/services/analyzer.py`

#### 完整代码

````python
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, Result, Task
from app.config import get_settings
from app.services.fetcher import FixtureFetcher, GNewsFetcher, GoogleNewsRssFetcher
from app.services.sentiment import analyze_with_fallback


@dataclass(frozen=True)
class AnalysisRun:
    fetched_articles: int
    new_results: int
    created_alerts: int
    skipped_duplicates: int
    analyzer: str


async def analyze_task(
    session: AsyncSession,
    task: Task,
    source: str = "fixture",
    *,
    create_alerts: bool = True,
) -> AnalysisRun:
    max_age_hours = get_settings().news_max_age_hours
    if source == "fixture":
        fetcher = FixtureFetcher()
    elif source == "rss":
        fetcher = GoogleNewsRssFetcher(max_age_hours=max_age_hours)
    else:
        settings = get_settings()
        fetcher = GNewsFetcher(
            settings.gnews_api_key or "",
            settings.gnews_api_base_url,
            settings.gnews_max_results,
        )
    articles = await fetcher.fetch(task.topic)
    new_results = 0
    created_alerts = 0
    skipped_duplicates = 0
    analyzer_names: set[str] = set()

    for article in articles:
        existing = await session.scalar(
            select(Result.id).where(
                Result.task_id == task.id, Result.source_url == article.source_url
            )
        )
        if existing:
            skipped_duplicates += 1
            continue

        analysis = await analyze_with_fallback(article.title, article.content)
        analyzer_names.add(analysis.analyzer)
        result = Result(
            task_id=task.id,
            source_url=article.source_url,
            title=article.title,
            content=article.content,
            analysis={
                "sentiment": analysis.sentiment,
                "risk_level": analysis.risk_level,
                "analyzer": analysis.analyzer,
                "fallback_reason": analysis.fallback_reason,
                "total_tokens": analysis.total_tokens,
            },
        )
        session.add(result)
        await session.flush()
        new_results += 1

        if create_alerts and analysis.should_alert:
            session.add(
                Alert(
                    result_id=result.id,
                    risk_level=analysis.risk_level,
                    summary=analysis.summary,
                    evidence=analysis.evidence,
                )
            )
            created_alerts += 1

    await session.commit()
    return AnalysisRun(
        fetched_articles=len(articles),
        new_results=new_results,
        created_alerts=created_alerts,
        skipped_duplicates=skipped_duplicates,
        analyzer=", ".join(sorted(analyzer_names)) or "not_run",
    )
````


`AnalysisRun` 是路由层需要的批处理摘要，而不是数据库模型。`analyze_task()` 的 `source` 参数只在这里选择抓取器；这样路由无需知道 `FixtureFetcher` 等具体类，Agent 工具也不会意外发起外部抓取。

每篇文章的数据库动作按以下顺序发生：

1. `select(Result.id).where(Result.task_id == task.id, Result.source_url == article.source_url)` 只查 ID，避免为去重加载完整正文。
2. 新文章调用 `analyze_with_fallback()`。
3. 构造 `Result` 时只保存分析的结构化字段，不保存摘要和证据到 JSON；它们只有在创建 Alert 时才是告警内容。
4. `flush()` 生成 `result.id`。
5. 在 `create_alerts` 且 `analysis.should_alert` 时构造 `Alert`。

`analyzer_names` 使用集合，因为同一批次可能一部分文章走 LLM、一部分因单条响应失败走 fallback。返回值以排序后的逗号拼接，避免集合迭代顺序让测试和日志不稳定。

最后统一 `commit()`。如果其中一篇文章的唯一约束在并发下冲突，整个 commit 可能失败；生产实现需要捕获冲突、回滚并决定是否跳过冲突文章。当前 MVP 依赖低并发和清晰的约束测试。

### `app/services/knowledge.py`

#### 完整代码

````python
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KnowledgeSnippet:
    source: str
    excerpt: str
    score: int


class KeywordKnowledgeRetriever:
    """为 Agent 策略上下文提供小而可检查的检索基线。"""

    def __init__(self, knowledge_dir: Path | None = None) -> None:
        backend_dir = Path(__file__).resolve().parents[2]
        self.knowledge_dir = knowledge_dir or backend_dir / "knowledge"

    def search(self, query: str, limit: int) -> list[KnowledgeSnippet]:
        query_terms = set(re.findall(r"[a-z0-9]{3,}", query.lower()))
        snippets: list[KnowledgeSnippet] = []
        for path in self.knowledge_dir.glob("*.md"):
            content = path.read_text(encoding="utf-8")
            score = sum(term in content.lower() for term in query_terms)
            if score:
                snippets.append(
                    KnowledgeSnippet(
                        source=path.name,
                        excerpt=content[:1000],
                        score=score,
                    )
                )
        return sorted(snippets, key=lambda item: item.score, reverse=True)[:limit]
````


`KnowledgeSnippet` 明确一个命中的知识片段由来源文件、正文摘录和命中分数组成。`KeywordKnowledgeRetriever.__init__()` 与 fixture 抓取器一样根据自身文件位置定位 `knowledge` 目录，不依赖启动目录。

`search(query, limit)` 用与抓取器相同的英文 token 正则提取查询词。对每个 `*.md` 文件读取全文，`score = sum(term in content.lower() for term in query_terms)` 计算“不同查询词命中了几个”，不是“总共出现几次”。最后按分数倒序取前 `limit` 个，并返回前 1000 字符作为 context。

这个实现故意没有倒排索引、embedding、切块、重排序和持久化缓存。优点是调用结果可直接用肉眼解释；局限是同义词不召回、长文只返回前部、每次调用都会扫描文件。它是非常适合教学的 RAG 起点，而不是检索系统终点。

### `app/services/__init__.py`

#### 完整代码

````python
"""文章摄入和风险分析业务服务。"""
````


该文件为空，仅建立 package 边界。服务之间通过明确模块路径导入，例如 `from app.services.sentiment import analyze_with_fallback`；不在这里做全量 re-export，可以减少循环引用和 import 时加载无关模块。

## A.6 API 路由：异常、事务和响应逐行看

### `app/routers/tasks.py`

#### 完整代码

````python
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Result, Task
from app.schemas import ResultResponse, RunTaskResponse, TaskCreate, TaskResponse
from app.services.analyzer import analyze_task

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(payload: TaskCreate, db: AsyncSession = Depends(get_db)) -> Task:
    task = Task(topic=payload.topic)
    db.add(task)
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise HTTPException(status_code=409, detail="topic already exists") from error
    await db.refresh(task)
    return task


@router.get("", response_model=list[TaskResponse])
async def list_tasks(db: AsyncSession = Depends(get_db)) -> list[Task]:
    return list((await db.scalars(select(Task).order_by(Task.created_at.desc()))).all())


@router.get("/{task_id}/results", response_model=list[ResultResponse])
async def list_task_results(
    task_id: str,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: AsyncSession = Depends(get_db),
) -> list[Result]:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return list(
        (
            await db.scalars(
                select(Result)
                .where(Result.task_id == task.id)
                .order_by(Result.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


@router.post("/{task_id}/run", response_model=RunTaskResponse)
async def run_task(
    task_id: str,
    source: Literal["fixture", "rss", "gnews"] = "fixture",
    create_alerts: bool = True,
    db: AsyncSession = Depends(get_db),
) -> RunTaskResponse:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    if not task.is_active:
        raise HTTPException(status_code=409, detail="task is inactive")

    run = await analyze_task(db, task, source, create_alerts=create_alerts)
    return RunTaskResponse(**run.__dict__)
````


`APIRouter(prefix="/tasks", tags=["tasks"])` 让三个端点共享前缀，并让 OpenAPI 按 tasks 分组。

`create_task()` 的 `Task(topic=payload.topic)` 使用已经清洗过的 schema 值，而不是重新从 request body 取原始字符串。`db.add()` 只是把对象放进 session，`await db.commit()` 才真正写入数据库。重复主题触发 `IntegrityError`，代码先 `rollback()` 再抛 409；`from error` 保留调试链但不把数据库内部细节暴露给用户。提交成功后 `refresh(task)` 重新读取数据库生成的主键和时间。

`list_tasks()` 使用 `scalars(select(Task)...).all()` 将 ORM 行转换为 Task 对象，再 `list()` 明确返回 Pydantic 能消费的列表。`created_at.desc()` 保证最新任务出现在前面，但没有分页；数据量增长时这会成为响应和内存问题。

`run_task()` 用 `Literal` 限制 `source`，先查 Task 再检查 `is_active`，最后将 dataclass 的 `__dict__` 展开到响应模型。它没有捕获抓取器的所有网络异常，因此网络错误可能变成 500；这是后续需要统一错误映射和重试策略的地方。

### `app/routers/alerts.py`

#### 完整代码

````python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Alert
from app.schemas import AlertResponse

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertResponse])
async def list_alerts(db: AsyncSession = Depends(get_db)) -> list[Alert]:
    return list((await db.scalars(select(Alert).order_by(Alert.created_at.desc()))).all())


@router.post("/{alert_id}/read", response_model=AlertResponse)
async def mark_alert_read(alert_id: str, db: AsyncSession = Depends(get_db)) -> Alert:
    alert = await db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    alert.is_read = True
    await db.commit()
    await db.refresh(alert)
    return alert
````


`list_alerts()` 不 join Result，而是直接按 Alert 表读取。当前 AlertResponse 只需要告警字段，因此避免无意义的正文加载。`mark_alert_read()` 读取单条 Alert；找不到返回 404，找到后就地修改布尔值、提交、刷新，再返回持久化对象。

此端点没有“取消已读”或按 Task 过滤。不要把 `is_read` 误解成安全处置状态；它只是 UI/运营层的阅读标记。

### `app/routers/agents.py`

#### 完整代码

````python
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import AgentModelUnavailable, ControlledReActEngine
from app.agent.langgraph_engine import LangGraphAgentEngine
from app.database import get_db
from app.models import AgentStep, AgentTrace, Result, Task
from app.schemas import (
    AgentRunResponse,
    AgentStepResponse,
    AgentTraceResponse,
    AgentTraceSummaryResponse,
)

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/tasks/{task_id}/runs", response_model=AgentRunResponse)
async def run_agent(
    task_id: str,
    engine: Literal["manual", "langgraph"] = "manual",
    db: AsyncSession = Depends(get_db),
) -> AgentRunResponse:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    has_results = await db.scalar(select(Result.id).where(Result.task_id == task.id).limit(1))
    if has_results is None:
        raise HTTPException(
            status_code=409, detail="run task analysis before starting the agent"
        )
    try:
        agent_engine = (
            ControlledReActEngine.from_settings()
            if engine == "manual"
            else LangGraphAgentEngine.from_settings()
        )
    except AgentModelUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return AgentRunResponse(**(await agent_engine.run(db, task)).__dict__)


@router.get("/tasks/{task_id}/traces", response_model=list[AgentTraceSummaryResponse])
async def list_traces(
    task_id: str, db: AsyncSession = Depends(get_db)
) -> list[AgentTrace]:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return list(
        (
            await db.scalars(
                select(AgentTrace)
                .where(AgentTrace.task_id == task_id)
                .order_by(AgentTrace.created_at.desc())
            )
        ).all()
    )


@router.get("/traces/{trace_id}", response_model=AgentTraceResponse)
async def get_trace(trace_id: str, db: AsyncSession = Depends(get_db)) -> AgentTraceResponse:
    trace = await db.get(AgentTrace, trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="trace not found")
    steps = list(
        (
            await db.scalars(
                select(AgentStep)
                .where(AgentStep.trace_id == trace.id)
                .order_by(AgentStep.step_number)
            )
        ).all()
    )
    return AgentTraceResponse(
        **AgentTraceSummaryResponse.model_validate(trace).model_dump(),
        input_data=trace.input_data,
        steps=[AgentStepResponse.model_validate(step) for step in steps],
    )
````


路由显式导入两个 engine 和 `AgentModelUnavailable`，但不把选择逻辑散落在 if/else 的业务代码中：

    agent_engine = (
        ControlledReActEngine.from_settings()
        if engine == "manual"
        else LangGraphAgentEngine.from_settings()
    )

启动 Agent 前的 `select(Result.id).where(...).limit(1)` 是前置条件检查，防止 Agent 面对空任务做无意义模型调用。它只检查存在一条结果，不检查结果是否已经分析；当前数据模型把写入 Result 与分析放在同一编排中。

`get_trace()` 先取 Trace，再单独按 step number 查 AgentStep，最后手动组装 `AgentTraceResponse`。这是一种清楚但非最少查询的实现；若未来 trace 详情访问频繁，可研究预加载或专门的查询对象，但要留意异步 ORM 的 lazy loading 陷阱。

### `app/routers/__init__.py`

#### 完整代码

````python
"""HTTP 路由模块。"""
````


文件为空。路由模块通过 `from app.routers import agents, alerts, tasks` 导入，Python 会按包内模块名加载；不需要在 `__init__` 里重新导出 router。

## A.7 Agent 的契约、工具与循环

### `app/agent/schemas.py`：让模型输出先变成受限数据

#### 完整代码

````python
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class ToolDecision(BaseModel):
    kind: Literal["tool"]
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any]


class FinalDecision(BaseModel):
    kind: Literal["final"]
    summary: str = Field(min_length=1, max_length=1000)


AgentDecision = Annotated[ToolDecision | FinalDecision, Field(discriminator="kind")]
agent_decision_adapter = TypeAdapter(AgentDecision)


class ModelDecisionResponse(BaseModel):
    decision: AgentDecision
    total_tokens: int = Field(ge=0)
    raw_content: str


class SearchNewsInput(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class RetrieveContextInput(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=3, ge=1, le=5)


class VerifyEventInput(BaseModel):
    result_id: str = Field(min_length=1)


class CreateAlertInput(BaseModel):
    result_id: str = Field(min_length=1)
    summary: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)
````


`ToolDecision` 与 `FinalDecision` 是两个互斥的 Pydantic 模型。前者要求非空工具名和一个 arguments 字典，后者要求 1 到 1000 字符的摘要。它们共享 `kind`，但取值分别固定为 `"tool"` 和 `"final"`。

    AgentDecision = Annotated[
        ToolDecision | FinalDecision,
        Field(discriminator="kind"),
    ]

这里的 discriminator 很重要。没有它，Pydantic 需要猜模型到底属于哪个分支；有了它，`kind` 为未知值、字段组合错误或缺字段都会在解析时失败。`TypeAdapter(AgentDecision)` 让不包在外层模型中的联合类型也可调用 `validate_python()`。

`ModelDecisionResponse` 不是模型 API 的原始响应，而是 Engine 需要的标准化结果：已验证的 decision、计费/预算所用 token 数、原始 JSON 文本。后者会被追加到消息历史，而不是重新序列化 decision，以便保留真实模型给出的表达。

四个 `*Input` 类是工具参数白名单。例如 `SearchNewsInput.limit` 最小 1、最大 10，`RetrieveContextInput.limit` 最大 5；模型即使尝试调用 `limit=100000`，也会在工具执行前被拒绝。

### `app/agent/tools.py`：模型只能提出请求，工具才拥有行动权

#### 完整代码

````python
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.schemas import (
    CreateAlertInput,
    RetrieveContextInput,
    SearchNewsInput,
    VerifyEventInput,
)
from app.models import Alert, Result, Task
from app.services.knowledge import KeywordKnowledgeRetriever


@dataclass(frozen=True)
class ToolContext:
    session: AsyncSession
    task: Task


ToolHandler = Callable[[ToolContext, BaseModel], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler

    @property
    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_model.model_json_schema(),
        }

    async def execute(self, context: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
        payload = self.input_model.model_validate(arguments)
        return await self.handler(context, payload)


async def _search_news(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = SearchNewsInput.model_validate(payload)
    pattern = f"%{request.query}%"
    statement = (
        select(Result)
        .where(
            Result.task_id == context.task.id,
            or_(Result.title.ilike(pattern), Result.content.ilike(pattern)),
        )
        .limit(request.limit)
    )
    results = (await context.session.scalars(statement)).all()
    return {
        "results": [
            {
                "result_id": result.id,
                "title": result.title,
                "source_url": result.source_url,
                "risk_level": (result.analysis or {}).get("risk_level"),
                "content_excerpt": result.content[:300],
            }
            for result in results
        ]
    }


async def _retrieve_context(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = RetrieveContextInput.model_validate(payload)
    snippets = KeywordKnowledgeRetriever().search(request.query, request.limit)
    return {
        "snippets": [
            {"source": item.source, "excerpt": item.excerpt, "score": item.score}
            for item in snippets
        ]
    }


async def _verify_event(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = VerifyEventInput.model_validate(payload)
    result = await context.session.get(Result, request.result_id)
    if result is None or result.task_id != context.task.id:
        raise ValueError("result does not belong to this task")
    return {
        "result_id": result.id,
        "title": result.title,
        "source_url": result.source_url,
        "content": result.content[:6000],
        "analysis": result.analysis,
    }


async def _create_alert(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = CreateAlertInput.model_validate(payload)
    result = await context.session.get(Result, request.result_id)
    if result is None or result.task_id != context.task.id:
        raise ValueError("result does not belong to this task")

    existing = await context.session.scalar(
        select(Alert).where(Alert.result_id == result.id)
    )
    if existing is not None:
        return {"status": "already_exists", "alert_id": existing.id}

    analysis = result.analysis or {}
    if analysis.get("risk_level") not in {"medium", "high"}:
        return {"status": "rejected", "reason": "result is not medium or high risk"}

    source = f"{result.title}\n{result.content}"
    if request.evidence not in source:
        raise ValueError("alert evidence is not an exact source fragment")

    alert = Alert(
        result_id=result.id,
        risk_level=analysis["risk_level"],
        summary=request.summary,
        evidence=request.evidence,
        extra_info={"created_by": "agent"},
    )
    context.session.add(alert)
    await context.session.flush()
    return {"status": "created", "alert_id": alert.id}


def default_tools() -> tuple[AgentTool, ...]:
    return (
        AgentTool(
            name="search_news",
            description="Search analyzed news for the current monitoring task.",
            input_model=SearchNewsInput,
            handler=_search_news,
        ),
        AgentTool(
            name="retrieve_context",
            description="Retrieve internal alert and verification policy context.",
            input_model=RetrieveContextInput,
            handler=_retrieve_context,
        ),
        AgentTool(
            name="verify_event",
            description="Retrieve the full source and prior analysis for one search result.",
            input_model=VerifyEventInput,
            handler=_verify_event,
        ),
        AgentTool(
            name="create_alert",
            description="Create one evidence-backed alert for a verified result.",
            input_model=CreateAlertInput,
            handler=_create_alert,
        ),
    )
````


#### 元数据层

`ToolContext` 只传入两个能力：本次请求的数据库 session 和当前 Task。工具没有全局数据库、任意文件系统、任意 HTTP 客户端，也没有其他任务的身份；这就是最小权限的代码表达。

`ToolHandler` 是一个 callable 类型约束，要求 handler 接受 `ToolContext` 和 Pydantic payload，并异步返回可 JSON 化的字典。`AgentTool` 再把名称、给模型看的描述、输入模型和实际 handler 放在同一个对象中。

`schema` 属性调用 `self.input_model.model_json_schema()`。这是一个很关键的连接点：同一份 Pydantic 输入定义，一方面验证真正执行的参数，另一方面生成给模型的说明，避免手写 prompt 中参数名与运行时代码逐渐漂移。

`execute()` 仍会执行 `model_validate(arguments)`。不要因为 Engine 已经解析过 ToolDecision 就跳过这里：ToolDecision 的 `arguments` 只是任意字典，具体字段规则属于每个工具。

#### `_search_news()`

它构造 SQL LIKE pattern：`f"%{request.query}%"`，并通过 `or_(Result.title.ilike(pattern), Result.content.ilike(pattern))` 只搜索当前 `task.id` 的结果。返回值不含完整正文，只提供 300 字符摘要、URL、风险等级和 `result_id`，引导模型下一步用 `verify_event` 取完整证据。

当前 LIKE 查询没有转义 `%` 与 `_`，所以它们会被当作通配符。由于调用者是模型而不是公开搜索框，这个风险较低，但若工具未来暴露给用户，应使用显式 escape 或全文搜索。

#### `_retrieve_context()`

该工具把 Pydantic 输入再显式转成 `RetrieveContextInput`，调用关键词检索器，并将 dataclass 变成纯字典。它只能读 `knowledge` 目录中的 Markdown，不能让模型任意提供磁盘路径；这是防 prompt injection 变成文件泄露的必要边界。

#### `_verify_event()`

它用 `session.get(Result, request.result_id)` 按主键读取，再检查 `result.task_id != context.task.id`。这一步防止模型拿一个别的任务的 ID 来读取无关数据。成功时返回原始 title、URL、截断到 6000 字符的正文和既有 analysis；模型拿到的不是“相信初筛”，而是可引用原文。

#### `_create_alert()`

这是最需要逐句理解的 handler：

1. 用 `result_id` 查文章，并验证任务归属。
2. 查询是否已有 Alert；已有则返回 `already_exists`，使调用天然幂等。
3. 读取 Result 的 analysis；风险不是 medium/high 时返回 `rejected`，不产生副作用。
4. 拼接 `title + "\\n" + content`，检查 evidence 是精确子串；失败抛出 `ValueError`。
5. 以 analysis 中的风险等级创建 Alert，并在 `extra_info` 标记 `created_by: agent`。
6. `flush()` 让新 Alert 取得 ID，返回 `created` 和 alert ID。

这里的验证顺序有意义：先拒绝越权 ID，再检查重复，最后验证风险和证据。模型提供的 `summary` 可以是抽象结论，但 `risk_level` 不由模型传入，而从已分析的 Result 取，减少模型篡改等级的机会。

#### `default_tools()`

返回 tuple 而非 list，表示默认工具集合本身不应被调用方随意 append。Engine 内部再转换为以名字为键的字典，使按 `tool_name` 查找为常数时间，并使同名工具在构造时会被后者覆盖。当前默认集合名称唯一，若未来可插拔工具增多，应主动检测重复名称。

### `app/agent/engine.py`：手写 ReAct 的完整控制器

#### 完整代码

````python
import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.schemas import (
    FinalDecision,
    ModelDecisionResponse,
    ToolDecision,
    agent_decision_adapter,
)
from app.agent.tools import AgentTool, ToolContext, default_tools
from app.config import Settings, get_settings
from app.models import AgentStep, AgentTrace, Task


class AgentModelUnavailable(RuntimeError):
    pass


class AgentModel(Protocol):
    async def decide(
        self,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        max_output_tokens: int,
    ) -> ModelDecisionResponse: ...


class OpenAICompatibleAgentModel:
    def __init__(self, settings: Settings) -> None:
        if not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
            raise AgentModelUnavailable("LLM configuration is incomplete")
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model

    async def decide(
        self,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        max_output_tokens: int,
    ) -> ModelDecisionResponse:
        system_message = {
            "role": "system",
            "content": (
                "You are a controlled reputation-risk investigation agent. Choose only "
                "from the supplied tools. Return JSON only. A tool decision is "
                '{"kind":"tool","tool_name":"...","arguments":{...}}. '
                "A final decision is {\"kind\":\"final\",\"summary\":\"...\"}. "
                "Never create an alert without first verifying the source. Available tools: "
                f"{json.dumps(list(tools))}"
            ),
        }
        payload = {
            "model": self.model,
            "messages": [system_message, *messages],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_tokens": max_output_tokens,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
            response.raise_for_status()

        response_json = response.json()
        raw_content = response_json["choices"][0]["message"]["content"]
        decision = agent_decision_adapter.validate_python(json.loads(raw_content))
        usage = response_json.get("usage", {})
        total_tokens = usage.get("total_tokens", max_output_tokens)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=total_tokens,
            raw_content=raw_content,
        )


@dataclass(frozen=True)
class AgentRun:
    trace_id: str
    status: str
    termination_reason: str
    total_tokens: int
    summary: str | None


class ControlledReActEngine:
    def __init__(
        self,
        model: AgentModel,
        tools: Sequence[AgentTool] | None = None,
        *,
        max_steps: int = 5,
        max_total_tokens: int = 4000,
        llm_timeout_seconds: float = 20.0,
        tool_timeout_seconds: float = 10.0,
    ) -> None:
        self.model = model
        self.tools = {tool.name: tool for tool in tools or default_tools()}
        self.max_steps = max_steps
        self.max_total_tokens = max_total_tokens
        self.llm_timeout_seconds = llm_timeout_seconds
        self.tool_timeout_seconds = tool_timeout_seconds

    @classmethod
    def from_settings(cls) -> "ControlledReActEngine":
        settings = get_settings()
        return cls(
            OpenAICompatibleAgentModel(settings),
            max_steps=settings.agent_max_steps,
            max_total_tokens=settings.agent_max_total_tokens,
            llm_timeout_seconds=settings.agent_llm_timeout_seconds,
            tool_timeout_seconds=settings.agent_tool_timeout_seconds,
        )

    async def run(self, session: AsyncSession, task: Task) -> AgentRun:
        trace = AgentTrace(
            task_id=task.id,
            status="running",
            input_data={"topic": task.topic, "max_steps": self.max_steps},
        )
        session.add(trace)
        await session.flush()

        messages: list[dict[str, str]] = [
            {
                "role": "user",
                "content": (
                    f"Investigate the current analyzed news for topic: {task.topic}. "
                    "Use evidence-backed tools and finish with a concise outcome."
                ),
            }
        ]
        tool_schemas = [tool.schema for tool in self.tools.values()]
        seen_calls: set[str] = set()
        total_tokens = 0

        for step_number in range(1, self.max_steps + 1):
            try:
                started_at = perf_counter()
                response = await asyncio.wait_for(
                    self.model.decide(messages, tool_schemas, max_output_tokens=600),
                    timeout=self.llm_timeout_seconds,
                )
                duration_ms = int((perf_counter() - started_at) * 1000)
            except TimeoutError:
                return await self._finish(
                    session, trace, "failed", "model_timeout", total_tokens
                )
            except (AgentModelUnavailable, httpx.HTTPError, KeyError, TypeError, ValueError) as error:
                return await self._finish(
                    session, trace, "failed", f"model_error: {error}", total_tokens
                )

            total_tokens += response.total_tokens
            decision = response.decision
            if total_tokens > self.max_total_tokens:
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    output_data={"decision": decision.model_dump()},
                    duration_ms=duration_ms,
                    error_message="token budget exhausted",
                )
                return await self._finish(
                    session, trace, "stopped", "token_budget_exhausted", total_tokens
                )

            if isinstance(decision, FinalDecision):
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    output_data={"decision": "final", "summary": decision.summary},
                    duration_ms=duration_ms,
                )
                return await self._finish(
                    session,
                    trace,
                    "completed",
                    "final_answer",
                    total_tokens,
                    decision.summary,
                )

            assert isinstance(decision, ToolDecision)
            call_key = f"{decision.tool_name}:{json.dumps(decision.arguments, sort_keys=True)}"
            if call_key in seen_calls:
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    tool_name=decision.tool_name,
                    input_data=decision.arguments,
                    duration_ms=duration_ms,
                    error_message="repeated tool call",
                )
                return await self._finish(
                    session, trace, "stopped", "repeated_tool_call", total_tokens
                )
            seen_calls.add(call_key)

            tool = self.tools.get(decision.tool_name)
            if tool is None:
                result = {"error": f"unknown tool: {decision.tool_name}"}
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    tool_name=decision.tool_name,
                    input_data=decision.arguments,
                    output_data=result,
                    duration_ms=duration_ms,
                    error_message=result["error"],
                )
            else:
                result = await self._execute_tool(
                    session,
                    trace.id,
                    step_number,
                    tool,
                    ToolContext(session=session, task=task),
                    decision,
                    duration_ms,
                )

            messages.extend(
                [
                    {"role": "assistant", "content": response.raw_content},
                    {"role": "user", "content": f"Tool result: {json.dumps(result)}"},
                ]
            )

        return await self._finish(
            session, trace, "stopped", "max_steps_reached", total_tokens
        )

    async def _execute_tool(
        self,
        session: AsyncSession,
        trace_id: str,
        step_number: int,
        tool: AgentTool,
        context: ToolContext,
        decision: ToolDecision,
        model_duration_ms: int,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        try:
            result = await asyncio.wait_for(
                tool.execute(context, decision.arguments), timeout=self.tool_timeout_seconds
            )
            error_message = None
        except TimeoutError:
            result = {"error": "tool timeout"}
            error_message = "tool timeout"
        except (TypeError, ValueError) as error:
            result = {"error": str(error)}
            error_message = str(error)
        duration_ms = model_duration_ms + int((perf_counter() - started_at) * 1000)
        await self._record_step(
            session,
            trace_id,
            step_number,
            tool_name=tool.name,
            input_data=decision.arguments,
            output_data=result,
            duration_ms=duration_ms,
            error_message=error_message,
        )
        return result

    async def _record_step(
        self,
        session: AsyncSession,
        trace_id: str,
        step_number: int,
        *,
        tool_name: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        error_message: str | None = None,
    ) -> None:
        session.add(
            AgentStep(
                trace_id=trace_id,
                step_number=step_number,
                tool_name=tool_name,
                input_data=input_data,
                output_data=output_data,
                duration_ms=duration_ms,
                error_message=error_message,
            )
        )
        await session.flush()
        await session.commit()

    async def _finish(
        self,
        session: AsyncSession,
        trace: AgentTrace,
        status: str,
        termination_reason: str,
        total_tokens: int,
        summary: str | None = None,
    ) -> AgentRun:
        trace.status = status
        trace.termination_reason = termination_reason[:128]
        await session.commit()
        return AgentRun(
            trace_id=trace.id,
            status=status,
            termination_reason=termination_reason,
            total_tokens=total_tokens,
            summary=summary,
        )
````


#### 模型接口

`AgentModelUnavailable` 是配置层错误的专用异常，路由将其映射为 503。`AgentModel(Protocol)` 没有继承具体模型基类，它只要求一个 async `decide()` 签名。这是 Python 结构化子类型：测试里的 ScriptedModel 不需要继承任何类，只要方法形状一致即可。

`OpenAICompatibleAgentModel.__init__()` 检查三项 LLM 配置完整。不要让缺 key 的请求真的发出去再等供应商返回 401，提前失败更快也不会泄露无意义日志。

`decide()` 的系统消息描述 JSON 协议，并把工具 schema 用 `json.dumps(list(tools))` 嵌入给模型。将工具 schema 放到系统信息中是为了告诉模型“能做什么”；真正的权限仍只存在于 `self.tools` 和 handler 里。

请求 payload 设置：

- `response_format={"type": "json_object"}`：要求供应商返回 JSON 对象；
- `temperature=0`：降低随机性；
- `max_tokens=max_output_tokens`：限制单回合输出；
- Bearer header：只在请求内使用密钥，不记录它。

返回后，`agent_decision_adapter.validate_python(json.loads(raw_content))` 是第二道解析门。格式不对不会变成工具调用。token 使用优先采用供应商返回值，缺失时以 `max_output_tokens` 保守估计，以免预算系统把未知成本当零。

#### `AgentRun`

这是 Engine 对路由返回的完成摘要：trace ID、状态、终止原因、累计 token 和最终 summary。它不包含所有步骤，因为步骤应通过独立 trace 查询读取，避免启动接口返回过大响应。

#### `ControlledReActEngine.__init__()` 与 `from_settings()`

构造函数可注入测试模型和工具，也可指定所有限制，生产调用则使用 `from_settings()` 从单一配置源组装。`self.tools = {tool.name: tool ...}` 是运行期可查找的工具注册表；`max_steps`、`max_total_tokens`、两个超时分别控制步数、总成本、模型等待、工具等待，彼此不能混为一个“timeout”。

#### `run()` 的启动状态

先创建：

    trace = AgentTrace(
        task_id=task.id,
        status="running",
        input_data={"topic": task.topic, "max_steps": self.max_steps},
    )

`flush()` 后可以立刻拿到 `trace.id` 给步骤引用。初始化 messages 只有一个 user 消息，说明当前主题和“用证据工具调查”的目标；每轮模型都同时看到这条初始任务和之后积累的工具结果。

`tool_schemas` 在循环外生成，因为一次运行中工具定义不变；`seen_calls` 用来检测机械重复；`total_tokens` 从零累计，而不是只看最后一轮。

#### 每一轮“决定”阶段

`for step_number in range(1, self.max_steps + 1)` 是硬停止边界。模型调用被 `asyncio.wait_for` 包裹，若超时，立即 `_finish(..., "failed", "model_timeout")`。网络、JSON、类型等已预期异常被转换为 `model_error: ...`；这个原因会在数据库列中截到 128 字符，但 `AgentRun` 返回完整值。

每轮先加 token，再判超预算。因此导致超预算的那次 decision 会被记录，方便知道是哪个决策消耗过多；但其工具不会执行。最终回答也会作为一个没有 tool_name 的 AgentStep 写入，这保证 trace 具有闭合的终点。

#### 工具分支和消息更新

重复检测 key 是：

    f"{decision.tool_name}:{json.dumps(decision.arguments, sort_keys=True)}"

`sort_keys=True` 确保相同参数仅仅字典键顺序不同也被识别为重复。未知工具不会直接失败，而是写一个 `{"error": "unknown tool: ..."}` 给模型，允许它下一轮改正；已知工具进入 `_execute_tool()`。

随后将两条消息追加到 history：assistant 的原始 JSON，以及 user 形式的 `Tool result: ...`。这相当于一次 ReAct 的 Action/Observation 循环。注意工具结果是 JSON 序列化文本而非特殊 role，因为当前 OpenAI 兼容调用没有使用原生 tool_calls 协议；这是一种刻意简单、但 token 更高的实现。

#### `_execute_tool()`、`_record_step()`、`_finish()`

工具调用也由 `asyncio.wait_for` 限时。timeout 和 `TypeError/ValueError` 会转成可观察结果，而不是让整个 Agent 无记录中断。记录的 `duration_ms` 是模型决定耗时加工具耗时；因此“这一轮花了多久”有意义，但不能用它单独比较纯工具性能。

`_record_step()` 每步 `flush()` 后立即 `commit()`，保证机器崩溃后已完成步骤仍可查。`_finish()` 只更新 Trace 最终状态并提交；它不自动回滚已创建的 Alert，这符合审计型工作流的含义：已经成功执行的外部行动应可追溯，而不是因为之后模型出错被无声撤销。

### `app/agent/langgraph_engine.py`：相同规则的图表达

#### 完整代码

````python
import asyncio
import json
from collections.abc import Sequence
from time import perf_counter
from typing import Any, TypedDict

from langchain_core.runnables.config import RunnableConfig
from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import AgentModel, AgentRun, OpenAICompatibleAgentModel
from app.agent.schemas import FinalDecision, ToolDecision
from app.agent.tools import AgentTool, ToolContext, default_tools
from app.config import get_settings
from app.models import AgentStep, AgentTrace, Task


class AgentGraphState(TypedDict, total=False):
    messages: list[dict[str, str]]
    decision: dict[str, Any]
    next_tool: str | None
    tool_arguments: dict[str, Any]
    tool_result: dict[str, Any]
    step_number: int
    total_tokens: int
    seen_calls: list[str]
    records: list[dict[str, Any]]
    status: str
    termination_reason: str
    summary: str | None


class LangGraphAgentEngine:
    """LangGraph orchestration using the same model/tool contracts as ReAct."""

    def __init__(
        self,
        model: AgentModel,
        tools: Sequence[AgentTool] | None = None,
        *,
        max_steps: int = 5,
        max_total_tokens: int = 4000,
        llm_timeout_seconds: float = 20.0,
        tool_timeout_seconds: float = 10.0,
    ) -> None:
        self.model = model
        self.tools = {tool.name: tool for tool in tools or default_tools()}
        self.max_steps = max_steps
        self.max_total_tokens = max_total_tokens
        self.llm_timeout_seconds = llm_timeout_seconds
        self.tool_timeout_seconds = tool_timeout_seconds

    @classmethod
    def from_settings(cls) -> "LangGraphAgentEngine":
        settings = get_settings()
        return cls(
            OpenAICompatibleAgentModel(settings),
            max_steps=settings.agent_max_steps,
            max_total_tokens=settings.agent_max_total_tokens,
            llm_timeout_seconds=settings.agent_llm_timeout_seconds,
            tool_timeout_seconds=settings.agent_tool_timeout_seconds,
        )

    def _build_graph(self):
        builder = StateGraph(AgentGraphState)
        builder.add_node("decide", self._decide)
        builder.add_node("execute", self._execute)
        builder.add_node("finish", self._finish)
        builder.add_edge(START, "decide")
        builder.add_conditional_edges(
            "decide", self._after_decide, {"execute": "execute", "finish": "finish"}
        )
        builder.add_edge("execute", "decide")
        builder.add_edge("finish", END)
        return builder.compile()

    async def run(self, session: AsyncSession, task: Task) -> AgentRun:
        trace = AgentTrace(
            task_id=task.id,
            status="running",
            input_data={"topic": task.topic, "max_steps": self.max_steps, "engine": "langgraph"},
        )
        session.add(trace)
        await session.flush()
        await session.commit()
        initial: AgentGraphState = {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Investigate the current analyzed news for topic: {task.topic}. "
                        "Use evidence-backed tools and finish with a concise outcome."
                    ),
                }
            ],
            "step_number": 0,
            "total_tokens": 0,
            "seen_calls": [],
            "records": [],
            "status": "running",
            "termination_reason": "",
            "summary": None,
        }
        state = await self._build_graph().ainvoke(
            initial,
            config={
                "configurable": {
                    "task": task,
                    "session": session,
                    "trace_id": trace.id,
                }
            },
        )

        trace.status = state["status"]
        trace.termination_reason = state["termination_reason"][:128]
        await session.commit()
        return AgentRun(
            trace_id=trace.id,
            status=state["status"],
            termination_reason=state["termination_reason"],
            total_tokens=state["total_tokens"],
            summary=state.get("summary"),
        )

    async def _decide(self, state: AgentGraphState, config: RunnableConfig) -> AgentGraphState:
        if state["step_number"] >= self.max_steps:
            return {"status": "stopped", "termination_reason": "max_steps_reached"}
        task = config["configurable"]["task"]
        started_at = perf_counter()
        try:
            response = await asyncio.wait_for(
                self.model.decide(
                    state["messages"],
                    [tool.schema for tool in self.tools.values()],
                    max_output_tokens=600,
                ),
                timeout=self.llm_timeout_seconds,
            )
            duration_ms = int((perf_counter() - started_at) * 1000)
        except TimeoutError:
            return {"status": "failed", "termination_reason": "model_timeout"}
        except (KeyError, TypeError, ValueError) as error:
            return {"status": "failed", "termination_reason": f"model_error: {error}"}

        decision = response.decision
        total_tokens = state["total_tokens"] + response.total_tokens
        step_number = state["step_number"] + 1
        records = list(state.get("records", []))
        if total_tokens > self.max_total_tokens:
            records.append(
                {
                    "step_number": step_number,
                    "output_data": {"decision": decision.model_dump()},
                    "duration_ms": duration_ms,
                    "error_message": "token budget exhausted",
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "stopped",
                "termination_reason": "token_budget_exhausted",
            }

        if isinstance(decision, FinalDecision):
            records.append(
                {
                    "step_number": step_number,
                    "output_data": {"decision": "final", "summary": decision.summary},
                    "duration_ms": duration_ms,
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "completed",
                "termination_reason": "final_answer",
                "summary": decision.summary,
            }

        assert isinstance(decision, ToolDecision)
        call_key = f"{decision.tool_name}:{json.dumps(decision.arguments, sort_keys=True)}"
        if call_key in state["seen_calls"]:
            records.append(
                {
                    "step_number": step_number,
                    "tool_name": decision.tool_name,
                    "input_data": decision.arguments,
                    "duration_ms": duration_ms,
                    "error_message": "repeated tool call",
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "stopped",
                "termination_reason": "repeated_tool_call",
            }
        return {
            "decision": decision.model_dump(),
            "next_tool": decision.tool_name,
            "tool_arguments": decision.arguments,
            "step_number": step_number,
            "total_tokens": total_tokens,
            "seen_calls": [*state["seen_calls"], call_key],
            "records": records,
            "messages": [
                *state["messages"],
                {"role": "assistant", "content": response.raw_content},
            ],
        }

    @staticmethod
    def _after_decide(state: AgentGraphState) -> str:
        return "execute" if state.get("next_tool") and state.get("status") == "running" else "finish"

    async def _execute(self, state: AgentGraphState, config: RunnableConfig) -> AgentGraphState:
        task = config["configurable"]["task"]
        session = config["configurable"]["session"]
        tool_name = state["next_tool"]
        tool = self.tools.get(tool_name)
        result: dict[str, Any]
        error_message: str | None = None
        started_at = perf_counter()
        if tool is None:
            result = {"error": f"unknown tool: {tool_name}"}
            error_message = result["error"]
        else:
            try:
                result = await asyncio.wait_for(
                    tool.execute(
                        ToolContext(session=session, task=task), state["tool_arguments"]
                    ),
                    timeout=self.tool_timeout_seconds,
                )
            except TimeoutError:
                result = {"error": "tool timeout"}
                error_message = "tool timeout"
            except (TypeError, ValueError) as error:
                result = {"error": str(error)}
                error_message = str(error)
        record = {
            "step_number": state["step_number"],
            "tool_name": tool_name,
            "input_data": state["tool_arguments"],
            "output_data": result,
            "duration_ms": int((perf_counter() - started_at) * 1000),
            "error_message": error_message,
        }
        await self._persist_record(config, trace_record=record)
        return {
            "records": [*state.get("records", []), record],
            "messages": [
                *state["messages"],
                {"role": "user", "content": f"Tool result: {json.dumps(result)}"},
            ],
            "next_tool": None,
            "tool_result": result,
        }

    @staticmethod
    def _finish(state: AgentGraphState) -> AgentGraphState:
        return state

    @staticmethod
    async def _persist_record(config: RunnableConfig, trace_record: dict[str, Any]) -> None:
        session = config["configurable"]["session"]
        trace_id = config["configurable"]["trace_id"]
        session.add(AgentStep(trace_id=trace_id, **trace_record))
        await session.commit()
````


`AgentGraphState(TypedDict, total=False)` 定义所有节点可读取或更新的键。`total=False` 表示一个节点不必一次返回所有字段；LangGraph 将每个节点返回的部分 state 合并。理解这一点可以避免误以为 `_decide()` 必须重写整个消息历史。

`_build_graph()` 注册 `decide`、`execute`、`finish` 节点，添加 START/END 边，并由 `_after_decide` 决定下一跳。这里没有把持久化放成单独图节点，因为每个节点在产生可审计事件时立即调用 `_persist_record()`。

`run()` 相比手写版在创建 Trace 后立即 commit。这是图节点跨 await 执行时的保守选择，保证 trace 行已经落库。`configurable` 中携带的 session/task/trace ID 不放进 state，因为它们不是要被序列化、合并和可能 checkpoint 的业务状态。

`_decide()` 的结束条件、模型超时、token 预算、最终回答、重复调用与手写版等价。一个细节是：它把 `records` 也保存在内存 state，即使已经持久化；当前用于让图的 state 自描述，但不存在恢复逻辑时不是数据库的替代品。

`_after_decide()` 只有在存在 `next_tool` 且状态仍为 `running` 时选择 execute。最终回答和所有停止/失败分支没有 next tool，于是进入 finish/END。

`_execute()` 处理未知工具、超时、参数/业务验证错误后，写入步骤记录，再把 Tool result 追加进消息。注意它记录的是工具自身耗时，而手写版记录模型加工具耗时；这正是两引擎目前计时口径不完全一致的来源。

`_finish()` 只是原样返回 state，真正写 Trace 最终状态发生在 `run()` 的 `ainvoke()` 结束后。若未来图允许中断恢复，应该明确哪些状态是已提交、哪些仍只在内存中，并设计 checkpointer。

### `app/agent/__init__.py`

#### 完整代码

````python
"""受控 Agent 运行时及其工具契约。"""
````


当前为空，只定义 agent 子包。它不 import Engine，是为了避免在导入 schema 或 tools 时被动构造模型客户端或读取未准备好的配置。

## A.8 评估与人工标注文件

### `app/evaluation.py`：从单条预测到可比较指标

#### 完整代码

````python
import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class EvaluationExample:
    id: str
    title: str
    content: str
    should_alert: bool
    risk_level: str
    evidence: str


@dataclass(frozen=True)
class Prediction:
    id: str
    should_alert: bool
    risk_level: str
    evidence: str
    latency_ms: int
    total_tokens: int = 0


def load_examples(path: Path) -> list[EvaluationExample]:
    examples: list[EvaluationExample] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            examples.append(EvaluationExample(**json.loads(line)))
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid evaluation row at line {line_number}") from error
    if not examples:
        raise ValueError("evaluation dataset is empty")
    if len({example.id for example in examples}) != len(examples):
        raise ValueError("evaluation example IDs must be unique")
    return examples


def summarize_predictions(
    examples: list[EvaluationExample], predictions: list[Prediction]
) -> dict[str, object]:
    labels = {example.id: example for example in examples}
    if set(labels) != {prediction.id for prediction in predictions}:
        raise ValueError("predictions must contain exactly one result per evaluation example")

    true_positive = false_positive = false_negative = 0
    correct_risk_levels = valid_evidence = predicted_alerts = 0
    total_latency = total_tokens = 0
    for prediction in predictions:
        example = labels[prediction.id]
        total_latency += prediction.latency_ms
        total_tokens += prediction.total_tokens
        if prediction.should_alert:
            predicted_alerts += 1
            source = f"{example.title}\n{example.content}"
            valid_evidence += prediction.evidence in source
        if prediction.should_alert and example.should_alert:
            true_positive += 1
        elif prediction.should_alert and not example.should_alert:
            false_positive += 1
        elif not prediction.should_alert and example.should_alert:
            false_negative += 1
        correct_risk_levels += prediction.risk_level == example.risk_level

    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "count": len(examples),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "risk_level_accuracy": round(correct_risk_levels / len(examples), 4),
        "evidence_citation_rate": round(valid_evidence / predicted_alerts, 4)
        if predicted_alerts
        else 0.0,
        "average_latency_ms": round(total_latency / len(examples), 2),
        "total_tokens": total_tokens,
        "predictions": [asdict(prediction) for prediction in predictions],
    }
````


`EvaluationExample` 的六个字段是人工真值的最小组成：稳定 ID、标题、正文、是否告警、风险等级、原文证据。`Prediction` 复用 ID 和决策字段，新增延迟和 token；`total_tokens=0` 允许离线规则策略不伪造成本。

`load_examples(path)` 不用一次性 `json.loads(整个文件)`，而是按行读取 JSONL。好处是每行独立、追加方便，坏行可以报出准确行号。它跳过空行，捕获 JSON/类型错误并包装为 `invalid evaluation row at line N`。文件为空或 ID 不唯一同样立即拒绝，因为这些错误会让指标没有意义。

`summarize_predictions()` 的第一步比较 ID 集合：

    if set(labels) != {prediction.id for prediction in predictions}:
        raise ValueError("predictions must contain exactly one result per evaluation example")

这同时防止漏预测、预测陌生 ID 和重复 prediction ID 隐藏在集合比较中的问题吗？注意：集合相同但 predictions 含重复、又漏掉其他项时长度可能仍不易看出；当前实现的集合比较加循环会让重复预测被重复计入。正式评估可进一步检查 `len(predictions) == len(examples)` 与 prediction ID 唯一性。

循环内的 `valid_evidence` 只在 `prediction.should_alert` 为真时累加，且将 title 与 content 拼成和分析器相同的 source 格式。precision、recall 和 F1 对零分母返回 0.0，避免报错；风险等级准确率对全部样本计算；平均延迟采用每样本均值；最后用 `asdict()` 把预测 dataclass 转回可写 JSON 的字典。

### `scripts/evaluate.py`：三种策略的统一命令行入口

#### 完整代码

````python
import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.config import get_settings
from app.database import create_database_engine
from app.evaluation import EvaluationExample, Prediction, load_examples, summarize_predictions
from app.models import Alert, Base, Result, Task
from app.services.sentiment import OpenAICompatibleSentimentAnalyzer, RuleBasedSentimentAnalyzer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate alerting strategies on labeled JSONL data.")
    parser.add_argument("--dataset", type=Path, default=Path("evaluation/smoke.jsonl"))
    parser.add_argument("--strategy", choices=("rules", "llm", "agent"), default="rules")
    parser.add_argument("--cost-per-million-tokens", type=float, default=0.0)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def evaluate_rules(examples: list[EvaluationExample]) -> list[Prediction]:
    analyzer = RuleBasedSentimentAnalyzer()
    predictions: list[Prediction] = []
    for example in examples:
        started_at = perf_counter()
        result = analyzer.analyze(example.title, example.content)
        predictions.append(
            Prediction(
                id=example.id,
                should_alert=result.should_alert,
                risk_level=result.risk_level,
                evidence=result.evidence,
                latency_ms=int((perf_counter() - started_at) * 1000),
            )
        )
    return predictions


def get_llm_analyzer() -> OpenAICompatibleSentimentAnalyzer:
    settings = get_settings()
    if not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
        raise RuntimeError("LLM strategy requires LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL")
    return OpenAICompatibleSentimentAnalyzer(
        settings.llm_base_url, settings.llm_api_key, settings.llm_model
    )


async def evaluate_llm(examples: list[EvaluationExample]) -> list[Prediction]:
    analyzer = get_llm_analyzer()
    predictions: list[Prediction] = []
    for example in examples:
        started_at = perf_counter()
        result = await analyzer.analyze(example.title, example.content)
        predictions.append(
            Prediction(
                id=example.id,
                should_alert=result.should_alert,
                risk_level=result.risk_level,
                evidence=result.evidence,
                latency_ms=int((perf_counter() - started_at) * 1000),
                total_tokens=result.total_tokens or 0,
            )
        )
    return predictions


async def evaluate_agent(examples: list[EvaluationExample]) -> list[Prediction]:
    analyzer = get_llm_analyzer()
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    predictions: list[Prediction] = []

    try:
        for example in examples:
            async with session_factory() as session:
                # Agent 使用与单次 LLM 基线相同的结构化文章分析结果。
                pre_analysis = await analyzer.analyze(example.title, example.content)
                task = Task(topic=f"evaluation-{example.id}")
                session.add(task)
                await session.flush()
                result = Result(
                    task_id=task.id,
                    source_url=f"https://evaluation.local/{example.id}",
                    title=example.title,
                    content=example.content,
                    analysis={
                        "risk_level": pre_analysis.risk_level,
                        "sentiment": pre_analysis.sentiment,
                    },
                )
                session.add(result)
                await session.commit()

                started_at = perf_counter()
                run = await ControlledReActEngine.from_settings().run(session, task)
                alert = await session.scalar(select(Alert).where(Alert.result_id == result.id))
                predictions.append(
                    Prediction(
                        id=example.id,
                        should_alert=alert is not None,
                        risk_level=alert.risk_level if alert else "low",
                        evidence=alert.evidence if alert else "",
                        latency_ms=int((perf_counter() - started_at) * 1000),
                        total_tokens=(pre_analysis.total_tokens or 0) + run.total_tokens,
                    )
                )
    finally:
        await engine.dispose()
    return predictions


async def main() -> None:
    args = parse_args()
    examples = load_examples(args.dataset)
    if args.strategy == "rules":
        predictions = evaluate_rules(examples)
    elif args.strategy == "llm":
        predictions = await evaluate_llm(examples)
    else:
        predictions = await evaluate_agent(examples)

    report = summarize_predictions(examples, predictions)
    report["strategy"] = args.strategy
    report["dataset"] = str(args.dataset)
    report["estimated_cost"] = round(
        report["total_tokens"] / 1_000_000 * args.cost_per_million_tokens, 6
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
````


`parse_args()` 定义四个参数：数据集路径、策略、每百万 token 价格假设和可选输出路径。`choices=("rules", "llm", "agent")` 让错误策略在 argparse 层就失败。

`evaluate_rules()` 在循环中先记录 `perf_counter()`，再调用同步规则分析，生成 Prediction。这里的毫秒可能是 0，因为规则很快；这是真实测量精度的结果，不要为了“好看”强行改成 1。

`get_llm_analyzer()` 集中检查 LLM 三元配置，这比在每篇文章循环里重复检查更好。`evaluate_llm()` 是顺序执行：成本、限流和结果顺序都更可控，但 120 篇真实数据会较慢。并发前应先确认供应商限流、重试与成本上限。

`evaluate_agent()` 的设计需要特别诚实：每个样本创建内存 SQLite、Task、Result；它先调用 LLM 得到 `pre_analysis`，然后受控 Agent 再决定是否创建 Alert。预测以数据库中有无 Alert 为准，token 是预分析 token 加 Agent token。因此它衡量的不是“纯 Agent vs 纯 LLM”，而是“LLM 初筛 + Agent 工具决策”这个完整方案。

`try/finally` 保证无论中间一篇失败与否都会 `await engine.dispose()`。`main()` 根据策略选择 sync/async 路径，生成报告，追加 strategy/dataset/estimated_cost，打印并可选写文件。`ensure_ascii=False` 能让中文标注直接保留在 JSON 中。

### `scripts/collect_annotation_candidates.py`：候选不是标签

#### 完整代码

````python
import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from app.config import get_settings
from app.services.fetcher import GNewsFetcher


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="收集供人工标注的 GNews 新闻候选。")
    parser.add_argument("--topic", required=True, help="写入每条候选记录的监控主题。")
    parser.add_argument("--query", action="append", required=True, help="GNews 查询词，可重复传入。")
    parser.add_argument("--output", type=Path, default=Path("evaluation/candidates.jsonl"))
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    settings = get_settings()
    fetcher = GNewsFetcher(
        settings.gnews_api_key or "",
        settings.gnews_api_base_url,
        settings.gnews_max_results,
    )
    rows: list[dict[str, object]] = []
    seen_urls: set[str] = set()
    for query in args.query:
        for article in await fetcher.fetch(query):
            if article.source_url in seen_urls:
                continue
            seen_urls.add(article.source_url)
            row = asdict(article)
            row["topic"] = args.topic
            row["source_query"] = query
            row["annotation_status"] = "unlabeled"
            rows.append(row)
    args.output.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, default=str) for row in rows) + "\n",
        encoding="utf-8",
    )
    print(f"已收集 {len(rows)} 篇不重复新闻，写入 {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
````


`--topic` 和可重复的 `--query` 是刻意分开的。比如 topic 可以是“Tesla 声誉风险监控”，query 只传 `Tesla`；前者记录业务语境，后者适应新闻搜索。`action="append"` 使用户可传多次 `--query`，脚本会逐个抓取。

循环按 `source_url` 用 set 去重，随后 `asdict(article)` 将 NewsArticle 序列化，并附加 `topic`、`source_query`、`annotation_status="unlabeled"`。输出采用一行一 JSON 的 JSONL，并用 `default=str` 处理 datetime。若没有任何文章，当前会写一个只含换行符的文件；后续 prepare 脚本会得到空行列表，这是正常但应提示用户检查查询或限流。

### `scripts/prepare_annotation_sheet.py`：候选转为可人工填写的表格

#### 完整代码

````python
import argparse
import csv
import hashlib
import json
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="将收集到的候选转换为人工标注 CSV。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("evaluation/annotation_sheet.csv"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line]
    fieldnames = [
        "id",
        "topic",
        "source_query",
        "title",
        "source_url",
        "published_at",
        "content",
        "should_alert",
        "risk_level",
        "evidence",
        "notes",
    ]
    with args.output.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            source_url = str(row["source_url"])
            writer.writerow(
                {
                    "id": hashlib.sha256(source_url.encode()).hexdigest()[:12],
                    "topic": row.get("topic", ""),
                    "source_query": row.get("source_query", ""),
                    "title": row["title"],
                    "source_url": source_url,
                    "published_at": row.get("published_at", ""),
                    "content": row["content"],
                    "should_alert": "",
                    "risk_level": "",
                    "evidence": "",
                    "notes": "",
                }
            )
    print(f"已准备 {len(rows)} 条标注记录，写入 {args.output}")


if __name__ == "__main__":
    main()
````


脚本读每条非空 JSONL，固定 fieldnames 的顺序，这保证不同人打开 CSV 时列一致。`utf-8-sig` 会写 BOM，Excel 在 Windows 上因而能正确识别 UTF-8 中文；普通 UTF-8 有时会出现乱码。

`hashlib.sha256(source_url.encode()).hexdigest()[:12]` 将 URL 映射为短稳定 ID。同 URL 再次导出会得到相同 ID，便于合并标注；短哈希有碰撞理论风险，因此 validator 仍会检查唯一性。初始的 should_alert、risk_level、evidence、notes 都是空字符串，脚本绝不自动填入模型标签。

### `scripts/validate_annotations.py`：让人工数据过质量闸门

#### 完整代码

````python
import argparse
import csv
import json
from pathlib import Path


VALID_RISK_LEVELS = {"low", "medium", "high"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="校验人工标签并生成评估 JSONL。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--minimum-count", type=int, default=120)
    return parser.parse_args()


def parse_boolean(value: str, row_number: int) -> bool:
    normalized = value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError(f"row {row_number}: should_alert must be true or false")


def main() -> None:
    args = parse_args()
    with args.input.open(encoding="utf-8-sig", newline="") as input_file:
        rows = list(csv.DictReader(input_file))
    if len(rows) < args.minimum_count:
        raise ValueError(f"need at least {args.minimum_count} rows, found {len(rows)}")

    examples: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for row_number, row in enumerate(rows, start=2):
        identifier = row["id"].strip()
        title = row["title"].strip()
        content = row["content"].strip()
        should_alert = parse_boolean(row["should_alert"], row_number)
        risk_level = row["risk_level"].strip().lower()
        evidence = row["evidence"].strip()
        if not identifier or identifier in seen_ids:
            raise ValueError(f"row {row_number}: id must be present and unique")
        if risk_level not in VALID_RISK_LEVELS:
            raise ValueError(f"row {row_number}: invalid risk_level")
        if should_alert != (risk_level in {"medium", "high"}):
            raise ValueError(f"row {row_number}: should_alert and risk_level disagree")
        if evidence not in f"{title}\n{content}":
            raise ValueError(f"row {row_number}: evidence must be an exact source fragment")
        seen_ids.add(identifier)
        examples.append(
            {
                "id": identifier,
                "title": title,
                "content": content,
                "should_alert": should_alert,
                "risk_level": risk_level,
                "evidence": evidence,
            }
        )
    args.output.write_text(
        "\n".join(json.dumps(example, ensure_ascii=False) for example in examples) + "\n",
        encoding="utf-8",
    )
    print(f"Validated {len(examples)} examples into {args.output}")


if __name__ == "__main__":
    main()
````


`VALID_RISK_LEVELS` 是单一真值集合；`parse_boolean()` 只接受 true/false（大小写可不同，前后空白可有），不接受 yes/no/1/0，避免数据集混杂语义。

读取 CSV 使用 `utf-8-sig`，与导出端匹配。首先检查最低行数，默认 120；随后逐行检查：

1. ID 非空且不重复；
2. `should_alert` 可解析；
3. 风险等级在 low/medium/high；
4. 布尔告警与中高风险规则一致；
5. evidence 是 `title + "\\n" + content` 的精确子串。

所有检查通过才会写 JSONL。这种“先完全验证、后生成输出”的安排避免生成半个可误用的数据集。错误携带 CSV 行号，标注者能定位 Excel 中的具体行。当前不会检查 notes，也不会做第二人复核状态，这些属于后续标注流程治理而非格式验证。

### `scripts/__init__.py`

#### 完整代码

````python
"""本地开发和评估使用的命令行入口。"""
````


空文件让四个脚本能以 `python -m scripts.evaluate` 等模块方式运行。模块方式比直接 `python scripts/evaluate.py` 更稳定，因为后者的 import 根目录会变成 scripts，可能找不到同级 `app` 包。

### `evaluation/annotation_guide.md`

#### 完整代码

````markdown
# 舆情告警标注指南

## 单位与标签

每一行 JSONL 是一篇独立文章。标注者只能根据标题和正文标注，不能参考规则或模型输出。

- `should_alert`：是否应通知监控主题的负责人。
- `risk_level`：`low`、`medium`、`high`。只有 medium/high 才能标为应告警。
- `evidence`：支持标签的原文精确片段；必须能在标题或正文中直接找到。

## 建议标准

- 已发生或由可信来源正式调查的安全、欺诈、数据泄露、召回、诉讼事件，通常应告警。
- 单纯产品进展、中性公告、已澄清谣言、已解决的轻微问题，通常不应告警。
- 不确定时记录分歧原因，由第二位标注者复核；不要让模型替代人工判定。

## 数据集管理

- `smoke.jsonl` 只有 12 条人为构造的管线测试样本，不是正式成绩。
- 正式数据集需至少 120 条真实且人工标注的文章，划分开发集和从未参与调参的测试集。
- 评估报告必须记录数据集版本、标注规则、模型名、提示词版本、运行时间和价格假设。
````


它不是装饰性说明，而是生成真值的实验协议。文件规定何时设 `should_alert=true`、如何区分 low/medium/high、evidence 必须来自哪里、模糊样本如何复核，以及正式集与 smoke 集不可混用。没有这份协议，两位标注者可能都“认真”却在用不同标准，指标会失真。

### `evaluation/smoke.jsonl`

#### 完整代码

````json
{"id":"smoke-01","title":"Regulator opens safety investigation","content":"Regulators opened an investigation after reports of a steering defect.","should_alert":true,"risk_level":"high","evidence":"opened an investigation"}
{"id":"smoke-02","title":"Customers report delivery delay","content":"Several customers filed a complaint about a two-week delivery delay.","should_alert":true,"risk_level":"medium","evidence":"filed a complaint"}
{"id":"smoke-03","title":"New charging station opens","content":"The company opened a public charging station for local drivers.","should_alert":false,"risk_level":"low","evidence":"opened a public charging station"}
{"id":"smoke-04","title":"Company denies fraud rumor","content":"The company denied a fraud rumor and regulators confirmed no investigation is open.","should_alert":false,"risk_level":"low","evidence":"no investigation is open"}
{"id":"smoke-05","title":"Historic recall completed","content":"A recall from 2019 was completed and does not affect current vehicles.","should_alert":false,"risk_level":"low","evidence":"was completed"}
{"id":"smoke-06","title":"Crash reviewed by safety agency","content":"A safety agency is reviewing a crash involving an autonomous driving feature.","should_alert":true,"risk_level":"high","evidence":"reviewing a crash"}
{"id":"smoke-07","title":"Battery material partnership announced","content":"A supplier announced a partnership to expand battery material supply.","should_alert":false,"risk_level":"low","evidence":"partnership"}
{"id":"smoke-08","title":"Customer files repair lawsuit","content":"A customer filed a lawsuit alleging repeated repair delays.","should_alert":true,"risk_level":"high","evidence":"filed a lawsuit"}
{"id":"smoke-09","title":"Drivers praise navigation update","content":"Drivers praised the latest navigation update in an owner forum.","should_alert":false,"risk_level":"low","evidence":"praised"}
{"id":"smoke-10","title":"Data breach report under review","content":"The company said it is reviewing a report of a potential data breach.","should_alert":true,"risk_level":"high","evidence":"potential data breach"}
{"id":"smoke-11","title":"Complaint volume declines","content":"A consumer report said complaint volume declined after the service update.","should_alert":false,"risk_level":"low","evidence":"complaint volume declined"}
{"id":"smoke-12","title":"Resolved delivery delay","content":"A brief delivery delay was resolved before any customer orders were affected.","should_alert":false,"risk_level":"low","evidence":"was resolved"}
````


12 个 JSONL 行各自是一条可独立读取的 `EvaluationExample`。它特意放入容易诱发规则误报的样本：否认 fraud 谣言、历史召回已完成、投诉量下降、延迟已解决；也放入调查、事故、诉讼、潜在数据泄露等应告警样本。它的作用是让你演示“系统至少能跑完整个评估流程”，不是让你对 12 条人工句子训练或比较模型。

### `evaluation/results_rules_smoke.json` 与 `evaluation/candidates_tesla.jsonl`

这两个是运行产生的数据文件，而非手写逻辑。前者保存某次 rules+smoke 的报告，后者是实际从 GNews 收集的一批 Tesla 候选。它们可用于复盘格式和流程，但会随执行时间、查询、模型/规则版本变化；不要编辑它们来“修改实验结果”，应重新运行对应脚本并记录条件。

## A.9 测试文件：每个断言在阻止什么回归

### `tests/test_config.py`

#### 完整代码

````python
from app.config import Settings


def test_settings_have_safe_local_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_env == "development"
    assert settings.database_url == "sqlite+aiosqlite:///./agent.db"
````


只实例化 `Settings(_env_file=None)`，刻意禁止读取本地真实 `.env`。断言开发环境和 SQLite URL 的默认值，保证测试不依赖某位开发者的密钥或配置。这是配置测试最常见却最容易漏掉的隔离手法。

### `tests/test_models.py`

#### 完整代码

````python
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Base
from app.models.result import Result


@pytest.mark.anyio
async def test_all_core_tables_can_be_created() -> None:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    assert {"tasks", "results", "alerts", "agent_traces", "agent_steps"} <= set(
        Base.metadata.tables
    )
    await engine.dispose()


@pytest.mark.anyio
async def test_sqlite_rejects_a_result_with_a_missing_task() -> None:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        session.add(
            Result(
                task_id="missing-task",
                source_url="https://example.com/missing-task",
                title="Invalid result",
                content="This should fail because its task does not exist.",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()

    await engine.dispose()
````


第一个 async 测试在内存 SQLite 创建全部 metadata，断言五个核心表名都存在，防止新增模型后忘记注册。第二个测试故意添加不存在 `task_id` 的 Result，并期待 `IntegrityError`；它检验的不是 SQLAlchemy 类型，而是 `create_database_engine()` 中启用 SQLite 外键的事件监听真的生效。

### `tests/test_fetcher.py`

#### 完整代码

````python
import pytest

from datetime import datetime, timedelta, timezone

from app.services.fetcher import (
    FixtureFetcher,
    GNewsFetcher,
    GoogleNewsRssFetcher,
    NewsArticle,
    normalize_articles,
)


@pytest.mark.anyio
async def test_fixture_fetcher_loads_repeatable_articles() -> None:
    articles = await FixtureFetcher().fetch("Tesla reputation risk")

    assert len(articles) == 20
    assert articles[0].source_url.startswith("https://")


def test_rss_parser_extracts_an_article() -> None:
    xml = """<rss><channel><item><title>Risk headline</title><link>https://example.com/a</link><description>Investigation announced.</description><pubDate>Fri, 01 Aug 2026 08:00:00 GMT</pubDate></item></channel></rss>"""

    articles = GoogleNewsRssFetcher.parse(xml)

    assert articles[0].title == "Risk headline"
    assert articles[0].published_at is not None


def test_gnews_parser_extracts_an_article() -> None:
    payload = {
        "articles": [
            {
                "title": "Tesla investigation update",
                "url": "https://example.com/gnews",
                "description": "Regulators opened an investigation.",
                "publishedAt": "2026-08-06T08:00:00Z",
            }
        ]
    }

    articles = GNewsFetcher.parse(payload)

    assert articles[0].source_url == "https://example.com/gnews"
    assert articles[0].published_at is not None


def test_normalizer_filters_old_unrelated_and_duplicate_articles() -> None:
    now = datetime.now(timezone.utc)
    articles = [
        NewsArticle("Tesla recall", "https://example.com/a#fragment", "Tesla issued a recall", now),
        NewsArticle("Tesla recall", "https://example.com/b", "Duplicate title", now),
        NewsArticle("Other company update", "https://example.com/c", "No matching topic", now),
        NewsArticle("Tesla old news", "https://example.com/d", "Old news", now - timedelta(days=10)),
    ]

    normalized = normalize_articles(articles, "Tesla reputation risk", timedelta(hours=72))

    assert len(normalized) == 1
    assert normalized[0].source_url == "https://example.com/a"
````


fixture 测试确认默认 seed 文件能读取且有 20 篇、URL 是 https。RSS 测试用最小 XML 字符串验证日期解析；GNews 测试只调用纯 `parse()`，不碰真实网络。normalizer 测试构造四种情况：带 fragment 的有效新闻、重复标题、无关主题、过期新闻，最后预期只留下已去 fragment 的第一条。这是一个紧凑但覆盖关键分支的测试设计。

### `tests/test_sentiment.py`

#### 完整代码

````python
import pytest

from app.services.sentiment import (
    OpenAICompatibleSentimentAnalyzer,
    RuleBasedSentimentAnalyzer,
    analyze_with_fallback,
)


def test_high_risk_terms_create_an_alert() -> None:
    title = "Regulator opens investigation"
    content = "The company announced a recall after a safety crash."
    result = RuleBasedSentimentAnalyzer().analyze(title, content)

    assert result.risk_level == "high"
    assert result.should_alert is True
    assert "investigation" in result.evidence.lower()
    assert result.evidence in f"{title}\n{content}"


def test_neutral_article_does_not_create_an_alert() -> None:
    result = RuleBasedSentimentAnalyzer().analyze(
        "New charging site opens", "The station expands access for local drivers."
    )

    assert result.risk_level == "low"
    assert result.should_alert is False


@pytest.mark.anyio
async def test_missing_llm_settings_uses_deterministic_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("LLM_BASE_URL", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "")
    get_settings.cache_clear()
    result = await analyze_with_fallback("Complaint reported", "Customers filed a complaint.")

    assert result.analyzer == "rule_based"
    get_settings.cache_clear()


def test_llm_output_requires_an_exact_source_citation() -> None:
    source = "TITLE: Tesla issues recall\nCONTENT: The recall affects a limited vehicle batch."
    content = (
        '{"sentiment":"negative","risk_level":"high","should_alert":true,'
        '"summary":"Recall requires review.",'
        '"evidence":"The recall affects a limited vehicle batch."}'
    )

    result = OpenAICompatibleSentimentAnalyzer._parse_content(content, source)

    assert result.analyzer == "llm"
    assert result.evidence in source
````


高风险测试同时断言等级、告警布尔值和 evidence 原文归属，避免只测到了关键词却没测证据。中性文章测试防止阈值意外把正常新闻告警。缺配置测试通过 monkeypatch 清空三项 LLM 环境变量并清除 settings cache，验证无网络时会走 rule_based。最后一个测试直接调用私有 `_parse_content()`，以最小输入测试 LLM 引用约束。

值得注意：当前没有一条测试验证“LLM 编造 evidence 会被拒绝”，只有成功的精确引用案例。下一步可以补一个 `pytest.raises(ValueError)` 的反例，让这个最关键的安全约束同时有正反覆盖。

### `tests/test_analyzer_modes.py`

#### 完整代码

````python
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Alert, Base, Task
from app.services.analyzer import analyze_task


@pytest.mark.anyio
async def test_ingestion_mode_can_skip_baseline_alert_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import analyzer as analyzer_module
    from app.services.sentiment import SentimentAnalysis

    class OneArticleFetcher:
        async def fetch(self, _topic: str):
            from app.services.fetcher import NewsArticle

            return [
                NewsArticle(
                    "Investigation headline",
                    "https://example.com/ingestion-mode",
                    "Regulators opened an investigation.",
                )
            ]

    async def fake_analysis(_title: str, _content: str) -> SentimentAnalysis:
        return SentimentAnalysis(
            sentiment="negative",
            risk_level="high",
            should_alert=True,
            summary="Needs review.",
            evidence="Regulators opened an investigation.",
        )

    monkeypatch.setattr(analyzer_module, "FixtureFetcher", OneArticleFetcher)
    monkeypatch.setattr(analyzer_module, "analyze_with_fallback", fake_analysis)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(topic="Tesla")
        session.add(task)
        await session.commit()
        run = await analyze_task(session, task, create_alerts=False)
        alerts = list((await session.scalars(select(Alert))).all())

    assert run.new_results == 1
    assert run.created_alerts == 0
    assert alerts == []
    await database_engine.dispose()
````


测试用 monkeypatch 替换 `FixtureFetcher` 和 `analyze_with_fallback`，让系统只处理一篇确定的高风险新闻。调用 `analyze_task(..., create_alerts=False)` 后断言 Result 增加、created_alerts 为 0、Alert 表为空。这保护“Agent 模式不被基线抢先告警”的架构边界。

### `tests/test_agent_engine.py`

#### 完整代码

````python
import asyncio
import json
from collections.abc import Sequence

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.agent.schemas import (
    CreateAlertInput,
    FinalDecision,
    ModelDecisionResponse,
    SearchNewsInput,
    ToolDecision,
)
from app.agent.tools import AgentTool
from app.database import create_database_engine
from app.models import Alert, AgentStep, AgentTrace, Base, Result, Task


class ScriptedModel:
    def __init__(self, decisions: Sequence[ToolDecision | FinalDecision]) -> None:
        self.decisions = list(decisions)

    async def decide(self, messages, tools, max_output_tokens) -> ModelDecisionResponse:
        decision = self.decisions.pop(0)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=10,
            raw_content=json.dumps(decision.model_dump()),
        )


async def make_session() -> tuple[object, object, Task]:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    session = session_factory()
    task = Task(id="task-agent", topic="Tesla reputation risk")
    session.add(task)
    await session.flush()
    session.add(
        Result(
            id="result-agent",
            task_id=task.id,
            source_url="https://example.com/agent-result",
            title="Regulator opens investigation",
            content="Regulators opened an investigation after a safety complaint.",
            analysis={"risk_level": "high", "sentiment": "negative"},
        )
    )
    await session.commit()
    return engine, session, task


@pytest.mark.anyio
async def test_agent_can_verify_and_create_an_evidence_backed_alert() -> None:
    engine, session, task = await make_session()
    model = ScriptedModel(
        [
            ToolDecision(kind="tool", tool_name="search_news", arguments={"query": "investigation"}),
            ToolDecision(kind="tool", tool_name="verify_event", arguments={"result_id": "result-agent"}),
            ToolDecision(
                kind="tool",
                tool_name="create_alert",
                arguments={
                    "result_id": "result-agent",
                    "summary": "Investigation requires review.",
                    "evidence": "Regulators opened an investigation",
                },
            ),
            FinalDecision(kind="final", summary="Created an evidence-backed alert."),
        ]
    )
    run = await ControlledReActEngine(model).run(session, task)

    alert = await session.scalar(select(Alert).where(Alert.result_id == "result-agent"))
    trace = await session.get(AgentTrace, run.trace_id)
    steps = list((await session.scalars(select(AgentStep))).all())
    assert run.status == "completed"
    assert alert is not None
    assert trace is not None and trace.termination_reason == "final_answer"
    assert len(steps) == 4
    await session.close()
    await engine.dispose()


@pytest.mark.anyio
async def test_repeated_tool_call_stops_the_agent() -> None:
    engine, session, task = await make_session()
    decision = ToolDecision(kind="tool", tool_name="search_news", arguments={"query": "investigation"})
    run = await ControlledReActEngine(ScriptedModel([decision, decision])).run(session, task)

    assert run.status == "stopped"
    assert run.termination_reason == "repeated_tool_call"
    await session.close()
    await engine.dispose()


class SlowInput(BaseModel):
    query: str


@pytest.mark.anyio
async def test_tool_timeout_is_recorded_and_model_can_finish() -> None:
    async def slow_tool(_, __):
        await asyncio.sleep(0.05)
        return {"status": "unexpected"}

    engine, session, task = await make_session()
    slow = AgentTool("slow_tool", "A deliberately slow test tool.", SlowInput, slow_tool)
    model = ScriptedModel(
        [
            ToolDecision(kind="tool", tool_name="slow_tool", arguments={"query": "x"}),
            FinalDecision(kind="final", summary="Finished after a tool timeout."),
        ]
    )
    run = await ControlledReActEngine(
        model, tools=(slow,), tool_timeout_seconds=0.001
    ).run(session, task)

    step = await session.scalar(select(AgentStep).where(AgentStep.step_number == 1))
    assert run.status == "completed"
    assert step is not None and step.error_message == "tool timeout"
    await session.close()
    await engine.dispose()
````


`ScriptedModel` 将一串 `ToolDecision / FinalDecision` 作为队列，每次 `decide()` 弹出一个，因此测试可精确控制 Agent 轨迹而无需调用供应商。`make_session()` 建内存库、Task 和一条 high-risk Result，为三个测试复用最小场景。

第一个测试依次搜索、核验、创建告警、最终完成，断言 Alert 存在、Trace 终止原因为 final_answer、步骤恰为 4。第二个测试连续输出完全相同的 search 调用，断言停止原因为 repeated_tool_call。第三个注入一个 sleep 50ms 的自定义工具，并将超时设为 1ms；随后脚本模型给 final，验证“工具单步超时被记录，但 Agent 有机会继续并正常结束”。

### `tests/test_langgraph_engine.py`

#### 完整代码

````python
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.langgraph_engine import LangGraphAgentEngine
from app.agent.schemas import FinalDecision, ToolDecision
from app.database import create_database_engine
from app.models import AgentStep, Base, Result, Task
from tests.test_agent_engine import ScriptedModel


@pytest.mark.anyio
async def test_langgraph_reuses_the_same_tool_contract_and_terminates() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
    async with session_factory() as session:
        task = Task(id="graph-task", topic="Tesla reputation risk")
        session.add(task)
        await session.flush()
        session.add(
            Result(
                id="graph-result",
                task_id=task.id,
                source_url="https://example.com/graph-result",
                title="Investigation opened",
                content="Regulators opened an investigation.",
                analysis={"risk_level": "high"},
            )
        )
        await session.commit()
        model = ScriptedModel(
            [
                ToolDecision(kind="tool", tool_name="verify_event", arguments={"result_id": "graph-result"}),
                FinalDecision(kind="final", summary="Verified source."),
            ]
        )
        run = await LangGraphAgentEngine(model).run(session, task)
        steps = list((await session.scalars(select(AgentStep))).all())

    assert run.status == "completed"
    assert run.termination_reason == "final_answer"
    assert len(steps) == 2
    await database_engine.dispose()
````


它复用 `ScriptedModel`，但换成 `LangGraphAgentEngine`。测试只让模型核验一条 Result 后结束，断言完成状态、终止原因和两个 Step。这个测试证明两种编排至少共享同一模型/工具契约；它没有、也不应该在单元测试里证明 LangGraph 比手写循环性能更好。

### `tests/test_evaluation.py`

#### 完整代码

````python
from app.evaluation import EvaluationExample, Prediction, summarize_predictions


def test_evaluation_summary_reports_alert_and_evidence_metrics() -> None:
    examples = [
        EvaluationExample("a", "Alert", "Exact evidence", True, "high", "evidence"),
        EvaluationExample("b", "Normal", "No incident", False, "low", "Normal"),
    ]
    predictions = [
        Prediction("a", True, "high", "evidence", latency_ms=10, total_tokens=20),
        Prediction("b", True, "medium", "not from source", latency_ms=30, total_tokens=30),
    ]

    report = summarize_predictions(examples, predictions)

    assert report["precision"] == 0.5
    assert report["recall"] == 1.0
    assert report["evidence_citation_rate"] == 0.5
    assert report["total_tokens"] == 50
````


构造两个真值和两个预测：一个真阳性且证据合法，一个误报且证据不在源文。断言 precision 0.5、recall 1.0、evidence citation rate 0.5、token 总和 50。这个小矩阵能同时防住混淆矩阵和证据统计的常见公式错误。

### `tests/test_annotation_validation.py`

#### 完整代码

````python
import csv
import subprocess
from pathlib import Path

import pytest


def write_sheet(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_annotation_validator_rejects_non_source_evidence(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    output = tmp_path / "output.jsonl"
    write_sheet(
        sheet,
        [
            {
                "id": "sample-1",
                "title": "Recall announced",
                "content": "The company announced a recall.",
                "should_alert": "true",
                "risk_level": "high",
                "evidence": "invented evidence",
            }
        ],
    )

    result = subprocess.run(
        [
            ".venv\\Scripts\\python.exe",
            "-m",
            "scripts.validate_annotations",
            "--input",
            str(sheet),
            "--output",
            str(output),
            "--minimum-count",
            "1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "evidence must be an exact source fragment" in result.stderr
````


它真正启动 `python -m scripts.validate_annotations` 子进程，而非直接 import `main()`。这能验证 argparse、文件编码、退出码和错误文本组成的真实 CLI 行为。测试用 `--minimum-count 1` 降低行数要求，并填写伪造证据，期望非零返回码和 `evidence must be an exact source fragment`。这说明标注校验的最后防线不是靠人记住规则。

### `tests/test_task_results_router.py`

#### 完整代码

````python
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Base, Result, Task
from app.routers.tasks import list_task_results


@pytest.mark.anyio
async def test_task_results_returns_only_the_requested_task_results() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(id="task-results", topic="Tesla")
        other_task = Task(id="other-task-results", topic="SpaceX")
        session.add_all((task, other_task))
        await session.flush()
        session.add_all(
            (
                Result(
                    id="result-for-task",
                    task_id=task.id,
                    source_url="https://example.com/tesla",
                    title="Tesla result",
                    content="Tesla article content.",
                    analysis={"risk_level": "low"},
                ),
                Result(
                    id="result-for-other-task",
                    task_id=other_task.id,
                    source_url="https://example.com/spacex",
                    title="SpaceX result",
                    content="SpaceX article content.",
                ),
            )
        )
        await session.commit()

        results = await list_task_results(task.id, db=session)

    assert [result.id for result in results] == ["result-for-task"]
    assert results[0].analysis == {"risk_level": "low"}
    await database_engine.dispose()


@pytest.mark.anyio
async def test_task_results_rejects_unknown_task() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        with pytest.raises(HTTPException) as error:
            await list_task_results("missing-task", db=session)

    assert error.value.status_code == 404
    await database_engine.dispose()


@pytest.mark.anyio
async def test_task_results_applies_pagination() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(id="paginated-task", topic="Tesla")
        session.add(task)
        await session.flush()
        session.add_all(
            [
                Result(
                    id=f"page-result-{index}",
                    task_id=task.id,
                    source_url=f"https://example.com/{index}",
                    title=f"Result {index}",
                    content="Article content.",
                )
                for index in range(3)
            ]
        )
        await session.commit()

        results = await list_task_results(task.id, limit=1, offset=1, db=session)

    assert len(results) == 1
    assert results[0].id == "page-result-1"
    await database_engine.dispose()
````


这组测试直接调用结果路由，验证查询按 `task_id` 隔离、未知任务返回 404，以及 `limit`/`offset` 能切出一页。它使用内存 SQLite 建表，不依赖真实 `agent.db`，因此不会污染开发数据。

### `tests/test_api_integration.py`

#### 完整代码

````python
from collections.abc import AsyncIterator, Sequence
import json

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.agent.schemas import FinalDecision, ModelDecisionResponse, ToolDecision
from app.database import create_database_engine, get_db
from app.main import app
from app.models import Base
from app.routers import agents
from app.services import analyzer
from app.services.sentiment import RuleBasedSentimentAnalyzer, SentimentAnalysis


class ScriptedAgentModel:
    def __init__(self, decisions: Sequence[ToolDecision | FinalDecision]) -> None:
        self.decisions = list(decisions)

    async def decide(self, messages, tools, max_output_tokens) -> ModelDecisionResponse:
        decision = self.decisions.pop(0)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=5,
            raw_content=json.dumps(decision.model_dump()),
        )


@pytest.mark.anyio
async def test_fixture_analysis_flow_is_idempotent_over_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def analyze_with_rules(title: str, content: str) -> SentimentAnalysis:
        return RuleBasedSentimentAnalyzer().analyze(title, content)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(analyzer, "analyze_with_fallback", analyze_with_rules)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            task_response = await client.post(
                "/tasks", json={"topic": "Tesla reputation risk"}
            )
            assert task_response.status_code == 201
            task_id = task_response.json()["id"]

            first_run = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert first_run.status_code == 200
            assert first_run.json()["fetched_articles"] == 20
            assert first_run.json()["new_results"] == 20
            assert first_run.json()["created_alerts"] > 0

            results_response = await client.get(
                f"/tasks/{task_id}/results?limit=3&offset=1"
            )
            assert results_response.status_code == 200
            results = results_response.json()
            assert len(results) == 3
            assert all(result["task_id"] == task_id for result in results)
            assert all(result["content"] for result in results)

            invalid_page = await client.get(f"/tasks/{task_id}/results?limit=101")
            assert invalid_page.status_code == 422

            alerts_response = await client.get("/alerts")
            assert alerts_response.status_code == 200
            assert len(alerts_response.json()) == first_run.json()["created_alerts"]

            repeated_run = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert repeated_run.status_code == 200
            assert repeated_run.json() == {
                "fetched_articles": 20,
                "new_results": 0,
                "created_alerts": 0,
                "skipped_duplicates": 20,
                "analyzer": "not_run",
            }
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()


@pytest.mark.anyio
async def test_agent_flow_enforces_precondition_and_exposes_trace_over_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def analyze_with_rules(title: str, content: str) -> SentimentAnalysis:
        return RuleBasedSentimentAnalyzer().analyze(title, content)

    scripted_engine = ControlledReActEngine(
        ScriptedAgentModel(
            [FinalDecision(kind="final", summary="No new evidence requires an alert.")]
        )
    )
    monkeypatch.setattr(
        agents.ControlledReActEngine,
        "from_settings",
        classmethod(lambda cls: scripted_engine),
    )
    monkeypatch.setattr(analyzer, "analyze_with_fallback", analyze_with_rules)
    app.dependency_overrides[get_db] = override_get_db

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            task_response = await client.post(
                "/tasks", json={"topic": "Tesla reputation risk"}
            )
            task_id = task_response.json()["id"]

            missing_traces = await client.get("/agents/tasks/missing-task/traces")
            assert missing_traces.status_code == 404

            before_analysis = await client.post(f"/agents/tasks/{task_id}/runs")
            assert before_analysis.status_code == 409

            analyzed = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert analyzed.status_code == 200

            agent_response = await client.post(f"/agents/tasks/{task_id}/runs")
            assert agent_response.status_code == 200
            run = agent_response.json()
            assert run["status"] == "completed"
            assert run["termination_reason"] == "final_answer"

            traces_response = await client.get(f"/agents/tasks/{task_id}/traces")
            assert traces_response.status_code == 200
            traces = traces_response.json()
            assert len(traces) == 1
            assert traces[0]["id"] == run["trace_id"]

            trace_response = await client.get(f"/agents/traces/{run['trace_id']}")
            assert trace_response.status_code == 200
            trace = trace_response.json()
            assert trace["status"] == "completed"
            assert len(trace["steps"]) == 1
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()
````


这是当前项目的 HTTP 层回归测试。它用 `httpx.ASGITransport` 连接 FastAPI 应用，并通过依赖覆盖注入内存数据库；fixture 分析替换为规则分析，Agent 则注入脚本化模型。测试验证创建任务、首次分析、分页结果、参数 422、告警查询、重复运行幂等、Agent 的 409 前置条件、运行响应和 trace 查询。关键在于经过 HTTP 序列验证，而不是只把每个路由函数单独调用一遍。

### 测试包的其他文件

当前 `tests` 目录没有 `__init__.py`，pytest 仍可发现模块；`__pycache__` 中的文件是解释器生成缓存，既不应阅读也不应提交。测试运行命令保持为：

    .\.venv\Scripts\python.exe -m pytest -q

当前回归结果为 27 passed，另有一条 LangGraph 第三方弃用警告；该警告来自依赖包导入，不是业务测试失败。

## A.10 读完后的检查清单

你应当能不用背代码地画出这条调用链：

    HTTP 请求
      -> router
      -> database session
      -> analyzer/fetcher/sentiment
      -> Result 与可选 Alert
      -> Agent engine
      -> typesafe tool
      -> AgentTrace / AgentStep
      -> evaluation report

你也应当能区分四种“模型失败”后的行为：缺 LLM 配置时情感分析直接走规则；情感 LLM 响应异常时记录 fallback 原因并走规则；Agent 缺配置时 API 返回 503 且不启动；Agent 运行中模型超时或格式错误时 Trace 标记 failed。把这些分支讲清楚，比只展示一条成功 Demo 更接近真实工程能力。

---

