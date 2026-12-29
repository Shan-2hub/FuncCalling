import json
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from assessment import create_guardrail_evidence, create_runtime, run_task
from toolkit import TOOL_FUNCTIONS, ToolError, execute_tool, run_function_calling, write_trace

load_dotenv()
st.set_page_config(page_title="Advanced Function Calling Lab", page_icon="🛠️", layout="wide")
st.title("Advanced Function Calling Lab")
st.caption("Topic 11 · Build and integrate function calling: advanced tools")
st.markdown(
    "Explore typed tool contracts, dry-run previews, explicit approval, per-tool rate limits, "
    "idempotency, chained tool execution and runtime guardrails."
)

assessment_tab, playground_tab, trace_tab = st.tabs(
    ["Assessment tasks", "Function-calling playground", "Execution traces"]
)

with assessment_tab:
    st.subheader("Five assessment tasks")
    st.write(
        "The deterministic assessment path uses local sample data and requires no model API key. "
        "Each task can be reproduced and its structured trace inspected."
    )

    task1, task2 = st.columns(2)
    with task1:
        st.markdown("**Task 1 - Tool contract**")
        st.caption("Input/output JSON schemas, typed arguments, timeout, side-effect metadata and idempotency key.")
        if st.button("Run Task 1", key="task1"):
            runtime, result = run_task("task1")
            runtime.write_trace("traces/task1.json")
            st.session_state["task1_result"] = result
        if "task1_result" in st.session_state:
            st.json(st.session_state["task1_result"])

    with task2:
        st.markdown("**Task 2 - Dry run**")
        st.caption("Executes read steps and previews the write without changing the in-memory store.")
        if st.button("Run Task 2 dry run", key="task2"):
            runtime, result = run_task("task2", dry_run=True)
            runtime.write_trace("traces/task2.json")
            st.session_state["task2_result"] = result
        if "task2_result" in st.session_state:
            st.json(st.session_state["task2_result"])

    st.divider()
    task3, task4 = st.columns(2)
    with task3:
        st.markdown("**Task 3 - Approval gate**")
        st.caption("Write tools are denied unless an explicit approval callback returns true.")
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Show denied write", key="task3_deny"):
                runtime, result = run_task("task3", approve=False)
                runtime.write_trace("traces/task3_denied.json")
                st.session_state["task3_denied"] = result
        with col_b:
            if st.button("Approve sample write", key="task3_approve"):
                runtime, result = run_task("task3", approve=True)
                runtime.write_trace("traces/task3_approved.json")
                st.session_state["task3_approved"] = result
        if "task3_denied" in st.session_state:
            st.error("Expected denial")
            st.json(st.session_state["task3_denied"])
        if "task3_approved" in st.session_state:
            st.success("Sample write approved")
            st.json(st.session_state["task3_approved"])

    with task4:
        st.markdown("**Task 4 - Rate limiting**")
        st.caption("Per-tool token bucket with a one-call capacity in the reproducible demo.")
        if st.button("Run Task 4", key="task4"):
            runtime, result = run_task("task4")
            runtime.write_trace("traces/task4.json")
            st.session_state["task4_result"] = result
        if "task4_result" in st.session_state:
            st.json(st.session_state["task4_result"])

    st.divider()
    st.markdown("**Task 5 - Chained function calls**")
    st.caption(
        "Customer lookup → overdue invoice lookup → payment reminder. "
        "The customer ID, email and invoice IDs flow between tools."
    )
    dry_run = st.checkbox("Dry-run only (do not write)", value=True, key="task5_dry_run")
    approve_write = False
    if not dry_run:
        approve_write = st.checkbox(
            "I approve the simulated in-memory reminder write",
            value=False,
            key="task5_approval",
        )
    if st.button(
        "Run Task 5 chain",
        key="task5",
        disabled=(not dry_run and not approve_write),
    ):
        runtime, result = run_task("task5", dry_run=dry_run, approve=approve_write)
        runtime.write_trace("traces/task5.json")
        st.session_state["task5_result"] = result
    if "task5_result" in st.session_state:
        st.success("Task 5 completed")
        st.json(st.session_state["task5_result"])

    st.divider()
    st.markdown("**Runtime guardrail evidence**")
    st.caption("Demonstrates bounded retry, timeout, token-budget rejection, output quarantine and step limit.")
    if st.button("Generate guardrail trace", key="guardrail_trace"):
        runtime = create_guardrail_evidence()
        runtime.write_trace("traces/guardrails.json")
        st.session_state["guardrail_result"] = runtime.trace
    if "guardrail_result" in st.session_state:
        st.json(st.session_state["guardrail_result"])

