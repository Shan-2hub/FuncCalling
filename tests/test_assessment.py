from __future__ import annotations

import json
import time

import pytest

from assessment import CUSTOMER_SCHEMA, create_runtime, run_reminder_chain
from tool_runtime import (
    ApprovalDenied,
    BudgetExceeded,
    InputValidationError,
    OutputValidationError,
    RateLimitExceeded,
    StepLimitExceeded,
    Tool,
    ToolRuntime,
    ToolTimeout,
    TransientToolError,
)


def test_tool_contract_success_and_invalid_input() -> None:
    runtime, _ = create_runtime()
    result = runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    assert result["email"] == "alex@example.test"
    with pytest.raises(InputValidationError):
        runtime.invoke("lookup_customer", {"customer_id": 123})
    contract = runtime.tools["lookup_customer"]
    assert contract.input_schema == CUSTOMER_SCHEMA
    assert contract.side_effect is False
    assert contract.timeout > 0
    assert contract.idempotency_key({"customer_id": "cust-001"})


def test_dry_run_executes_plan_but_never_writes() -> None:
    runtime, store = create_runtime()
    result = run_reminder_chain(runtime, dry_run=True)
    assert [entry["event"] for entry in runtime.trace].count("tool_call") == 3
    assert result["reminder"]["status"] == "would_send"
    assert store.reminders == {}
    assert any(entry["event"] == "dry_run_diff" for entry in runtime.trace)


def test_dry_run_rejects_invalid_preview() -> None:
    runtime = ToolRuntime()
    runtime.register(Tool(
        name="bad_preview",
        fn=lambda **_kwargs: {"ok": True},
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={
            "type": "object", "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"], "additionalProperties": False,
        },
        side_effect=True,
        timeout=1,
        idempotency_key=lambda _args: "preview-key",
        preview=lambda _args: {"invalid": True},
    ))
    with pytest.raises(OutputValidationError):
        runtime.invoke("bad_preview", {}, dry_run=True)
    assert any(item["event"] == "output_quarantined" for item in runtime.trace)


def test_write_requires_recorded_approval_and_is_idempotent() -> None:
    runtime, store = create_runtime()
    args = {"customer_email": "alex@example.test", "invoice_ids": ["inv-100"]}
    with pytest.raises(ApprovalDenied):
        runtime.invoke("send_payment_reminder", args)
    first = runtime.invoke("send_payment_reminder", args, approve=lambda _tool, _args: True)
    second = runtime.invoke("send_payment_reminder", args, approve=lambda _tool, _args: True)
    assert first == second
    assert len(store.reminders) == 1
    assert [item["approved"] for item in runtime.trace if item["event"] == "approval"] == [False, True, True]
    assert any(item["event"] == "idempotency_replay" for item in runtime.trace)


def test_rate_limit_throttles_per_tool() -> None:
    runtime, _ = create_runtime(rate_capacity=1, rate_per_second=0)
    runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    with pytest.raises(RateLimitExceeded):
        runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    assert any(item["event"] == "throttled" for item in runtime.trace)


def test_three_call_chain_passes_results_between_tools() -> None:
    runtime, store = create_runtime()
    result = run_reminder_chain(runtime, approve=True)
    assert result["reminder"]["invoice_ids"] == ["inv-100"]
    assert len([item for item in runtime.trace if item["event"] == "tool_call"]) == 3
    assert result["data_flow"]
    assert len(store.reminders) == 1


def test_retry_transient_error_with_capped_attempts() -> None:
    runtime = ToolRuntime(retry_attempts=3, backoff_base=0, backoff_cap=0)
    calls = {"count": 0}

    def flaky(*, idempotency_key: str, deadline: float) -> dict[str, bool]:
        del idempotency_key, deadline
        calls["count"] += 1
        if calls["count"] == 1:
            raise TransientToolError("temporary")
        return {"ok": True}

    runtime.register(Tool(
        name="flaky",
        fn=flaky,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={
            "type": "object", "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"], "additionalProperties": False,
        },
        side_effect=False,
        timeout=1,
        idempotency_key=lambda _args: "flaky-key",
    ))
    assert runtime.invoke("flaky", {}) == {"ok": True}
    assert calls["count"] == 2
    assert any(item["event"] == "retry" for item in runtime.trace)


def test_timeout_is_traced() -> None:
    runtime = ToolRuntime()

    def slow(*, idempotency_key: str, deadline: float) -> dict[str, bool]:
        del idempotency_key, deadline
        time.sleep(0.05)
        return {"ok": True}

    runtime.register(Tool(
        name="slow",
        fn=slow,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={
            "type": "object", "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"], "additionalProperties": False,
        },
        side_effect=False,
        timeout=0.005,
        idempotency_key=lambda _args: "slow-key",
    ))
    with pytest.raises(ToolTimeout):
        runtime.invoke("slow", {})
    assert any(item["event"] == "timeout" for item in runtime.trace)


def test_budget_rejects_and_logs_oversized_request() -> None:
    runtime, _ = create_runtime(token_budget=1)
    with pytest.raises(BudgetExceeded):
        runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    assert any(item["event"] == "budget_rejected" for item in runtime.trace)


def test_invalid_tool_output_is_quarantined() -> None:
    runtime = ToolRuntime()

    def bad_output(*, idempotency_key: str, deadline: float) -> dict[str, str]:
        del idempotency_key, deadline
        return {"wrong": "shape"}

    runtime.register(Tool(
        name="bad_output",
        fn=bad_output,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        output_schema={
            "type": "object", "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"], "additionalProperties": False,
        },
        side_effect=False,
        timeout=1,
        idempotency_key=lambda _args: "bad-output-key",
    ))
    with pytest.raises(OutputValidationError):
        runtime.invoke("bad_output", {})
    assert any(item["event"] == "output_quarantined" for item in runtime.trace)


def test_chain_has_hard_step_limit() -> None:
    runtime, _ = create_runtime()
    with pytest.raises(StepLimitExceeded):
        run_reminder_chain(runtime, max_steps=2)
    assert runtime.trace[-1]["event"] == "step_limit"


def test_trace_is_structured_json(tmp_path) -> None:
    runtime, _ = create_runtime()
    runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    path = tmp_path / "trace.json"
    runtime.write_trace(path)
    assert json.loads(path.read_text(encoding="utf-8"))["trace"][0]["event"] == "tool_call"
