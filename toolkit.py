"""Constrained tool registry and bounded OpenAI function-calling loop."""

from __future__ import annotations

import ast
import json
import operator
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "gpt-4o-mini"
MAX_TOOL_ROUNDS = 4

ORDERS: dict[str, dict[str, str]] = {
    "ORD-1001": {"status": "shipped", "eta": "2027-01-03", "item": "Wireless keyboard"},
    "ORD-1002": {"status": "processing", "eta": "2027-01-05", "item": "USB-C dock"},
    "ORD-1003": {"status": "delivered", "eta": "Delivered on 2026-12-27", "item": "Webcam"},
}

KNOWLEDGE: list[dict[str, str]] = [
    {
        "id": "KB-001",
        "title": "Return policy",
        "body": "Unused products can be returned within 30 days of delivery with proof of purchase.",
    },
    {
        "id": "KB-002",
        "title": "Shipping information",
        "body": "Standard shipping normally takes 3 to 5 business days. Tracking is shared after dispatch.",
    },
    {
        "id": "KB-003",
        "title": "Warranty support",
        "body": "Eligible electronics include a 12-month limited warranty. Keep the purchase invoice for support.",
    },
]

_ALLOWED_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


class ToolError(ValueError):
    """Raised when tool input is invalid or the requested tool is unavailable."""


def _eval_node(node: ast.AST) -> int | float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINARY:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 8:
            raise ToolError("Exponent magnitude is limited to 8.")
        try:
            value = _ALLOWED_BINARY[type(node.op)](left, right)
        except (ArithmeticError, OverflowError) as exc:
            raise ToolError(f"Arithmetic operation failed: {exc}") from exc
        if abs(value) > 1_000_000_000_000:
            raise ToolError("Result exceeds the allowed numeric range.")
        return value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY:
        return _ALLOWED_UNARY[type(node.op)](_eval_node(node.operand))
    raise ToolError("Only numeric constants and basic arithmetic operators are allowed.")


def calculate(expression: str) -> dict[str, Any]:
    """Evaluate a basic arithmetic expression without eval or code execution."""
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 120:
        raise ToolError("Expression must be a non-empty string of at most 120 characters.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError("Expression is not valid arithmetic.") from exc
    result = _eval_node(tree.body)
    return {"expression": expression, "result": result}


def lookup_order(order_id: str) -> dict[str, Any]:
    """Look up a sample order by its demonstration identifier."""
    if not isinstance(order_id, str) or not order_id.strip():
        raise ToolError("order_id must be a non-empty string.")
    order = ORDERS.get(order_id.strip().upper())
    if order is None:
        return {"found": False, "order_id": order_id, "message": "No sample order matched that ID."}
    return {"found": True, "order_id": order_id.strip().upper(), **order}


def search_knowledge_base(query: str) -> dict[str, Any]:
    """Search sample policy articles with a simple keyword overlap score."""
    if not isinstance(query, str) or not query.strip() or len(query) > 300:
        raise ToolError("query must be a non-empty string of at most 300 characters.")
    terms = {word.lower().strip(".,?!:;") for word in query.split() if len(word) > 2}
    scored = []
    for article in KNOWLEDGE:
        haystack = f"{article['title']} {article['body']}".lower()
        score = sum(term in haystack for term in terms)
        if score:
            scored.append((score, article))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return {
        "query": query,
        "results": [article for _, article in scored[:3]],
        "message": "Keyword search over the built-in demo articles.",
    }


TOOL_FUNCTIONS = {
    "calculate": calculate,
    "lookup_order": lookup_order,
    "search_knowledge_base": search_knowledge_base,
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": "Evaluate a basic arithmetic expression safely.",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_order",
            "description": "Look up a sample order using its order ID.",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": "Search the sample knowledge base for policy or support information.",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
]


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute one allow-listed function with JSON-object arguments."""
    function = TOOL_FUNCTIONS.get(name)
    if function is None:
        raise ToolError(f"Tool '{name}' is not registered.")
    if not isinstance(arguments, dict):
        raise ToolError("Tool arguments must be a JSON object.")
    try:
        return function(**arguments)
    except TypeError as exc:
        raise ToolError(f"Invalid arguments for {name}: {exc}") from exc


def write_trace(
    event: dict[str, Any],
    trace_path: str | Path = "traces/function_calls.jsonl",
) -> None:
    """Append one structured event to a JSONL trace file."""
    path = Path(trace_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "trace_id": event.get("trace_id", uuid.uuid4().hex),
        **event,
    }
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=True, default=str) + "\n")


def run_function_calling(
    prompt: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    max_tool_rounds: int = MAX_TOOL_ROUNDS,
    trace_path: str | Path = "traces/function_calls.jsonl",
) -> dict[str, Any]:
    """Ask OpenAI to choose tools, execute them locally, and return a final answer."""
    credential = api_key or os.getenv("OPENAI_API_KEY")
    if not credential:
        raise ToolError("Set OPENAI_API_KEY or enter it in the app to use model-assisted function calling.")
    if max_tool_rounds < 1 or max_tool_rounds > MAX_TOOL_ROUNDS:
        raise ToolError(f"max_tool_rounds must be between 1 and {MAX_TOOL_ROUNDS}.")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise ToolError("Prompt must be non-empty and no longer than 4,000 characters.")

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise ToolError("Install dependencies with: pip install -r requirements.txt") from exc

    client = OpenAI(api_key=credential, timeout=25.0, max_retries=1)
    selected_model = model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant with access to three read-only or calculation tools. "
                "Use tools when they help answer the request. Never claim that sample order records "
                "or sample policy articles are live production data. Do not invent tool results."
            ),
        },
        {"role": "user", "content": prompt},
    ]
    trace_id = uuid.uuid4().hex
    calls_executed: list[dict[str, Any]] = []

    for round_number in range(1, max_tool_rounds + 1):
        response = client.chat.completions.create(
            model=selected_model,
            messages=messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            parallel_tool_calls=False,
        )
        message = response.choices[0].message
        if not message.tool_calls:
            answer = message.content or "The model returned no text response."
            write_trace(
                {
                    "trace_id": trace_id,
                    "event": "completed",
                    "model": selected_model,
                    "tool_calls": calls_executed,
                    "rounds": round_number,
                },
                trace_path,
            )
            return {
                "answer": answer,
                "tool_calls": calls_executed,
                "rounds": round_number,
                "model": selected_model,
            }

        messages.append(message.model_dump(exclude_none=True))
        tool_call = message.tool_calls[0]
        tool_name = tool_call.function.name
        try:
            arguments = json.loads(tool_call.function.arguments)
            result = execute_tool(tool_name, arguments)
            call_status = "success"
        except (json.JSONDecodeError, ToolError) as exc:
            arguments = {"raw": tool_call.function.arguments}
            result = {"error": str(exc)}
            call_status = "error"

        call_record = {
            "round": round_number,
            "tool": tool_name,
            "arguments": arguments,
            "result": result,
            "status": call_status,
        }
        calls_executed.append(call_record)
        write_trace(
            {"trace_id": trace_id, "event": "tool_execution", **call_record},
            trace_path,
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(result, ensure_ascii=True, default=str),
            }
        )

    write_trace(
        {
            "trace_id": trace_id,
            "event": "round_limit_reached",
            "max_tool_rounds": max_tool_rounds,
            "tool_calls": calls_executed,
        },
        trace_path,
    )
    return {
        "answer": "Stopped because the maximum tool-call round limit was reached.",
        "tool_calls": calls_executed,
        "rounds": max_tool_rounds,
        "model": selected_model,
        "limit_reached": True,
    }
