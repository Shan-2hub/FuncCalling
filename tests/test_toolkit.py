import pytest

from toolkit import ToolError, calculate, execute_tool, lookup_order, search_knowledge_base


def test_calculate_basic_expression():
    assert calculate("12 * (3 + 2)")["result"] == 60


def test_calculate_blocks_python_execution():
    with pytest.raises(ToolError):
        calculate("__import__('os').system('echo unsafe')")


def test_calculate_blocks_large_exponent():
    with pytest.raises(ToolError):
        calculate("2 ** 12")


def test_lookup_order_known_and_unknown():
    assert lookup_order("ORD-1001")["status"] == "shipped"
    assert lookup_order("ORD-9999")["found"] is False


def test_knowledge_search_returns_matching_article():
    result = search_knowledge_base("return policy 30 days")
    assert result["results"]
    assert result["results"][0]["id"] == "KB-001"


def test_unknown_tool_is_rejected():
    with pytest.raises(ToolError):
        execute_tool("execute_shell", {})


def test_tool_arguments_must_be_object():
    with pytest.raises(ToolError):
        execute_tool("calculate", "1+1")
