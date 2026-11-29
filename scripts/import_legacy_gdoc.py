#!/usr/bin/env python3
"""One-time convenience wrapper to export and import the legacy Mixes Google Doc."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "engine" / "src"))

from mix_id_engine.config import load_config  # noqa: E402
from mix_id_engine.db import MixDatabase  # noqa: E402
from mix_id_engine.gdoc_importer import import_gdoc_body_json  # noqa: E402

DOC_ID = "1to1YyllwtQBz6ehNGP64gwlbtjtwnIyC1jkkABB5NeU"


def main() -> None:
    cfg = load_config()
    export_path = cfg.resolved_data_dir / "legacy_gdoc_body.json"
    if not export_path.exists():
        res = subprocess.run(
            ["gdocs", "readonly", "dump-body", DOC_ID],
            capture_output=True,
            text=True,
            check=True,
        )
        export_path.write_text(res.stdout, encoding="utf-8")

    payload = json.loads(export_path.read_text(encoding="utf-8"))
    db = MixDatabase(cfg.db_path)
    try:
        stats = import_gdoc_body_json(db, payload)
        print("Legacy Google Doc import complete:", stats)
    finally:
        db.close()


if __name__ == "__main__":
    main()
