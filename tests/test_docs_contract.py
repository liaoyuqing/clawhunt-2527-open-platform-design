"""把文档类 AC 变成可执行断言：6 个部分、scope 清单、网关对比维度。"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs" / "open-platform-design.md"
GATEWAY = ROOT / "docs" / "gateway-comparison.md"
SCOPES_JSON = ROOT / "scopes" / "scopes.json"
SCOPES_MD = ROOT / "scopes" / "scope-list.md"

# AC1：6 个核心编号章节固定为 应用模型、鉴权、scope、限流、Webhook、审计；
# 网关选型保留为非核心章节，不计入这 6 部分。
REQUIRED_SECTIONS = {
    "1": "应用模型",
    "2": "鉴权",
    "3": "scope",
    "4": "限流",
    "5": "Webhook",
    "6": "审计",
}


def _design_text() -> str:
    return DESIGN.read_text(encoding="utf-8")


def test_design_document_has_six_sections() -> None:
    """AC1：设计文档必须按验收标准包含应用模型、鉴权、scope、限流、Webhook、审计与配额 6 部分。"""
    text = _design_text()
    headings = dict(
        re.findall(r"^## (\d)\. (.+)$", text, flags=re.MULTILINE)
    )
    for number, keyword in REQUIRED_SECTIONS.items():
        assert number in headings, f"缺少第 {number} 部分"
        assert keyword in headings[number], (
            f"第 {number} 部分标题应包含 {keyword}，实际为 {headings[number]}"
        )


def _scope_section() -> str:
    match = re.search(
        r"^## 3\. scope[^\n]*\n(.*?)(?=^## \d+\. )",
        _design_text(),
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match, "缺少第 3 部分 scope"
    return match.group(1)


def test_design_document_scope_section_embeds_catalog() -> None:
    """AC1/AC2：scope 章节须写明命名、读写分类、会员授权、最小授权与变更复审，并嵌入 13 项清单。"""
    section = _scope_section()
    for token in ("命名规则", "读写分类", "会员授权", "最小授权", "变更复审", "13 项"):
        assert token in section, f"scope 章节缺少：{token}"
    names = [
        item["scope"]
        for item in json.loads(SCOPES_JSON.read_text(encoding="utf-8"))
    ]
    table_rows = re.findall(
        r"^\| `([a-z_]+:[a-z_]+)` \|", section, flags=re.MULTILINE
    )
    assert len(names) == 13
    assert len(table_rows) == len(names), "scope 章节清单条数与 JSON 不一致"
    assert set(table_rows) == set(names), "scope 章节清单条目与 JSON 不一致"


def test_design_document_states_auth_and_limit_constants() -> None:
    """AC1/AC3：关键口径必须写明，避免文档只剩概念。"""
    text = _design_text()
    for token in (
        "client_credentials",
        "authorization_code",
        "PKCE",
        "2 小时",
        "30 天",
        "60 次/分",
        "10 次/分",
        "429",
        "Retry-After",
        "HMAC-SHA256",
        "event_id",
        "6 次",
        "24 小时",
        "令牌哈希",
    ):
        assert token in text, f"设计文档缺少关键口径：{token}"


def test_design_document_excludes_sensitive_capabilities() -> None:
    """AC1：明确不开放金额计算与敏感信息批量导出。"""
    text = _design_text()
    assert "明确不开放" in text
    assert "金额计算" in text
    assert "敏感信息" in text


def test_scope_catalog_has_at_least_ten_entries() -> None:
    """AC2：scope 清单不少于 10 项。"""
    scopes = json.loads(SCOPES_JSON.read_text(encoding="utf-8"))
    assert isinstance(scopes, list)
    assert len(scopes) >= 10
    names = [item["scope"] for item in scopes]
    assert len(names) == len(set(names)), "scope 名称必须唯一"


def test_each_scope_declares_data_range_and_authorization() -> None:
    """AC2：每一项都要有数据范围与是否需要会员授权。"""
    scopes = json.loads(SCOPES_JSON.read_text(encoding="utf-8"))
    for item in scopes:
        assert set(item) >= {
            "scope",
            "title",
            "class",
            "data_range",
            "requires_member_authorization",
        }, item
        assert item["class"] in {"read", "write"}, item
        assert len(item["data_range"]) >= 10, item
        assert isinstance(item["requires_member_authorization"], bool), item


def test_scope_markdown_matches_catalog_size() -> None:
    """scope 清单表与 JSON 条目数一致，避免两处漂移。"""
    scopes = json.loads(SCOPES_JSON.read_text(encoding="utf-8"))
    text = SCOPES_MD.read_text(encoding="utf-8")
    table_rows = re.findall(r"^\| `([a-z_]+:[a-z_]+)` \|", text, flags=re.MULTILINE)
    assert len(table_rows) == len(scopes)
    assert set(table_rows) == {item["scope"] for item in scopes}


def _table_rows(path: Path) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if all(set(cell) <= {"-", ":"} for cell in cells):
            continue
        rows.append(cells)
    return rows


def test_gateway_comparison_has_four_dimensions_and_four_options() -> None:
    """AC4：网关对比表至少 4 个候选方案、4 个对比维度。"""
    rows = _table_rows(GATEWAY)
    assert len(rows) >= 5, "应为 1 行表头 + 至少 4 行候选方案"
    header, body = rows[0], rows[1:]
    assert header[0] == "候选方案"
    dimensions = header[1:-1]
    assert len(dimensions) >= 4, f"维度不足：{dimensions}"
    for required in ("部署方式", "许可证", "插件生态", "运维成本"):
        assert required in dimensions, f"缺少必比维度：{required}"
    options = [row[0] for row in body if len(row) == len(header)]
    assert len(options) >= 4, f"候选方案不足：{options}"
    assert any("APISIX" in option for option in options)
    assert any("Kong" in option for option in options)
