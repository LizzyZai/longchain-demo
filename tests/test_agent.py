import pytest
from unittest.mock import patch, MagicMock
import re
from datetime import datetime

import tools as tools_module
from tools import (
    get_current_time,
    calculator,
    call_api,
    list_registered_apis,
)
from api_registry import get_registry, reset_registry
import agent as agent_module
from agent import run_agent


@pytest.fixture(autouse=True)
def reset_agent_cache():
    """每个测试前重置 agent 和 langfuse handler 缓存"""
    agent_module._agent = None
    agent_module._langfuse_handler = None
    yield


@pytest.fixture(autouse=True)
def reset_registry_fixture():
    """每个测试前重置 API 注册表单例。"""
    reset_registry()
    yield


class TestGetCurrentTime:
    """测试获取当前时间工具"""

    def test_returns_valid_format(self):
        result = get_current_time.invoke({})
        pattern = r"\d{4}年\d{2}月\d{2}日 \d{2}:\d{2}:\d{2} 星期[一二三四五六日]"
        assert re.match(pattern, result), f"时间格式不正确: {result}"

    def test_contains_current_year(self):
        result = get_current_time.invoke({})
        current_year = str(datetime.now().year)
        assert current_year in result

    @patch("tools.datetime")
    def test_returns_correct_weekday(self, mock_datetime):
        mock_datetime.now.return_value = datetime(2026, 6, 1, 10, 30, 0)
        result = get_current_time.invoke({})
        assert "星期一" in result
        assert "2026年06月01日 10:30:00" in result


class TestCalculator:
    """测试数字计算工具"""

    def test_addition(self):
        result = calculator.invoke({"expression": "2 + 3"})
        assert "5" in result

    def test_subtraction(self):
        result = calculator.invoke({"expression": "10 - 3"})
        assert "7" in result

    def test_multiplication(self):
        result = calculator.invoke({"expression": "4 * 5"})
        assert "20" in result

    def test_division(self):
        result = calculator.invoke({"expression": "10 / 2"})
        assert "5" in result

    def test_complex_expression(self):
        result = calculator.invoke({"expression": "(2 + 3) * 4 - 6 / 2"})
        assert "17" in result or "17.0" in result

    def test_decimal_calculation(self):
        result = calculator.invoke({"expression": "5.5 + 2.3"})
        assert "7.8" in result

    def test_division_by_zero(self):
        result = calculator.invoke({"expression": "1 / 0"})
        assert "除数不能为零" in result

    def test_invalid_characters(self):
        result = calculator.invoke({"expression": "import os"})
        assert "不允许的字符" in result

    def test_invalid_expression(self):
        result = calculator.invoke({"expression": "2 *"})
        assert "错误" in result

    def test_empty_expression(self):
        result = calculator.invoke({"expression": ""})
        assert "错误" in result


class TestAgent:
    """测试 Agent 集成（mock LLM）"""

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"})
    @patch("agent.create_agent")
    def test_run_agent_returns_content(self, mock_create_agent):
        mock_agent = MagicMock()
        mock_agent.invoke.return_value = {
            "messages": [MagicMock(content="mock result")]
        }
        mock_create_agent.return_value = mock_agent

        result = run_agent("现在几点？", verbose=False)
        assert result == "mock result"

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"})
    @patch("agent.create_agent")
    def test_run_agent_passes_query_to_agent(self, mock_create_agent):
        mock_agent = MagicMock()
        mock_agent.invoke.return_value = {
            "messages": [MagicMock(content="response")]
        }
        mock_create_agent.return_value = mock_agent

        run_agent("1 + 1 等于多少", verbose=False)
        call_args = mock_agent.invoke.call_args[0][0]
        actual_query = call_args["messages"][0][1]
        assert actual_query == "1 + 1 等于多少"

    @patch.dict("os.environ", {
        "DEEPSEEK_API_KEY": "test-key",
        "DEEPSEEK_BASE_URL": "https://api.deepseek.com/v1",
        "DEEPSEEK_MODEL": "deepseek-v4-pro",
    })
    @patch("agent.ChatOpenAI")
    def test_llm_config_passed_correctly(self, mock_chat_openai):
        mock_llm = MagicMock()
        mock_chat_openai.return_value = mock_llm

        agent_module._build_agent()

        call_kwargs = mock_chat_openai.call_args[1]
        assert call_kwargs["model"] == "deepseek-v4-pro"
        assert call_kwargs["base_url"] == "https://api.deepseek.com/v1"
        assert call_kwargs["temperature"] == 0

    @patch.dict("os.environ", {}, clear=True)
    def test_missing_api_key_raises_error(self):
        with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
            agent_module._build_agent()


# ============================================================
# API 注册表工具 — Agent 集成测试
# ============================================================

class TestRegistryIntegration:
    """验证 API 注册表相关工具已正确注册到 agent。"""

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"})
    @patch("agent.create_agent")
    def test_new_tools_registered_with_agent(self, mock_create_agent):
        """验证 call_api / list_registered_apis / register_api 等工具已传给 agent。"""
        mock_agent = MagicMock()
        mock_agent.invoke.return_value = {
            "messages": [MagicMock(content="mock result")]
        }
        mock_create_agent.return_value = mock_agent

        run_agent("列出所有注册的API", verbose=False)

        call_args = mock_create_agent.call_args
        tools = call_args[0][1]  # 第二个位置参数是 tools 列表
        tool_names = [t.name for t in tools]

        assert "call_api" in tool_names
        assert "list_registered_apis" in tool_names
        assert "register_api" in tool_names
        assert "update_api" in tool_names
        assert "delete_api" in tool_names
        # 原有工具仍然存在
        assert "get_current_time" in tool_names
        assert "calculator" in tool_names
