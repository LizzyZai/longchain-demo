"""测试 API 注册表 CRUD 和 call_api 工具。"""

import json
import os
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from unittest.mock import patch, MagicMock

import api_registry as reg_module
from api_registry import (
    ApiDefinition,
    ApiRegistry,
    get_registry,
    reset_registry,
)
from tools import call_api, list_registered_apis, register_api, update_api, delete_api


# ══════════════════════════════════════════════════════════════
# Fixtures — 测试隔离，避免污染真实 api_registry.json
# ══════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def isolate_registry(tmp_path, monkeypatch):
    """将全局单例替换为临时文件备份的注册表，避免污染真实 api_registry.json。"""
    tmp_file = str(tmp_path / "test_registry.json")
    # 创建空注册表并设为全局单例
    reg = ApiRegistry(filepath=tmp_file)
    reg._clear_for_test()
    monkeypatch.setattr(reg_module, "_registry", reg)
    yield reg
    # 清理
    reg_module._registry = None
    if os.path.exists(tmp_file):
        os.remove(tmp_file)


# ══════════════════════════════════════════════════════════════
# ApiDefinition 校验测试
# ══════════════════════════════════════════════════════════════

class TestApiDefinition:
    """测试 ApiDefinition 数据模型和校验（纯数据类，不涉及注册表）。"""

    def test_valid_definition(self):
        api = ApiDefinition(name="my_api", description="Desc", url="http://x.com")
        assert api.validate() == []

    def test_missing_name(self):
        api = ApiDefinition(name="", description="desc", url="http://x.com")
        assert any("name" in e for e in api.validate())

    def test_missing_description(self):
        api = ApiDefinition(name="x", description="", url="http://x.com")
        assert any("description" in e for e in api.validate())

    def test_missing_url(self):
        api = ApiDefinition(name="x", description="desc", url="")
        assert any("url" in e for e in api.validate())

    def test_invalid_method(self):
        api = ApiDefinition(name="x", description="desc", url="http://x.com", method="PATCH")
        assert any("method" in e for e in api.validate())

    def test_invalid_parameters_type(self):
        api = ApiDefinition(name="x", description="desc", url="http://x.com", parameters="x")
        assert any("parameters" in e for e in api.validate())

    def test_invalid_is_mock_type(self):
        api = ApiDefinition(name="x", description="desc", url="http://x.com", is_mock="yes")
        assert any("is_mock" in e for e in api.validate())

    def test_to_dict_and_from_dict_roundtrip(self):
        api = ApiDefinition(
            name="roundtrip", description="Test", url="http://localhost/api",
            method="POST", parameters={"id": {"type": "int", "required": True}},
            is_mock=True, mock_response='{"result": "ok"}',
        )
        restored = ApiDefinition.from_dict(api.to_dict())
        assert restored.name == api.name
        assert restored.method == api.method
        assert restored.is_mock == api.is_mock
        assert restored.mock_response == api.mock_response

    def test_from_dict_ignores_unknown_fields(self):
        api = ApiDefinition.from_dict({"name": "x", "description": "d", "url": "http://x.com", "extra": 99})
        assert api.name == "x"
        assert not hasattr(api, "extra")

    def test_default_values(self):
        api = ApiDefinition(name="minimal", description="enough", url="http://x.com")
        assert api.method == "GET"
        assert api.parameters == {}
        assert api.is_mock is False
        assert api.mock_response == ""


# ══════════════════════════════════════════════════════════════
# ApiRegistry CRUD 测试（使用 isolate_registry fixture 隔离）
# ══════════════════════════════════════════════════════════════

