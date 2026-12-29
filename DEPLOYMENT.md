# Deployment

## Local development

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

Run tests with:

```bash
python -m pytest -q
```

## Render Web Service

- Runtime: Python
- Python version: 3.11.11 (pinned in `.python-version`)
- Plan: Free
- Region: Frankfurt
- Build command: `pip install -r requirements.txt`
- Start command: `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true`
- Health check path: `/_stcore/health`

Local tools can run without an API key. For model-assisted calling, add
`OPENAI_API_KEY` in Render's Environment settings. Optionally add
`OPENAI_MODEL` (defaults to `gpt-4o-mini`). Never commit credentials.

Render Free web services may sleep after inactivity and their filesystems are
ephemeral. Runtime JSONL traces are therefore temporary. The sample order data
and knowledge articles are in-memory fixtures, not production integrations.
