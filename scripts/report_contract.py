"""打印文档契约的实测计数，作为 AC1/AC2/AC4 的机器可读证据。

输出字段固定，便于在日志中比对：`key=value` 每行一项。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    design = (ROOT / "docs" / "open-platform-design.md").read_text(encoding="utf-8")
    scopes = json.loads((ROOT / "scopes" / "scopes.json").read_text(encoding="utf-8"))
    gateway = (ROOT / "docs" / "gateway-comparison.md").read_text(encoding="utf-8")

    headings = re.findall(r"^## (\d)\. (.+)$", design, flags=re.MULTILINE)
    table_lines = [
        line.strip()
        for line in gateway.splitlines()
        if line.strip().startswith("|")
    ]
    header = [
        cell.strip()
        for cell in table_lines[0].strip("|").split("|")
    ]
    options = [
        row for row in table_lines[1:]
        if not all(set(cell.strip()) <= {"-", ":"} for cell in row.strip("|").split("|"))
    ]

    core = [(number, title) for number, title in headings if 1 <= int(number) <= 6]
    print(f"design_sections_total={len(headings)}")
    print(f"design_core_sections={len(core)}")
    for number, title in headings:
        print(f"design_section_{number}={title.strip()}")
    print(f"scopes_total={len(scopes)}")
    print(
        f"scopes_with_data_range={sum(1 for item in scopes if len(item['data_range']) >= 10)}"
    )
    print(
        "scopes_requiring_member_auth="
        + str(sum(1 for item in scopes if item["requires_member_authorization"]))
    )
    print(f"gateway_dimensions={len(header) - 2}")
    print(f"gateway_option_rows={len(options)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
