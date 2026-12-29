from __future__ import annotations

import hashlib
import json
import math
import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


class ToolError(Exception):
    """Base exception for tool execution failures."""


class InputValidationError(ToolError):
    pass


class OutputValidationError(ToolError):
    pass


class ApprovalDenied(ToolError):
    pass


class RateLimitExceeded(ToolError):
    pass


class BudgetExceeded(ToolError):
    pass


class ToolTimeout(ToolError):
    pass


class TransientToolError(ToolError):
    pass


class StepLimitExceeded(ToolError):
    pass


@dataclass
class Tool:
    name: str
    fn: Callable[..., Any]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    side_effect: bool
    timeout: float
    idempotency_key: Callable[[dict[str, Any]], str]
    preview: Callable[[dict[str, Any]], Any] | None = None
    rate_capacity: float = 5
    rate_per_second: float = 1


@dataclass
class TokenBucket:
    capacity: float
    refill_rate: float
    tokens: float = field(init=False)
    updated_at: float = field(default_factory=time.monotonic)

    def __post_init__(self) -> None:
        self.tokens = self.capacity

    def consume(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated_at) * self.refill_rate)
        self.updated_at = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def _validate(value: Any, schema: dict[str, Any], path: str) -> None:
    expected = schema.get("type")
    checks = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
    }
    if expected in checks and not checks[expected](value):
        raise InputValidationError(f"{path} must be {expected}")
    if expected == "object":
        properties = schema.get("properties", {})
        missing = set(schema.get("required", [])) - value.keys()
        if missing:
            raise InputValidationError(f"{path} missing required fields: {', '.join(sorted(missing))}")
        if schema.get("additionalProperties") is False:
            unexpected = value.keys() - properties.keys()
            if unexpected:
                raise InputValidationError(f"{path} has unexpected fields: {', '.join(sorted(unexpected))}")
        for key, item in value.items():
            if key in properties:
                _validate(item, properties[key], f"{path}.{key}")
    if expected == "array":
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                _validate(item, item_schema, f"{path}[{index}]")


