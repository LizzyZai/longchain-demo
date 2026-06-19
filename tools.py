import json
import os
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime
from langchain_core.tools import tool

from api_registry import get_registry, reset_registry as _reset_registry


@tool
def get_current_time() -> str:
    """获取当前的日期和时间，包括年月日时分秒和星期几。"""
    now = datetime.now()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    weekday = weekdays[now.weekday()]
    return now.strftime(f"%Y年%m月%d日 %H:%M:%S {weekday}")


@tool
def calculator(expression: str) -> str:
    """执行数学计算。支持加法(+)、减法(-)、乘法(*)、除法(/)以及括号。
    参数 expression 是一个数学表达式字符串，例如 "2 + 3 * 4" 或 "(10 - 5) / 2"。

    注意：只支持数字和 + - * / ( ) . 字符，不支持其他运算。"""
    import re

    # 安全检查：只允许数字、运算符、括号、空格和小数点
    allowed = re.compile(r"^[\d+\-*/().\s]+$")
    if not allowed.match(expression):
        return f"错误：表达式包含不允许的字符。只支持数字和 + - * / ( ) . 运算符"

    try:
        result = eval(expression, {"__builtins__": {}})
        return f"计算结果：{expression} = {result}"
    except ZeroDivisionError:
        return "错误：除数不能为零"
    except SyntaxError as e:
        return f"错误：表达式语法不正确 - {e}"
    except Exception as e:
        return f"计算错误：{e}"


# ══════════════════════════════════════════════════════════════
# API 注册表管理工具
# ══════════════════════════════════════════════════════════════

@tool
def list_registered_apis() -> str:
    """列出注册表中所有已注册的 HTTP API 定义。
    返回每个 API 的名称、描述、URL、HTTP 方法、参数列表、以及是否为 Mock API。
    在不确定有哪些可用 API 或需要查看 API 详情时调用此工具。
    """
    registry = get_registry()
    apis = registry.list_all()
    if not apis:
        return "注册表中没有已注册的 API。你可以使用 register_api 工具来注册新的 API。"

    lines = [f"已注册的 API 共 {len(apis)} 个："]
    for i, api in enumerate(apis, 1):
        mock_label = "[Mock]" if api.is_mock else "[Real HTTP]"
        lines.append(f"  {i}. {api.name} {mock_label}")
        lines.append(f"     描述: {api.description}")
        lines.append(f"     方法: {api.method} | URL: {api.url}")
        if api.parameters:
            param_names = ", ".join(api.parameters.keys())
            lines.append(f"     参数: {param_names}")
    return "\n".join(lines)


@tool
def call_api(api_name: str, params_json: str = "{}") -> str:
    """调用注册表中已定义的 HTTP API。

    通过 API 名称从注册表中查找对应的 API 定义，然后根据配置发起真实 HTTP 请求
    或返回模拟数据（当 is_mock=true 时）。适用于多步骤任务中的 API 链式调用。

    参数 api_name: 注册表中的 API 名称（唯一标识），例如 "get_cluster_list"。
    参数 params_json: JSON 格式的参数字符串，例如 '{"cluster": "prod-cluster"}'。
                      GET 请求时参数拼接到 URL query string，POST/PUT/DELETE 时参数放入 body。

    可以先调用 list_registered_apis 查看所有可用 API 及其参数。
    """
    registry = get_registry()
    api = registry.get(api_name)
    if api is None:
        return (
            f"错误：未找到名为 '{api_name}' 的 API。"
            f"请使用 list_registered_apis 查看所有已注册的 API。"
        )

    # 解析参数
    try:
        params = json.loads(params_json) if params_json else {}
    except json.JSONDecodeError as e:
        return f"错误：参数 JSON 解析失败 - {e}。params_json 必须是有效的 JSON 字符串。"

    if not isinstance(params, dict):
        return "错误：params_json 必须解析为 JSON 对象 (dict)，例如 '{}' 或 '{\"key\": \"value\"}'。"

    # Mock 模式：直接返回 mock_response
    if api.is_mock:
        if api.mock_response:
            return f"[Mock] {api_name}: {api.mock_response}"
        else:
            return f"[Mock] {api_name}: (未配置 mock_response)"

    # Real HTTP 模式
    method = api.method.upper()
    url = api.url

    try:
        if method == "GET":
            if params:
                query_string = urllib.parse.urlencode(params)
                separator = "&" if "?" in url else "?"
                url = f"{url}{separator}{query_string}"
            req = urllib.request.Request(url, method="GET")
        elif method in ("POST", "PUT", "DELETE"):
            body = (
                json.dumps(params, ensure_ascii=False).encode("utf-8")
                if params
                else None
            )
            req = urllib.request.Request(url, data=body, method=method)
            if body:
                req.add_header("Content-Type", "application/json; charset=utf-8")
        else:
            return f"错误：不支持的 HTTP 方法 '{method}'。"

        with urllib.request.urlopen(req, timeout=30) as response:
            response_body = response.read().decode("utf-8")
            return f"[{api_name}] 调用成功:\n{response_body}"

    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8") if e.fp else ""
        try:
            error_data = json.loads(error_body)
            return (
                f"[{api_name}] 调用失败（HTTP {e.code}）："
                f"{error_data.get('error', error_body)}"
            )
        except json.JSONDecodeError:
            return f"[{api_name}] 调用失败（HTTP {e.code}）：{error_body or '未知错误'}"
    except urllib.error.URLError as e:
        return f"[{api_name}] 连接失败：无法连接到 {api.url}。原因：{e.reason}"
    except Exception as e:
        return f"[{api_name}] 调用出错：{e}"


