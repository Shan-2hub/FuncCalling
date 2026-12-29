from __future__ import annotations

from typing import Any

from tool_runtime import (
    ApprovalDenied,
    BudgetExceeded,
    OutputValidationError,
    RateLimitExceeded,
    StepLimitExceeded,
    ToolTimeout,
    Tool,
    ToolRuntime,
    TransientToolError,
)


CUSTOMER_SCHEMA = {
    "type": "object",
    "properties": {"customer_id": {"type": "string"}},
    "required": ["customer_id"],
    "additionalProperties": False,
}
CUSTOMER_RESULT = {
    "type": "object",
    "properties": {
        "customer_id": {"type": "string"},
        "email": {"type": "string"},
        "status": {"type": "string"},
    },
    "required": ["customer_id", "email", "status"],
    "additionalProperties": False,
}
INVOICE_RESULT = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"invoice_id": {"type": "string"}, "amount": {"type": "number"}},
        "required": ["invoice_id", "amount"],
        "additionalProperties": False,
    },
}
REMINDER_ARGS = {
    "type": "object",
    "properties": {
        "customer_email": {"type": "string"},
        "invoice_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["customer_email", "invoice_ids"],
    "additionalProperties": False,
}
REMINDER_RESULT = {
    "type": "object",
    "properties": {
        "status": {"type": "string"},
        "customer_email": {"type": "string"},
        "invoice_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "customer_email", "invoice_ids"],
    "additionalProperties": False,
}


class DemoStore:
    def __init__(self) -> None:
        self.reminders: dict[str, dict[str, Any]] = {}


def create_runtime(
    *,
    token_budget: int = 2_000,
    retry_attempts: int = 3,
    rate_capacity: float = 5,
    rate_per_second: float = 1,
) -> tuple[ToolRuntime, DemoStore]:
    runtime = ToolRuntime(token_budget=token_budget, retry_attempts=retry_attempts)
    store = DemoStore()

    def customer_lookup(*, customer_id: str, idempotency_key: str, deadline: float) -> dict[str, str]:
        del idempotency_key, deadline
        if customer_id != "cust-001":
            raise ValueError(f"Customer not found: {customer_id}")
        return {"customer_id": customer_id, "email": "alex@example.test", "status": "active"}

    def overdue_invoices(
        *, customer_id: str, idempotency_key: str, deadline: float
    ) -> list[dict[str, Any]]:
        del idempotency_key, deadline
        if customer_id != "cust-001":
            return []
        return [{"invoice_id": "inv-100", "amount": 125.0}]

    def send_reminder(
        *,
        customer_email: str,
        invoice_ids: list[str],
        idempotency_key: str,
        deadline: float,
    ) -> dict[str, Any]:
        del deadline
        if idempotency_key not in store.reminders:
            store.reminders[idempotency_key] = {
                "status": "sent",
                "customer_email": customer_email,
                "invoice_ids": list(invoice_ids),
            }
        return store.reminders[idempotency_key]

    def preview_reminder(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "would_send",
            "customer_email": args["customer_email"],
            "invoice_ids": list(args["invoice_ids"]),
        }

    runtime.register(Tool(
        name="lookup_customer",
        fn=customer_lookup,
        input_schema=CUSTOMER_SCHEMA,
        output_schema=CUSTOMER_RESULT,
        side_effect=False,
        timeout=1.0,
        idempotency_key=lambda args: f"lookup:{args['customer_id']}",
        rate_capacity=rate_capacity,
        rate_per_second=rate_per_second,
    ))
    runtime.register(Tool(
        name="list_overdue_invoices",
        fn=overdue_invoices,
        input_schema=CUSTOMER_SCHEMA,
        output_schema=INVOICE_RESULT,
        side_effect=False,
        timeout=1.0,
        idempotency_key=lambda args: f"invoices:{args['customer_id']}",
        rate_capacity=rate_capacity,
        rate_per_second=rate_per_second,
    ))
    runtime.register(Tool(
        name="send_payment_reminder",
        fn=send_reminder,
        input_schema=REMINDER_ARGS,
        output_schema=REMINDER_RESULT,
        side_effect=True,
        timeout=1.0,
        idempotency_key=lambda args: (
            f"reminder:{args['customer_email']}:{','.join(args['invoice_ids'])}"
        ),
        preview=preview_reminder,
        rate_capacity=rate_capacity,
        rate_per_second=rate_per_second,
    ))
    return runtime, store


def run_reminder_chain(
    runtime: ToolRuntime,
    *,
    dry_run: bool = False,
    approve: bool = False,
    max_steps: int = 8,
) -> dict[str, Any]:
    steps = 0

    def call(name: str, args: dict[str, Any]) -> Any:
        nonlocal steps
        if steps >= max_steps:
            runtime._event("step_limit", limit=max_steps, completed_steps=steps)
            raise StepLimitExceeded(f"Step limit reached ({max_steps})")
        steps += 1
        return runtime.invoke(
            name, args, dry_run=dry_run,
            approve=(lambda _tool, _args: approve),
        )

    customer = call("lookup_customer", {"customer_id": "cust-001"})
    invoices = call("list_overdue_invoices", {"customer_id": customer["customer_id"]})
    result = call("send_payment_reminder", {
        "customer_email": customer["email"],
        "invoice_ids": [invoice["invoice_id"] for invoice in invoices],
    })
    return {
        "customer": customer,
        "invoices": invoices,
        "reminder": result,
        "data_flow": [
            "lookup_customer.customer_id -> list_overdue_invoices.customer_id",
            "lookup_customer.email + list_overdue_invoices.invoice_id -> send_payment_reminder",
        ],
    }


def run_task(
    task: str,
    *,
    approve: bool = False,
    dry_run: bool = False,
    token_budget: int = 2_000,
    max_steps: int = 8,
) -> tuple[ToolRuntime, Any]:
    if task == "task4":
        runtime, _ = create_runtime(token_budget=token_budget, rate_capacity=1, rate_per_second=0)
    else:
        runtime, _ = create_runtime(token_budget=token_budget)

    if task == "task1":
        result = runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
        try:
            runtime.invoke("lookup_customer", {"customer_id": 7})
        except Exception as error:
            result = {"success": result, "failure_case": str(error)}
    elif task == "task2":
        result = run_reminder_chain(runtime, dry_run=True, max_steps=max_steps)
    elif task == "task3":
        try:
            result = runtime.invoke(
                "send_payment_reminder",
                {"customer_email": "alex@example.test", "invoice_ids": ["inv-100"]},
                approve=(lambda _tool, _args: approve),
            )
        except ApprovalDenied as error:
            result = {"denied": str(error)}
    elif task == "task4":
        results = []
        for _ in range(2):
            try:
                results.append(runtime.invoke("lookup_customer", {"customer_id": "cust-001"}))
            except RateLimitExceeded as error:
                results.append({"throttled": str(error)})
        result = results
    elif task == "task5":
        result = run_reminder_chain(
            runtime, dry_run=dry_run, approve=approve, max_steps=max_steps
        )
    else:
        raise ValueError(f"Unknown task: {task}")
    return runtime, result


def create_guardrail_evidence() -> ToolRuntime:
    evidence = ToolRuntime()
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    result_schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    attempts = {"count": 0}

    def flaky(*, idempotency_key: str, deadline: float) -> dict[str, bool]:
        del idempotency_key, deadline
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise TransientToolError("temporary failure; retrying")
        return {"ok": True}

    def slow(*, idempotency_key: str, deadline: float) -> dict[str, bool]:
        del idempotency_key, deadline
        import time
        time.sleep(0.05)
        return {"ok": True}

    def invalid(*, idempotency_key: str, deadline: float) -> dict[str, str]:
        del idempotency_key, deadline
        return {"unexpected": "value"}

    for name, fn, timeout in (
        ("retry_probe", flaky, 1),
        ("timeout_probe", slow, 0.005),
        ("validation_probe", invalid, 1),
    ):
        evidence.register(Tool(
            name=name,
            fn=fn,
            input_schema=schema,
            output_schema=result_schema,
            side_effect=False,
            timeout=timeout,
            idempotency_key=lambda _args, tool_name=name: f"{tool_name}:fixed",
        ))

    evidence.invoke("retry_probe", {})
    try:
        evidence.invoke("timeout_probe", {})
    except ToolTimeout:
        pass
    try:
        evidence.invoke("validation_probe", {})
    except OutputValidationError:
        pass

    budget_runtime, _ = create_runtime(token_budget=1)
    try:
        budget_runtime.invoke("lookup_customer", {"customer_id": "cust-001"})
    except BudgetExceeded:
        pass
    evidence.trace.extend(budget_runtime.trace)

    step_runtime, _ = create_runtime()
    try:
        run_reminder_chain(step_runtime, max_steps=2)
    except StepLimitExceeded:
        pass
    evidence.trace.extend(step_runtime.trace)
    return evidence