class ToolRuntime:
    def __init__(
        self,
        *,
        token_budget: int = 2_000,
        retry_attempts: int = 3,
        backoff_base: float = 0.01,
        backoff_cap: float = 0.05,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.token_budget = token_budget
        self.tokens_used = 0
        self.retry_attempts = retry_attempts
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.sleep = sleep
        self.tools: dict[str, Tool] = {}
        self.buckets: dict[str, TokenBucket] = {}
        self.results: dict[tuple[str, str], Any] = {}
        self.trace: list[dict[str, Any]] = []

    def register(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        if tool.side_effect and tool.preview is None:
            raise ValueError(f"Side-effect tool {tool.name} must define a dry-run preview")
        self.tools[tool.name] = tool
        self.buckets[tool.name] = TokenBucket(tool.rate_capacity, tool.rate_per_second)

    def _event(self, event: str, **details: Any) -> None:
        self.trace.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **details,
        })

    @staticmethod
    def _idempotency_key(tool: Tool, args: dict[str, Any]) -> str:
        key = tool.idempotency_key(args)
        if not isinstance(key, str) or not key:
            raise ValueError(f"Tool {tool.name} produced an invalid idempotency key")
        return key

    def _execute_with_timeout(
        self, tool: Tool, args: dict[str, Any], key: str, attempt: int
    ) -> Any:
        result_queue: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
        deadline = time.monotonic() + tool.timeout

        def run() -> None:
            try:
                result_queue.put((True, tool.fn(**args, idempotency_key=key, deadline=deadline)))
            except Exception as error:
                result_queue.put((False, error))

        worker = threading.Thread(target=run, name=f"tool-{tool.name}", daemon=True)
        worker.start()
        worker.join(tool.timeout)
        if worker.is_alive():
            self._event("timeout", tool=tool.name, attempt=attempt, timeout_seconds=tool.timeout)
            raise ToolTimeout(f"{tool.name} timed out after {tool.timeout:.3f}s")
        succeeded, value = result_queue.get_nowait()
        if not succeeded:
            raise value
        return value

    def _validate_output(
        self, tool_name: str, call_id: str, result: Any, schema: dict[str, Any]
    ) -> None:
        try:
            _validate(result, schema, "result")
        except InputValidationError as error:
            self._event(
                "output_quarantined", tool=tool_name, call_id=call_id, error=str(error)
            )
            raise OutputValidationError(f"Unvalidated output quarantined: {error}") from error

    def invoke(
        self,
        name: str,
        args: dict[str, Any],
        *,
        dry_run: bool = False,
        approve: Callable[[Tool, dict[str, Any]], bool] | None = None,
    ) -> Any:
        if name not in self.tools:
            raise KeyError(f"Unknown tool: {name}")
        tool = self.tools[name]
        call_id = f"call-{len(self.trace) + 1}"
        try:
            _validate(args, tool.input_schema, "args")
            serialized_args = json.dumps(args, sort_keys=True, separators=(",", ":"))
        except (InputValidationError, TypeError, ValueError) as error:
            self._event("input_rejected", tool=name, call_id=call_id, error=str(error))
            raise InputValidationError(str(error)) from error

        estimated_tokens = max(1, math.ceil(len(serialized_args.encode("utf-8")) / 4))
        if self.tokens_used + estimated_tokens > self.token_budget:
            self._event(
                "budget_rejected", tool=name, call_id=call_id,
                estimated_tokens=estimated_tokens, used=self.tokens_used,
                budget=self.token_budget,
            )
            raise BudgetExceeded(
                f"Token budget exceeded: {self.tokens_used + estimated_tokens}>{self.token_budget}"
            )
        self.tokens_used += estimated_tokens

        key = self._idempotency_key(tool, args)
        if tool.side_effect and not dry_run:
            approved = bool(approve and approve(tool, args))
            self._event("approval", tool=name, call_id=call_id, approved=approved)
            if not approved:
                raise ApprovalDenied(f"Approval required for {name}")

        if not self.buckets[name].consume():
            self._event("throttled", tool=name, call_id=call_id)
            raise RateLimitExceeded(f"Rate limit exceeded for {name}")

        cache_key = (name, key)
        if cache_key in self.results:
            self._event("idempotency_replay", tool=name, call_id=call_id, idempotency_key=key)
            return self.results[cache_key]

        self._event(
            "tool_call", tool=name, call_id=call_id, args=args, side_effect=tool.side_effect,
            dry_run=dry_run, idempotency_key=key, estimated_tokens=estimated_tokens,
        )
        if dry_run and tool.side_effect:
            result = tool.preview(args)  # type: ignore[misc]
            self._validate_output(name, call_id, result, tool.output_schema)
            self._event("dry_run_diff", tool=name, call_id=call_id, diff=result)
            return result

        for attempt in range(1, self.retry_attempts + 1):
            try:
                result = self._execute_with_timeout(tool, args, key, attempt)
                self._validate_output(name, call_id, result, tool.output_schema)
                self.results[cache_key] = result
                self._event("tool_result", tool=name, call_id=call_id, result=result, attempt=attempt)
                return result
            except TransientToolError as error:
                if attempt >= self.retry_attempts:
                    self._event("retry_exhausted", tool=name, call_id=call_id, error=str(error))
                    raise
                delay = min(self.backoff_base * (2 ** (attempt - 1)), self.backoff_cap)
                self._event(
                    "retry", tool=name, call_id=call_id, attempt=attempt,
                    next_attempt=attempt + 1, delay_seconds=delay, error=str(error),
                )
                self.sleep(delay)
        raise AssertionError("Retry loop exited unexpectedly")

    def write_trace(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps({"trace": self.trace}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
