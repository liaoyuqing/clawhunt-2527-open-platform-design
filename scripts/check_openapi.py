"""校验 docs/openapi-draft.yaml 是合法 OpenAPI 3 文档；退出码 0 表示通过。"""

from pathlib import Path

import yaml
from openapi_spec_validator import validate_spec

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "openapi-draft.yaml"


def main() -> int:
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    validate_spec(spec)
    print("openapi_valid=true")
    print("openapi_version=" + spec["openapi"])
    print("paths=" + str(len(spec["paths"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
