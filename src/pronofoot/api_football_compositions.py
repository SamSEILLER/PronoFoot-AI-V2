"""Client et collecte API-Football pour comparaison des compositions et absences.

Le rapprochement avec PitchAPI est volontairement strict (équipes + horaire).
Un match non rapproché n'est jamais associé par simple ressemblance approximative.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


BASE_URL = "https://v3.football.api-sports.io"


def _team_key(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


class APIFootballClient:
    def __init__(self, api_key: str | None = None, session: requests.Session | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY", "")
        if not self.api_key:
            raise ValueError("API_FOOTBALL_KEY est requis.")
        self.session = session or requests.Session()
        self.session.headers.update({
            "x-apisports-key": self.api_key,
            "Accept": "application/json",
        })

    def get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.session.get(
                f"{BASE_URL}/{endpoint.lstrip('/')}",
                params=params,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "inconnu"
            raise RuntimeError(f"API-Football HTTP {status}") from exc
        except (requests.RequestException, ValueError) as exc:
            raise RuntimeError(f"API-Football : {type(exc).__name__}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("Réponse API-Football invalide : objet JSON attendu.")
        if payload.get("errors"):
            # Ne jamais journaliser la clé ni les en-têtes d'authentification.
            raise RuntimeError("API-Football a retourné une erreur fournisseur : " + str(payload.get("errors"))[:500])
        return payload


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fixture_for_match(
    fixtures: list[dict[str, Any]], match: dict[str, Any]
) -> dict[str, Any] | None:
    home = _team_key(match.get("home_team"))
    away = _team_key(match.get("away_team"))
    kickoff = _parse_time(match.get("kickoff_utc"))
    if not home or not away or kickoff is None:
        return None
    candidates = []
    for fixture in fixtures:
        teams = fixture.get("teams") if isinstance(fixture.get("teams"), dict) else {}
        api_home = _team_key((teams.get("home") or {}).get("name"))
        api_away = _team_key((teams.get("away") or {}).get("name"))
        api_kickoff = _parse_time((fixture.get("fixture") or {}).get("date"))
        if api_home != home or api_away != away or api_kickoff is None:
            continue
        delta = abs((api_kickoff - kickoff).total_seconds())
        if delta <= 2 * 3600:
            candidates.append((delta, fixture))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None
    return candidates[0][1]


def collect_api_football_compositions(
    matches: list[dict[str, Any]],
    output_root: Path = Path("data/processed/compositions/api_football"),
    now: datetime | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    api_key = os.getenv("API_FOOTBALL_KEY", "")
    if not api_key:
        return {
            "provider": "API-Football",
            "status": "not_configured",
            "message": "Secret API_FOOTBALL_KEY absent des variables du workflow.",
            "snapshots_created": 0,
        }

    from .compositions import _parse_kickoff, _snapshot_for

    client = APIFootballClient(api_key=api_key)
    fixtures_by_date: dict[str, list[dict[str, Any]]] = {}
    report: dict[str, Any] = {
        "provider": "API-Football",
        "status": "COMPLETE",
        "snapshots_created": 0,
        "mapping_not_found": 0,
        "plan_limited": 0,
        "errors": [],
    }
    for match in matches:
        match_id = match.get("provider_match_id") or match.get("match_id")
        kickoff = _parse_kickoff(match.get("kickoff_utc"))
        if match_id is None or kickoff is None:
            continue
        snapshot = _snapshot_for((kickoff - current).total_seconds() / 3600)
        if snapshot is None:
            continue
        destination = output_root / str(match_id) / f"{snapshot}.json"
        if destination.exists():
            try:
                previous = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            # Les instantanés valides restent immuables. Un rapprochement en échec
            # peut être retenté au passage suivant, sans écraser de donnée confirmée.
            if previous.get("mapping_status") in {"matched", "outside_plan_window"}:
                continue

        date_key = kickoff.date().isoformat()
        # Le compte API-Football actuellement utilisé est un plan gratuit :
        # la réponse réelle indique une fenêtre de fixtures limitée à J-1/J/J+1.
        if date_key < (current.date()).isoformat() or (kickoff.date() - current.date()).days > 1:
            record = {
                "schema_version": 1,
                "provider": "API-Football",
                "match_id": str(match_id),
                "snapshot": snapshot,
                "kickoff_utc": kickoff.isoformat(),
                "collected_at_utc": current.isoformat(),
                "competition": match.get("competition"),
                "home_team": match.get("home_team"),
                "away_team": match.get("away_team"),
                "fixture_id": None,
                "mapping_status": "outside_plan_window",
                "status": "plan_limited",
                "lineups_status": "not_collected_until_official_lineup_window",
                "injuries_status": "not_available",
                "lineups": None,
                "injuries": None,
                "message": "Plan API-Football actuel : fixtures accessibles uniquement autour de la date courante (J-1 à J+1). Une nouvelle collecte sera possible à J-1.",
            }
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
            report["plan_limited"] += 1
            report["snapshots_created"] += 1
            continue

        if date_key not in fixtures_by_date:
            try:
                payload = client.get("fixtures", {"date": date_key})
                fixtures_by_date[date_key] = payload.get("response", [])
            except Exception as exc:
                report["errors"].append({"date": date_key, "error": type(exc).__name__, "detail": str(exc)[:500]})
                fixtures_by_date[date_key] = []

        fixture = _fixture_for_match(fixtures_by_date[date_key], match)
        record: dict[str, Any] = {
            "schema_version": 1,
            "provider": "API-Football",
            "match_id": str(match_id),
            "snapshot": snapshot,
            "kickoff_utc": kickoff.isoformat(),
            "collected_at_utc": current.isoformat(),
            "competition": match.get("competition"),
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
            "fixture_id": None,
            "mapping_status": "not_found",
            "status": "mapping_not_found",
            "lineups_status": "not_collected_until_official_lineup_window",
            "injuries_status": "not_available",
            "lineups": None,
            "injuries": None,
        }
        if fixture is None:
            record["message"] = "Match API-Football non rapproché : identifiants laissés séparés."
            report["mapping_not_found"] += 1
        else:
            fixture_id = (fixture.get("fixture") or {}).get("id")
            record.update({"fixture_id": fixture_id, "mapping_status": "matched"})
            if fixture_id is None:
                record["mapping_status"] = "invalid_fixture_id"
            else:
                try:
                    response = client.get("injuries", {"fixture": fixture_id})
                    values = response.get("response")
                    if isinstance(values, list) and values:
                        record["injuries"] = values
                        record["injuries_status"] = "provided"
                    else:
                        record["injuries_status"] = "not_provided"
                except Exception as exc:
                    record["injuries_status"] = "collection_error"
                    report["errors"].append({
                        "match_id": str(match_id),
                        "snapshot": snapshot,
                        "endpoint": "injuries",
                        "error": type(exc).__name__,
                        "detail": str(exc)[:500],
                    })
        if record["mapping_status"] == "matched":
            record["status"] = "provided" if record["injuries_status"] == "provided" else "not_provided"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["snapshots_created"] += 1

    if report["errors"] or report["mapping_not_found"] or report["plan_limited"]:
        report["status"] = "PARTIAL"
    output_root.mkdir(parents=True, exist_ok=True)
    report_path = output_root.parent / "api-football-report.json"
    if report["snapshots_created"] or report["errors"] or report["mapping_not_found"] or not report_path.exists():
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report
