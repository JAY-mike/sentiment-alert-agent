# 中英文舆情风险评测集 v1

该数据集包含 40 条离线、固定且人工审核的短新闻样本：20 条英文、20 条中文。标签包含是否告警、风险等级与原文精确证据。

- 高风险：12 条，覆盖调查、召回、诉讼、事故、数据泄露和欺诈。
- 中风险：8 条，覆盖投诉、延迟、下滑和抗议。
- 低风险：20 条，覆盖正常业务、已解决历史事件及否定语境。

运行规则基线：

```powershell
.\.venv\Scripts\python.exe -m scripts.evaluate --dataset evaluation\benchmark_zh_en_v1.jsonl --strategy rules --output evaluation\results_rules_benchmark_zh_en_v1.json
```

运行 LLM 时会真实调用配置的模型；`llm_fallback_count` 统计调用失败或证据不合格后回退到规则的次数。报告中的 `evidence_source_exact_rate` 衡量预测证据是否为输入原文片段，`evidence_gold_match_rate` 衡量是否严格匹配人工 gold 证据。该评测集是工程回归基准，不可用作真实线上分布或模型泛化能力的证明。
