# Function Calling Playground

A small Python project demonstrating how an LLM can select and invoke constrained
application tools, receive tool results, and produce a final answer.

## Included tools

- `calculate(expression)`: arithmetic evaluator using a restricted Python AST (no eval).
- `lookup_order(order_id)`: read-only lookup against a small sample order dataset.
- `search_knowledge_base(query)`: local keyword search over sample knowledge articles.

The app has two paths:

1. **Local tool mode**: test each registered function without any API key or model call.
2. **OpenAI function calling**: optional model-assisted tool selection and multi-step tool loop.

## Run locally

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

Run the test suite:

```bash
python -m pytest -q
```

## OpenAI-powered mode

Set `OPENAI_API_KEY` in your environment or enter it in the app. Optionally set
`OPENAI_MODEL` (default: `gpt-4o-mini`). Never commit credentials.

The OpenAI API is optional and may incur usage charges. Local tool mode and tests
work without an API key.

## Architecture

`app.py` is the Streamlit UI. `toolkit.py` contains the tool registry, JSON
schemas, safe tool execution and bounded OpenAI orchestration. Tool arguments are
validated by the registered function implementations; unknown tools are rejected.
The model can call only these explicitly registered functions. Each execution is
recorded as JSON Lines under `traces/`.

## Limitations

The order records and knowledge articles are demonstration fixtures, not live
business data. Knowledge search is a basic keyword match rather than semantic
retrieval. The calculator intentionally supports a restricted set of arithmetic
operators. The project is an educational demonstration, not a production agent
or an order-management integration.