class TestApiRegistry:
    """测试 ApiRegistry CRUD 操作。"""

    @pytest.fixture
    def sample_api(self):
        return ApiDefinition(
            name="test_api", description="A test API",
            url="http://example.com/api",
            parameters={"q": {"type": "string", "required": False, "description": "query"}},
        )

    def test_add_valid_api(self, isolate_registry, sample_api):
        err = isolate_registry.add(sample_api)
        assert err == ""
        assert isolate_registry.exists("test_api")
        assert len(isolate_registry.list_all()) == 1

    def test_add_duplicate_name(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        err = isolate_registry.add(sample_api)
        assert "已存在" in err or "already exists" in err

    def test_add_invalid_api(self, isolate_registry):
        api = ApiDefinition(name="", description="desc", url="http://x.com")
        err = isolate_registry.add(api)
        assert err != ""

    def test_update_existing_api(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        err = isolate_registry.update("test_api", description="Updated")
        assert err == ""
        assert isolate_registry.get("test_api").description == "Updated"

    def test_update_nonexistent_api(self, isolate_registry):
        err = isolate_registry.update("no_such_api", description="X")
        assert "不存在" in err or "not found" in err

    def test_update_name_change(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        err = isolate_registry.update("test_api", name="renamed_api")
        assert err == ""
        assert not isolate_registry.exists("test_api")
        assert isolate_registry.exists("renamed_api")

    def test_update_name_collision(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        isolate_registry.add(ApiDefinition(name="other", description="X", url="http://y.com"))
        err = isolate_registry.update("other", name="test_api")
        assert "已存在" in err or "already exists" in err

    def test_delete_existing_api(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        err = isolate_registry.delete("test_api")
        assert err == ""
        assert not isolate_registry.exists("test_api")
        assert isolate_registry.list_all() == []

    def test_delete_nonexistent_api(self, isolate_registry):
        err = isolate_registry.delete("no_such_api")
        assert "不存在" in err or "not found" in err

    def test_list_all_empty(self, isolate_registry):
        assert isolate_registry.list_all() == []

    def test_list_all_multiple(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        isolate_registry.add(ApiDefinition(name="api2", description="Another", url="http://z.com"))
        names = {a.name for a in isolate_registry.list_all()}
        assert names == {"test_api", "api2"}

    def test_get_existing_api(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        assert isolate_registry.get("test_api").name == "test_api"

    def test_get_nonexistent_api(self, isolate_registry):
        assert isolate_registry.get("no_such_api") is None

    def test_exists_true(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        assert isolate_registry.exists("test_api") is True

    def test_exists_false(self, isolate_registry):
        assert isolate_registry.exists("no_such_api") is False

    def test_persistence_save_and_reload(self, tmp_path):
        """写入临时文件 → 新实例重新加载 → 数据持久化。"""
        tmp_file = str(tmp_path / "persist.json")
        reg1 = ApiRegistry(filepath=tmp_file)
        reg1._clear_for_test()
        reg1.add(ApiDefinition(name="p", description="d", url="http://p.com"))
        reg2 = ApiRegistry(filepath=tmp_file)
        assert reg2.exists("p")
        assert reg2.get("p").url == "http://p.com"

    def test_load_from_nonexistent_file(self, tmp_path):
        tmp_file = str(tmp_path / "nonexistent.json")
        # 确保文件不存在
        if os.path.exists(tmp_file):
            os.remove(tmp_file)
        reg = ApiRegistry(filepath=tmp_file)
        assert reg.list_all() == []

    def test_clear_for_test(self, isolate_registry, sample_api):
        isolate_registry.add(sample_api)
        assert len(isolate_registry.list_all()) == 1
        isolate_registry._clear_for_test()
        assert len(isolate_registry.list_all()) == 0


# ══════════════════════════════════════════════════════════════
# 模拟 HTTP 辅助函数
# ══════════════════════════════════════════════════════════════

def _mock_urlopen_response(json_data):
    """创建模拟 urlopen 返回值（含 JSON 数据）。"""
    body = json.dumps(json_data, ensure_ascii=False).encode("utf-8")
    m = MagicMock()
    m.__enter__.return_value = m
    m.__exit__.return_value = False
    m.read.return_value = body
    return m


def _mock_http_error(code, body_json=None):
    """创建模拟的 HTTPError。"""
    fp = BytesIO(json.dumps(body_json or {}).encode("utf-8"))
    return HTTPError(
        url="http://localhost:9000/api/test",
        code=code, msg="Error", hdrs=MagicMock(), fp=fp,
    )


# ══════════════════════════════════════════════════════════════
# register_api / update_api / delete_api / list 工具测试
# ══════════════════════════════════════════════════════════════

class TestRegistryTools:
    """测试注册表管理工具（通过 isolate_registry 隔离）。"""

    def test_register_api_success(self):
        result = register_api.invoke({
            "name": "my_api", "description": "My test API",
            "url": "http://example.com/api",
            "is_mock": True, "mock_response": '{"data": "test"}',
        })
        assert "成功注册" in result
        assert "my_api" in result
        assert "Mock" in result

    def test_register_api_default_values(self):
        result = register_api.invoke({
            "name": "simple_api", "description": "Simple",
            "url": "http://example.com/api",
        })
        assert "成功注册" in result
        assert "Real HTTP" in result

    def test_register_api_duplicate(self):
        register_api.invoke({
            "name": "dup_api", "description": "First",
            "url": "http://example.com/api",
        })
        result = register_api.invoke({
            "name": "dup_api", "description": "Second",
            "url": "http://example.com/api",
        })
        assert "失败" in result or "已存在" in result

    def test_register_api_invalid_params_schema(self):
        result = register_api.invoke({
            "name": "bad_api", "description": "Bad",
            "url": "http://example.com/api",
            "params_schema_json": "not valid json",
        })
        assert "错误" in result or "失败" in result

    def test_update_api_success(self):
        register_api.invoke({
            "name": "to_update", "description": "Before",
            "url": "http://example.com/api",
        })
        result = update_api.invoke({
            "name": "to_update",
            "updates_json": '{"description": "After update"}',
        })
        assert "成功更新" in result
        assert get_registry().get("to_update").description == "After update"

    def test_update_api_not_found(self):
        result = update_api.invoke({
            "name": "no_such_api",
            "updates_json": '{"description": "X"}',
        })
        assert "不存在" in result or "错误" in result

    def test_update_api_no_valid_fields(self):
        register_api.invoke({
            "name": "valid_api", "description": "Valid",
            "url": "http://example.com/api",
        })
        result = update_api.invoke({
            "name": "valid_api",
            "updates_json": '{"unknown_field": "x"}',
        })
        assert "错误" in result or "失败" in result

    def test_update_api_rename(self):
        register_api.invoke({
            "name": "old_name", "description": "Test",
            "url": "http://example.com/api",
        })
        result = update_api.invoke({
            "name": "old_name",
            "updates_json": '{"new_name": "new_name"}',
        })
        assert "成功更新" in result
        assert get_registry().exists("new_name")
        assert not get_registry().exists("old_name")

    def test_delete_api_success(self):
        register_api.invoke({
            "name": "to_delete", "description": "Will delete",
            "url": "http://example.com/api",
        })
        result = delete_api.invoke({"name": "to_delete"})
        assert "成功删除" in result
        assert not get_registry().exists("to_delete")

    def test_delete_api_not_found(self):
        result = delete_api.invoke({"name": "no_such_api"})
        assert "不存在" in result or "错误" in result

    def test_list_registered_apis_empty(self, isolate_registry):
        result = list_registered_apis.invoke({})
        assert "没有" in result

    def test_list_registered_apis_with_data(self):
        register_api.invoke({
            "name": "api1", "description": "First",
            "url": "http://a.com/api", "is_mock": True, "mock_response": "{}",
        })
        register_api.invoke({
            "name": "api2", "description": "Second",
            "url": "http://b.com/api",
        })
        result = list_registered_apis.invoke({})
        assert "api1" in result
        assert "api2" in result
        assert "[Mock]" in result
        assert "[Real HTTP]" in result


# ══════════════════════════════════════════════════════════════
# call_api Tool 测试
# ══════════════════════════════════════════════════════════════

class TestCallApi:
    """测试 call_api 工具（Mock + Real HTTP 模式）。"""

    def _setup_api(self, registry, name="test_call", is_mock=True,
                   mock_response='{"result":"ok"}', method="GET",
                   url="http://localhost:9000/api/test"):
        """辅助：在注册表中添加一个测试 API。"""
        registry.add(ApiDefinition(
            name=name, description="Test API for call_api",
            url=url, method=method, parameters={},
            is_mock=is_mock, mock_response=mock_response,
        ))

    def test_call_mock_api(self, isolate_registry):
        self._setup_api(isolate_registry, is_mock=True, mock_response='{"result": "mock"}')
        result = call_api.invoke({"api_name": "test_call"})
        assert "[Mock]" in result
        assert "mock" in result

    def test_call_mock_api_no_response(self, isolate_registry):
        self._setup_api(isolate_registry, is_mock=True, mock_response="")
        result = call_api.invoke({"api_name": "test_call"})
        assert "[Mock]" in result
        assert "未配置" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_get(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        mock_urlopen.return_value = _mock_urlopen_response({"data": "real_response"})
        result = call_api.invoke({"api_name": "test_call", "params_json": '{"q": "hello"}'})
        assert "调用成功" in result
        assert "real_response" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_get_no_params(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        mock_urlopen.return_value = _mock_urlopen_response({"data": "ok"})
        result = call_api.invoke({"api_name": "test_call"})
        assert "调用成功" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_post(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="POST")
        mock_urlopen.return_value = _mock_urlopen_response({"created": True})
        result = call_api.invoke({"api_name": "test_call", "params_json": '{"name": "test"}'})
        assert "调用成功" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_put(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="PUT")
        mock_urlopen.return_value = _mock_urlopen_response({"updated": True})
        result = call_api.invoke({"api_name": "test_call", "params_json": '{"name": "u"}'})
        assert "调用成功" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_delete(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="DELETE")
        mock_urlopen.return_value = _mock_urlopen_response({"deleted": True})
        result = call_api.invoke({"api_name": "test_call", "params_json": '{"id": "123"}'})
        assert "调用成功" in result

    def test_call_api_not_found(self, isolate_registry):
        result = call_api.invoke({"api_name": "no_such_api"})
        assert "未找到" in result or "错误" in result

    def test_call_api_invalid_params_json(self, isolate_registry):
        self._setup_api(isolate_registry)
        result = call_api.invoke({"api_name": "test_call", "params_json": "not json"})
        assert "解析失败" in result

    def test_call_api_params_not_dict(self, isolate_registry):
        self._setup_api(isolate_registry)
        result = call_api.invoke({"api_name": "test_call", "params_json": '["not", "dict"]'})
        assert "对象" in result or "dict" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_http_error(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        mock_urlopen.side_effect = _mock_http_error(500, {"error": "Internal server error"})
        result = call_api.invoke({"api_name": "test_call"})
        assert "调用失败" in result
        assert "500" in result
        assert "Internal server error" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_http_error_non_json(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        fp = BytesIO(b"Plain text error")
        mock_urlopen.side_effect = HTTPError(
            url="http://localhost:9000/api/test", code=503,
            msg="Service Unavailable", hdrs=MagicMock(), fp=fp,
        )
        result = call_api.invoke({"api_name": "test_call"})
        assert "调用失败" in result
        assert "503" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_connection_error(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        mock_urlopen.side_effect = URLError("Connection refused")
        result = call_api.invoke({"api_name": "test_call"})
        assert "连接失败" in result
        assert "Connection refused" in result

    @patch("tools.urllib.request.urlopen")
    def test_call_real_api_general_exception(self, mock_urlopen, isolate_registry):
        self._setup_api(isolate_registry, is_mock=False, method="GET")
        mock_urlopen.side_effect = Exception("Unexpected error")
        result = call_api.invoke({"api_name": "test_call"})
        assert "调用出错" in result
        assert "Unexpected error" in result

    @patch("tools.urllib.request.urlopen")
    def test_get_url_with_existing_query_string(self, mock_urlopen, isolate_registry):
        self._setup_api(
            isolate_registry, is_mock=False, method="GET",
            url="http://localhost:9000/api/test?version=v1",
        )
        mock_urlopen.return_value = _mock_urlopen_response({"ok": True})
        result = call_api.invoke({"api_name": "test_call", "params_json": '{"q": "search"}'})
        assert "调用成功" in result


# ══════════════════════════════════════════════════════════════
# 种子数据加载测试 — 验证真正的 api_registry.json
# ══════════════════════════════════════════════════════════════

class TestSeedData:
    """验证 api_registry.json 种子数据能正确加载。"""

    def test_seed_data_loads(self):
        """用真正的 api_registry.json 加载，验证种子 API 存在。"""
        # 直接用真实文件路径加载（不受 isolate_registry 影响）
        seed_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "api_registry.json",
        )
        reg = ApiRegistry(filepath=seed_file)
        assert reg.exists("get_cluster_list")
        assert reg.exists("get_cluster_nodes")

        cluster_list = reg.get("get_cluster_list")
        assert cluster_list.is_mock is True
        assert "prod-cluster" in cluster_list.mock_response

        cluster_nodes = reg.get("get_cluster_nodes")
        assert cluster_nodes.is_mock is False
        assert cluster_nodes.url == "http://localhost:9000/api/kafka/nodes"
