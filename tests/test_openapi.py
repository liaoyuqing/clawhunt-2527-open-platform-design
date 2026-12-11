"""把 openapi 草案纳入结构校验：语法、核心端点、鉴权方案。"""

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
validator = pytest.importorskip("openapi_spec_validator")

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "openapi-draft.yaml"


def _spec() -> dict:
    return yaml.safe_load(SPEC.read_text(encoding="utf-8"))


def test_spec_is_valid_openapi() -> None:
    """AC1：接口草案必须是合法的 OpenAPI 3 文档，避免评审时无法导入工具。"""
    spec = _spec()
    validator.validate_spec(spec)
    assert spec["openapi"].startswith("3.")


def test_spec_covers_design_endpoints() -> None:
    """草案至少覆盖令牌、事件、预订、Webhook 订阅、审计与用量。"""
    paths = _spec()["paths"]
    required = [
        ("/oauth/token", "post"),
        ("/open/v1/apps/{app_id}", "get"),
        ("/open/v1/events", "get"),
        ("/open/v1/events", "post"),
        ("/open/v1/bookings", "get"),
        ("/open/v1/bookings", "post"),
        ("/open/v1/webhook-subscriptions", "post"),
        ("/open/v1/audit-logs", "get"),
        ("/open/v1/usage", "get"),
    ]
    for path, method in required:
        assert path in paths, path
        assert method in paths[path], (path, method)


def test_spec_declares_bearer_and_scopes() -> None:
    """鉴权方案与 scope 必须显式声明，不能只写在说明文字里。"""
    spec = _spec()
    bearer = spec["components"]["securitySchemes"]["bearerAuth"]
    assert bearer["type"] == "http"
    assert bearer["scheme"] == "bearer"
    declared = {
        op.get("x-required-scope")
        for path_item in spec["paths"].values()
        for op in path_item.values()
        if isinstance(op, dict)
    }
    assert {"events:read", "bookings:write", "webhooks:manage", "audit:read"} <= declared
