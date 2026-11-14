"""CLI de collecte du contexte des matchs par Gemini."""
from __future__ import annotations
import json
from .predictions.gemini import run_collection

def main() -> None:
    report = run_collection()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["errors"]:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
