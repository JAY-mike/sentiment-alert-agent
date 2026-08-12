import os

import httpx
import streamlit as st


API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8001").rstrip("/")


def request(method: str, path: str, **kwargs):
    response = httpx.request(method, f"{API_BASE_URL}{path}", timeout=60.0, **kwargs)
    if response.is_error:
        raise RuntimeError(response.text)
    return response.json()


st.set_page_config(page_title="舆情风险测试台", layout="wide")
st.title("舆情风险测试台")
st.caption("中文/英文主题自动选择新闻源语言；LLM Judge 仅做辅助质量评审。")

with st.sidebar:
    st.subheader("运行配置")
    api_url = st.text_input("API 地址", value=API_BASE_URL)
    if api_url.rstrip("/") != API_BASE_URL:
        API_BASE_URL = api_url.rstrip("/")
    source = st.selectbox("新闻来源", ["rss", "gnews", "fixture"])
    analyzer_mode = st.selectbox(
        "初判方式",
        ["rules", "auto"],
        format_func=lambda value: "规则基线（快速）" if value == "rules" else "LLM 初判（较慢）",
    )
    create_alerts = st.toggle("自动创建基线告警", value=True)

topic = st.text_input("监控主题", placeholder="例如：特斯拉召回 或 Tesla recall")
run_clicked = st.button("抓取并分析", type="primary", disabled=not topic.strip())

if run_clicked:
    try:
        tasks = request("GET", "/tasks")
        task = next((item for item in tasks if item["topic"] == topic.strip()), None)
        if task is None:
            task = request("POST", "/tasks", json={"topic": topic.strip()})
        run = request(
            "POST",
            f"/tasks/{task['id']}/run",
            params={
                "source": source,
                "create_alerts": create_alerts,
                "analyzer_mode": analyzer_mode,
            },
        )
        st.session_state["task_id"] = task["id"]
        st.session_state["workflow_run_id"] = run["workflow_run_id"]
        st.success(f"分析完成：新增 {run['new_results']} 篇，新增告警 {run['created_alerts']} 条。")
        st.json(run)
    except (httpx.HTTPError, RuntimeError) as error:
        st.error(f"请求失败：{error}")

task_id = st.session_state.get("task_id")
workflow_run_id = st.session_state.get("workflow_run_id")
if workflow_run_id:
    try:
        workflow_run = request("GET", f"/workflow-runs/{workflow_run_id}")
        with st.expander("运行链路"):
            st.json(workflow_run)
    except (httpx.HTTPError, RuntimeError) as error:
        st.error(f"读取运行链路失败：{error}")

if task_id:
    try:
        results = request("GET", f"/tasks/{task_id}/results", params={"limit": 100})
        st.subheader("分析结果")
        for result in results:
            analysis = result.get("analysis") or {}
            with st.expander(f"{analysis.get('risk_level', 'unknown').upper()} | {result['title']}"):
                st.write(result["content"])
                st.json(analysis)
                if st.button("LLM Judge 评审", key=f"judge-{result['id']}"):
                    st.session_state[f"judge-result-{result['id']}"] = request(
                        "POST", f"/judges/results/{result['id']}"
                    )
                verdict = st.session_state.get(f"judge-result-{result['id']}")
                if verdict:
                    st.json(verdict)
    except (httpx.HTTPError, RuntimeError) as error:
        st.error(f"读取结果失败：{error}")
