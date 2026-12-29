import json
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from toolkit import TOOL_FUNCTIONS, TOOL_SCHEMAS, ToolError, execute_tool, run_function_calling, write_trace

load_dotenv()
st.set_page_config(page_title="Function Calling Playground", page_icon="🛠️", layout="wide")
st.title("Function Calling Playground")
st.caption("Build and integrate function calling with safe, application-side tools")

st.markdown(
    "Explore how an assistant can select a registered function, provide structured arguments, "
    "receive a tool result, and use that result to answer a request."
)

with st.sidebar:
    st.subheader("Tool registry")
    for name in TOOL_FUNCTIONS:
        st.write(f"• `{name}`")
    st.divider()
    st.caption("Local tool execution works without an API key.")
    st.caption("Model-assisted calling uses the OpenAI API and may incur usage charges.")

local_tab, model_tab, trace_tab = st.tabs(["Local tool execution", "OpenAI function calling", "Execution traces"])

with local_tab:
    st.subheader("Test a registered tool directly")
    tool_name = st.selectbox("Tool", list(TOOL_FUNCTIONS))
    defaults = {
        "calculate": {"expression": "125 * 4 + 20"},
        "lookup_order": {"order_id": "ORD-1001"},
        "search_knowledge_base": {"query": "return policy within 30 days"},
    }
    args_text = st.text_area("Tool arguments (JSON)", json.dumps(defaults[tool_name], indent=2), height=140)
    if st.button("Execute tool", type="primary", key="execute_local"):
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

with model_tab:
    st.subheader("Let the model choose and call a tool")
    key_from_env = os.getenv("OPENAI_API_KEY", "")
    api_key = st.text_input(
        "OpenAI API key (optional when configured in Render Environment)",
        value="",
        type="password",
        help="The key is used only for this request. Do not paste it into GitHub.",
    )
    model = st.text_input("Model", value=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    prompt = st.text_area(
        "Request",
        value="Look up order ORD-1001 and tell me its status and estimated delivery.",
        height=120,
    )
    if not key_from_env and not api_key:
        st.info("Add OPENAI_API_KEY in Render Environment or enter one above to enable model-assisted calling.")
    if st.button("Run function-calling loop", key="run_agent", disabled=not (key_from_env or api_key)):
        try:
            with st.spinner("Calling model and executing approved tools..."):
                result = run_function_calling(prompt, api_key=api_key or None, model=model)
            st.subheader("Assistant response")
            st.write(result["answer"])
            st.subheader("Tool calls")
            st.json(result["tool_calls"])
            st.caption(f"Model: {result['model']} · Tool rounds: {result['rounds']}")
        except Exception as error:
            st.error(f"{type(error).__name__}: {error}")

with trace_tab:
    trace_path = Path("traces/function_calls.jsonl")
    if trace_path.exists():
        st.download_button(
            "Download JSONL trace",
            data=trace_path.read_text(encoding="utf-8"),
            file_name="function_calls.jsonl",
            mime="application/jsonl",
        )
        for line in trace_path.read_text(encoding="utf-8").splitlines()[-30:]:
            try:
                st.json(json.loads(line))
            except json.JSONDecodeError:
                st.code(line)
    else:
        st.info("No execution traces yet. Run a local or model-assisted tool call to create one.")

st.divider()
st.caption("Demo fixtures only: sample order records and static knowledge articles are not connected to live systems.")
