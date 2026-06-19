import os
import sys
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langfuse.callback.langchain import LangchainCallbackHandler

from tools import (
    get_current_time,
    calculator,
    call_api,
    list_registered_apis,
    register_api,
    update_api,
    delete_api,
)

load_dotenv()


def _safe_print(*args, **kwargs) -> None:
    """安全打印，处理 Windows GBK 编码无法输出的 Unicode 字符。"""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        # 将无法编码的字符替换为 ?
        safe_args = []
        for arg in args:
            if isinstance(arg, str):
                safe_args.append(arg.encode(sys.stdout.encoding or "utf-8", errors="replace").decode(sys.stdout.encoding or "utf-8", errors="replace"))
            else:
                safe_args.append(arg)
        print(*safe_args, **kwargs)

_agent = None
_langfuse_handler = None


def _get_langfuse_handler() -> LangchainCallbackHandler | None:
    """初始化 Langfuse Callback Handler，用于 LangChain/LangGraph 追踪。

    从环境变量读取配置：
        LANGFUSE_PUBLIC_KEY  - 公钥
        LANGFUSE_SECRET_KEY  - 密钥
        LANGFUSE_HOST        - 自部署地址（如 http://localhost:3000）

    如果未配置公钥和密钥，则返回 None（不启用追踪）。
    """
    global _langfuse_handler
    if _langfuse_handler is not None:
        return _langfuse_handler

    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    host = os.getenv("LANGFUSE_HOST") or os.getenv("LANGFUSE_BASE_URL", "http://localhost:3000")

    if not public_key or not secret_key:
        _safe_print("[Langfuse] 未配置 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY，跳过追踪")
        return None

    try:
        _langfuse_handler = LangchainCallbackHandler(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
        )
        _safe_print(f"[Langfuse] 已连接: {host}")
        return _langfuse_handler
    except Exception as e:
        _safe_print(f"[Langfuse] 连接失败: {e}")
        return None


def _build_agent():
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("请设置 DEEPSEEK_API_KEY 环境变量或在 .env 文件中配置")

    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro")

    llm = ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0,
    )
    tools = [
        get_current_time,
        calculator,
        call_api,
        list_registered_apis,
        register_api,
        update_api,
        delete_api,
    ]
    return create_agent(llm, tools, checkpointer=InMemorySaver())


def print_message(msg, index: int) -> None:
    """格式化打印一条消息，清晰展示角色和内容。"""
    role_label = {
        "human": "[用户]",
        "ai": "[Agent]",
        "tool": "[工具返回]",
    }

    msg_type = getattr(msg, "type", "unknown")
    label = role_label.get(msg_type, f"[{msg_type}]")

    _safe_print(f"{'─' * 60}")
    _safe_print(f"[{index}] {label}")

    if isinstance(msg, HumanMessage):
        _safe_print(f"    内容: {msg.content}")

    elif isinstance(msg, AIMessage):
        # 1. 打印模型的思考过程（reasoning_content）
        reasoning = None
        if hasattr(msg, "reasoning_content") and msg.reasoning_content:
            reasoning = msg.reasoning_content
        elif "reasoning_content" in (msg.additional_kwargs or {}):
            reasoning = msg.additional_kwargs["reasoning_content"]

        if reasoning:
            _safe_print(f"    [思考过程]:")
            for line in reasoning.strip().split("\n"):
                _safe_print(f"       {line}")

        # 2. 打印工具调用决策
        if msg.tool_calls:
            _safe_print(f"    [决定调用工具]:")
            for tc in msg.tool_calls:
                tool_name = tc.get("name", "unknown")
                tool_args = tc.get("args", {})
                _safe_print(f"       -> {tool_name}({tool_args})")

        # 3. 打印文本回复
        if msg.content:
            _safe_print(f"    回复: {msg.content}")

    elif isinstance(msg, ToolMessage):
        tool_name = getattr(msg, "name", "unknown")
        _safe_print(f"    工具: {tool_name}")
        _safe_print(f"    结果: {msg.content}")

    else:
        _safe_print(f"    {msg}")


def run_agent(query: str, verbose: bool = True) -> str:
    """运行 agent 处理用户查询，返回最终结果。
    当 verbose=True 时，打印完整的推理过程。
    Langfuse 追踪会自动记录每次调用的完整链路。
    """
    global _agent
    if _agent is None:
        _agent = _build_agent()

    # 准备 Langfuse 回调
    langfuse_handler = _get_langfuse_handler()
    callbacks = [langfuse_handler] if langfuse_handler else []

    config = {
        "configurable": {"thread_id": "default-conversation"},
    }
    if callbacks:
        config["callbacks"] = callbacks

    result = _agent.invoke(
        {"messages": [("user", query)]},
        config=config,
    )
    messages = result["messages"]

    if verbose:
        _safe_print("\n" + "=" * 60)
        _safe_print("  [Agent 完整推理过程]")
        _safe_print("=" * 60)
        for i, msg in enumerate(messages):
            print_message(msg, i + 1)
        _safe_print(f"{'─' * 60}")
        _safe_print("[执行完毕]")
        _safe_print("=" * 60 + "\n")

    return messages[-1].content


if __name__ == "__main__":
    import sys

    _safe_print("=" * 60)
    _safe_print("  LangChain Agent 交互模式")
    _safe_print("  输入 exit / quit / q 退出")
    _safe_print("=" * 60 + "\n")

    # 如果有命令行参数，作为第一个问题
    first_query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else None

    while True:
        if first_query:
            query = first_query
            first_query = None
        else:
            try:
                query = input("\n请输入你的问题: ").strip()
            except (EOFError, KeyboardInterrupt):
                _safe_print("\n\n再见！")
                break

        if not query:
            continue
        if query.lower() in ("exit", "quit", "q"):
            _safe_print("再见！")
            break

        _safe_print(f"\n[用户]: {query}")
        try:
            answer = run_agent(query, verbose=True)
            _safe_print(f"[最终答案]: {answer}")
        except KeyboardInterrupt:
            _safe_print("\n\n已中断，返回对话...")
            continue
        except Exception as e:
            _safe_print(f"\n[错误]: {e}")
            continue