with playground_tab:
    st.subheader("Registered local tools")
    st.caption("These additional examples demonstrate arithmetic, sample order lookup and knowledge search.")
    tool_name = st.selectbox("Tool", list(TOOL_FUNCTIONS))
    defaults = {
        "calculate": {"expression": "125 * 4 + 20"},
        "lookup_order": {"order_id": "ORD-1001"},
        "search_knowledge_base": {"query": "return policy within 30 days"},
    }
    args_text = st.text_area("Tool arguments (JSON)", json.dumps(defaults[tool_name], indent=2), height=140)
    if st.button("Execute local tool", key="execute_local"):
        try:
            arguments = json.loads(args_text)
            result = execute_tool(tool_name, arguments)
            st.success("Tool executed successfully.")
            st.json(result)
            write_trace({
                "event": "local_tool_execution",
                "tool": tool_name,
                "arguments": arguments,
                "result": result,
                "status": "success",
            })
        except (json.JSONDecodeError, ToolError) as error:
            st.error(str(error))

    st.divider()
    st.subheader("Optional OpenAI function calling")
    key_from_env = os.getenv("OPENAI_API_KEY", "")
    api_key = st.text_input(
        "OpenAI API key (optional when configured in Render Environment)",
        value="",
        type="password",
        help="The key is used only for this request. Never commit it to GitHub.",
    )
    model = st.text_input("Model", value=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    prompt = st.text_area(
        "Request",
        value="Look up order ORD-1001 and tell me its status and estimated delivery.",
        height=100,
    )
    if not key_from_env and not api_key:
        st.info("The assessment tasks above do not need an API key. Add OPENAI_API_KEY only for this optional model-driven demo.")
    if st.button("Run optional model tool-calling loop", key="run_agent", disabled=not (key_from_env or api_key)):
        try:
            with st.spinner("Calling model and executing approved tools..."):
                result = run_function_calling(prompt, api_key=api_key or None, model=model)
            st.write(result["answer"])
            st.write("Tool calls")
            st.json(result["tool_calls"])
            st.caption(f"Model: {result['model']} · Tool rounds: {result['rounds']}")
        except Exception as error:
            st.error(f"{type(error).__name__}: {error}")

with trace_tab:
    trace_dir = Path("traces")
    if trace_dir.exists():
        files = sorted(trace_dir.glob("*.json"))
        files += sorted(trace_dir.glob("*.jsonl"))
        if files:
            choices = {path.name: path for path in files}
            selected = st.selectbox("Trace file", list(choices))
            data = choices[selected].read_text(encoding="utf-8")
            st.download_button(
                "Download selected trace",
                data=data,
                file_name=selected,
                mime="application/json",
            )
            try:
                st.json(json.loads(data))
            except json.JSONDecodeError:
                st.code(data[-12000:])
        else:
            st.info("No traces yet. Run one of the tasks to create a trace.")
    else:
        st.info("No traces yet. Run one of the tasks to create a trace.")

st.divider()
st.caption(
    "Assessment tasks use deterministic, in-memory sample data. The optional order and knowledge tools are also demo fixtures, not connected to live systems."
)
