# Topic 11 — Advanced Function Calling

A runnable, local Python implementation of the five assessment tasks. It uses a deterministic three-tool workflow so the approval, dry-run, retry, validation, idempotency, timeout, rate-limit, and trace behavior can be reproduced without an API key or external service.

## Setup

Requires Python 3.10 or later.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

`.env` is present and ignored by Git. `OPENAI_API_KEY` is intentionally blank; no credential is needed for the required local assessment. The optional model settings are placeholders only; the assessment does not make live LLM calls.

## Run the tasks

Run a task from this folder:

```powershell
python main.py task1
python main.py task2
python main.py task3 --approve
python main.py task4
python main.py task5 --approve
```

`task3` and `task5` require the explicit `--approve` flag for the write. Add `--dry-run` to task 5 to preview the complete chain instead. `python main.py all` runs the demonstrations, explicitly approves the simulated write, and saves five task traces plus `traces/guardrails.json`. The guardrail trace includes timeout, retry, budget rejection, output quarantine, and step-limit events.

## Implementation map

| Task | Implementation and evidence |
| --- | --- |
| 1. Tool contract | `Tool` metadata includes JSON input/output schemas, side-effect flag, timeout, and deterministic idempotency-key function. Input and output are validated. |
| 2. Dry run | Read tools run; writes produce a validated preview diff and do not modify the in-memory store. |
| 3. Approval | Writes are denied by default. An approval decision is recorded before execution. |
| 4. Rate limit | Each tool has its own token bucket. The demo sets capacity to one and shows the next call being throttled. |
| 5. Chaining | Customer lookup feeds invoice lookup, whose invoice IDs and the customer's email feed the reminder tool. |

The runtime also enforces per-call timeouts, bounded exponential retries for declared transient errors, an estimated serialized-input token budget, and a hard chain step limit. Every invocation and guardrail event is structured in JSON under `traces/`.

## Tests and execution evidence

```powershell
python -m pytest -q
```

Latest test output:

```text
...........                                                              [100%]
19 passed in 0.11s
```

Run `python main.py all` to recreate the JSON traces. To check for common OpenAI key-shaped strings in source files:

```powershell
Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '\\.venv|__pycache__|\\.pytest_cache' } | Select-String -Pattern 'sk-[A-Za-z0-9]{20,}'
```

No output means no matching key-shaped strings were found. The real `.env` is excluded from version control.

## Reflection (300 words)

I built the assessment around a reusable runtime rather than five unrelated scripts. Each tool declares input and output schemas, side-effect status, timeout, rate settings, and an idempotency-key function. Arguments are validated before execution, and results are validated before return. Invalid outputs are quarantined and traced, preventing callers from consuming untrusted payloads.

The sample goal prepares a payment reminder. Customer lookup passes its customer ID to the overdue-invoice tool; the customer's email and returned invoice IDs then feed the reminder tool. The three dependent calls appear in both the result and JSON trace. The reminder is an in-memory write, keeping every demonstration repeatable and preventing external messages or data changes.

Dry-run performs the reads and requests a validated preview from the write tool instead of calling its side-effecting function. Writes are denied unless explicitly approved, and decisions are recorded. Stable keys plus store-level deduplication make repeated reminders idempotent. Each tool has its own token bucket; incoming replays count against the limit so duplicate requests cannot evade throttling.

Tests cover successful and rejected inputs, approval, duplicate writes, dry-run previews, throttling, retries, timeouts, budget exhaustion, quarantined output, and the step cap. The CLI saves a structured trace per task and a separate trace demonstrating guardrail events.

The main limitation is that data and writes are local: there is no live model, database, email provider, or durable idempotency store. Token usage is estimated from serialized input size rather than a model tokenizer. A timed-out Python thread cannot be forcibly stopped, so production tools need cooperative cancellation and provider-side deadlines. The next improvement would connect the contracts to an agent, persistent storage, and a sandbox service. The required implementation needs no secret or API key. Choices favor safety and reproducibility over realism, while leaving clear extension points for providers, persistent state, and model-driven planning.

## Submission note

The source, tests, and execution traces are ready for a repository. Publishing a public GitHub repository and recording/uploading the requested Loom/YouTube demonstration are external submission steps and must be completed by the submitter.

---

## Existing Function Calling Playground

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


## Hosted interface

The assessment tasks are also available in the hosted Streamlit interface:

- Live app: https://function-calling-playground.onrender.com
- Render dashboard: https://dashboard.render.com/web/srv-dcppsanlk1mc73aov9sg

The browser UI exposes Tasks 1-5, guardrail trace generation, a local function-calling playground, and an optional OpenAI-powered function-calling loop. The deterministic assessment path does not require an API key.
