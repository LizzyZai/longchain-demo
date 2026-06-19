"""
API Registry - 管理 HTTP API 定义，支持 CRUD 操作和 JSON 文件持久化。

提供:
    - ApiDefinition: 单个 API 定义的数据模型
    - ApiRegistry: 注册表类，支持增/删/改/查 + JSON 文件读写
    - get_registry(): 模块级单例访问器
    - reset_registry(): 重置单例（测试用）
"""

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Optional

# 注册表文件路径，可通过环境变量覆盖
REGISTRY_FILE = os.getenv(
    "API_REGISTRY_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "api_registry.json"),
)


@dataclass
class ApiDefinition:
    """单个 HTTP API 定义的数据模型。"""

    name: str
    description: str
    url: str
    method: str = "GET"
    parameters: dict = field(default_factory=dict)
    is_mock: bool = False
    mock_response: str = ""

    VALID_METHODS = {"GET", "POST", "PUT", "DELETE"}

    def validate(self) -> list[str]:
        """校验字段合法性。返回错误列表，空列表表示合法。"""
        errors = []
        if not self.name or not isinstance(self.name, str):
            errors.append("name is required and must be a non-empty string")
        if not self.description or not isinstance(self.description, str):
            errors.append("description is required and must be a non-empty string")
        if not self.url or not isinstance(self.url, str):
            errors.append("url is required and must be a non-empty string")
        if self.method.upper() not in self.VALID_METHODS:
            errors.append(
                f"method must be one of {sorted(self.VALID_METHODS)}, "
                f"got '{self.method}'"
            )
        if not isinstance(self.parameters, dict):
            errors.append("parameters must be a dict")
        if not isinstance(self.is_mock, bool):
            errors.append("is_mock must be a boolean")
        if not isinstance(self.mock_response, str):
            errors.append("mock_response must be a string")
        return errors

    def to_dict(self) -> dict:
        """序列化为普通 dict，用于 JSON 存储。"""
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ApiDefinition":
        """从 dict 反序列化，忽略未知字段。"""
        known_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known_fields}
        return cls(**filtered)


class ApiRegistry:
    """API 注册表，内存中管理 API 定义，通过 JSON 文件持久化。"""

    def __init__(self, filepath: str = REGISTRY_FILE):
        self._filepath = filepath
        self._apis: dict[str, ApiDefinition] = {}
        self._load()

    # ── 持久化 ──────────────────────────────────────────────

    def _load(self) -> None:
        """从 JSON 文件加载 API 定义。文件不存在或格式错误时初始化为空。"""
        if not os.path.exists(self._filepath):
            self._apis = {}
            return
        try:
            with open(self._filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, IOError):
            self._apis = {}
            return
        apis_list = data.get("apis", [])
        for item in apis_list:
            api = ApiDefinition.from_dict(item)
            if api.name:
                self._apis[api.name] = api

    def _save(self) -> None:
        """将所有 API 定义写入 JSON 文件。"""
        data = {"apis": [api.to_dict() for api in self._apis.values()]}
        with open(self._filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ── CRUD 操作 ───────────────────────────────────────────

    def add(self, api: ApiDefinition) -> str:
        """添加 API 定义。返回空字符串表示成功，否则返回错误消息。"""
        errors = api.validate()
        if errors:
            return "校验失败: " + "; ".join(errors)
        if api.name in self._apis:
            return f"错误: API '{api.name}' 已存在。如需修改请使用 update。"
        self._apis[api.name] = api
        self._save()
        return ""

    def update(self, current_name: str, **kwargs) -> str:
        """更新已有的 API 定义。只更新提供的字段。
        返回空字符串表示成功，否则返回错误消息。

        参数 current_name: 要更新的 API 当前名称。
        kwargs 中的字段会覆盖到 API 定义上。如果要重命名，传 name="新名称"。
        """
        if current_name not in self._apis:
            return f"错误: API '{current_name}' 不存在。"
        existing = self._apis[current_name]
        updated_dict = existing.to_dict()
        updated_dict.update(kwargs)
        updated = ApiDefinition.from_dict(updated_dict)
        errors = updated.validate()
        if errors:
            return "校验失败: " + "; ".join(errors)
        # 如果名称变了，删除旧 key 并检查新名称是否冲突
        if updated.name != current_name:
            if updated.name in self._apis:
                return f"错误: 新名称 '{updated.name}' 已存在。"
            del self._apis[current_name]
        self._apis[updated.name] = updated
        self._save()
        return ""

    def delete(self, name: str) -> str:
        """按名称删除 API 定义。返回空字符串表示成功。"""
        if name not in self._apis:
            return f"错误: API '{name}' 不存在。"
        del self._apis[name]
        self._save()
        return ""

    def get(self, name: str) -> Optional[ApiDefinition]:
        """按名称获取 API 定义，不存在返回 None。"""
        return self._apis.get(name)

    def list_all(self) -> list[ApiDefinition]:
        """返回所有已注册的 API 定义列表。"""
        return list(self._apis.values())

    def exists(self, name: str) -> bool:
        """检查指定名称的 API 是否已注册。"""
        return name in self._apis

    # ── 测试辅助 ────────────────────────────────────────────

    def _clear_for_test(self) -> None:
        """清空所有 API（仅内存，不写盘）。仅供测试使用。"""
        self._apis = {}


# ── 模块级单例 ──────────────────────────────────────────────

_registry: Optional[ApiRegistry] = None


def get_registry(filepath: str = None) -> ApiRegistry:
    """获取或创建注册表单例。"""
    global _registry
    if _registry is None:
        _registry = ApiRegistry(filepath or REGISTRY_FILE)
    return _registry


def reset_registry() -> None:
    """重置注册表单例（测试用）。"""
    global _registry
    _registry = None
