"""Export the control-plane OpenAPI 3.1 document for the typed web client.

Usage:
    .venv/Scripts/python.exe scripts/export_openapi.py [output.json]
Default output: <repo>/web/src/api/openapi.json (then run `npm run gen:api` in web/).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CONTROL_PLANE_DIR.parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "web" / "src" / "api" / "openapi.json"

if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

# The schema must be exportable without live infrastructure.
os.environ.setdefault("EVENT_BUS", "memory")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://nemesisx:nemesisx@localhost:5432/nemesisx")
os.environ.setdefault("JWT_SECRET_KEY", "openapi-export-only-secret-0123456789abcdef")

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def export_openapi(output: Path) -> dict[str, object]:
    application = create_app(Settings())
    schema: dict[str, object] = application.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return schema


def main() -> None:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUTPUT
    schema = export_openapi(target)
    paths = schema.get("paths", {})
    components = schema.get("components", {})
    schemas = components.get("schemas", {}) if isinstance(components, dict) else {}
    count = len(paths) if isinstance(paths, dict) else 0
    count_schemas = len(schemas) if isinstance(schemas, dict) else 0
    print(
        f"wrote {target} (openapi {schema.get('openapi')}, {count} paths, "
        f"{count_schemas} schemas)"
    )


if __name__ == "__main__":
    main()