@tool
def register_api(
    name: str,
    description: str,
    url: str,
    method: str = "GET",
    params_schema_json: str = "{}",
    is_mock: bool = False,
    mock_response: str = "",
) -> str:
    """注册一个新的 HTTP API 到注册表中。

    参数 name: API 的唯一名称标识，后续通过 call_api 调用时使用。
    参数 description: API 的功能描述，帮助 Agent 理解何时使用此 API。
    参数 url: API 的完整 URL 地址，例如 "http://localhost:9000/api/clusters"。
    参数 method: HTTP 方法，可选 GET / POST / PUT / DELETE，默认 GET。
    参数 params_schema_json: JSON 格式的参数定义，说明该 API 接受哪些参数。
                            例如 '{"cluster": {"type": "string", "required": true,
                            "description": "集群名称"}}'。
    参数 is_mock: 是否为 Mock API。设为 true 时调用不会发 HTTP 请求，直接返回 mock_response。
    参数 mock_response: 当 is_mock=true 时返回的模拟数据（JSON 字符串）。is_mock=false 时忽略。
    """
    from api_registry import ApiDefinition

    # 解析参数 schema
    try:
        params_schema = json.loads(params_schema_json) if params_schema_json else {}
    except json.JSONDecodeError as e:
        return f"错误：params_schema_json 解析失败 - {e}"

    if not isinstance(params_schema, dict):
        return "错误：params_schema_json 必须解析为 JSON 对象 (dict)。"

    api = ApiDefinition(
        name=name,
        description=description,
        url=url,
        method=method.upper(),
        parameters=params_schema,
        is_mock=is_mock,
        mock_response=mock_response,
    )

    registry = get_registry()
    err = registry.add(api)
    if err:
        return f"注册失败：{err}"

    mode = "Mock" if is_mock else "Real HTTP"
    return f"成功注册 API '{name}'（{mode}）：{description} | {method.upper()} {url}"


@tool
def update_api(name: str, updates_json: str = "{}") -> str:
    """更新注册表中已有的 HTTP API 定义。

    参数 name: 要更新的 API 名称。
    参数 updates_json: JSON 格式的更新字段。只需包含要修改的字段，未包含的字段保持不变。
                       支持的字段：
                       - description: 新的 API 描述
                       - url: 新的 URL 地址
                       - method: 新的 HTTP 方法 (GET/POST/PUT/DELETE)
                       - parameters: 新的参数定义（JSON 对象）
                       - is_mock: 是否使用 Mock 模式 (true/false)
                       - mock_response: 新的模拟返回数据
                       - new_name: 重命名 API（会修改 name 字段）

                       例如：'{"description": "新的描述", "is_mock": true}'
                             '{"new_name": "renamed_api"}'
    """
    import dataclasses
    from api_registry import ApiDefinition

    registry = get_registry()
    if not registry.exists(name):
        return f"错误：API '{name}' 不存在。请使用 list_registered_apis 查看已有 API。"

    # 解析 updates_json
    try:
        updates = json.loads(updates_json) if updates_json else {}
    except json.JSONDecodeError as e:
        return f"错误：updates_json 解析失败 - {e}"

    if not isinstance(updates, dict):
        return "错误：updates_json 必须解析为 JSON 对象 (dict)。"

    # 处理重命名：new_name -> name
    if "new_name" in updates:
        updates["name"] = updates.pop("new_name")

    # 只保留 ApiDefinition 支持的字段
    known_fields = {f.name for f in dataclasses.fields(ApiDefinition)}
    filtered = {k: v for k, v in updates.items() if k in known_fields}

    if not filtered:
        return "错误：没有提供任何有效的更新字段。支持的字段: " + ", ".join(sorted(known_fields))

    err = registry.update(name, **filtered)
    if err:
        return f"更新失败：{err}"

    return f"成功更新 API '{name}'。"


@tool
def delete_api(name: str) -> str:
    """从注册表中删除一个已注册的 HTTP API。

    参数 name: 要删除的 API 名称。
    """
    registry = get_registry()
    err = registry.delete(name)
    if err:
        return f"删除失败：{err}"
    return f"成功删除 API '{name}'。"
