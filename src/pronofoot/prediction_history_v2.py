"""Archive V2 indépendante avec picks explicites pour les trois marchés."""
from pathlib import Path

from .prediction_history import build_prediction_history


def main() -> None:
    result = build_prediction_history(archive_path=Path("data/processed/prediction-history-v2.json"))
    pending = sum(r.get("evaluation_status") == "pending" for r in result["records"])
    evaluated = sum(r.get("evaluation_status") == "evaluated" for r in result["records"])
    print(
        f"Historique V2 : {len(result['records'])} matchs, {pending} en attente, "
        f"{evaluated} évalués; {result.get('created_this_run', 0)} nouveaux snapshots"
    )


if __name__ == "__main__":
    main()
