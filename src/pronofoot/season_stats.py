"""Season goal-frequency statistics, isolated by competition and season."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time"}
FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}
THRESHOLDS = (0, 1, 2, 3)


def _read_json(
    path: Path,
    default: Any,
    quality: dict[str, Any] | None = None,
    source_label: str = "",
) -> Any:
    """Read a JSON source and report missing or unreadable files when requested."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if quality is not None:
            quality["source_files_missing"].append(source_label or str(path))
        return default
    except (OSError, UnicodeError, ValueError):
        if quality is not None:
            quality["source_files_invalid"].append(source_label or str(path))
        return default


def _season_key(value: str) -> tuple[int, str]:
    digits = "".join(char for char in value if char.isdigit())
    return (int(digits[:4]) if len(digits) >= 4 else 0, value)


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _percentage(count: int, total: int) -> float | None:
    return round(count * 100 / total, 2) if total else None


def _team_stats(name: str, team_id: str) -> dict[str, Any]:
    return {
        "team_id": team_id,
        "team_name": name,
        "played": 0,
        "goals_for": 0,
        "goals_against": 0,
        "home_played": 0,
        "home_goals_for": 0,
        "home_goals_against": 0,
        "away_played": 0,
        "away_goals_for": 0,
        "away_goals_against": 0,
        "scored_0_count": 0,
        "scored_2plus_count": 0,
        "over_0_5": 0,
        "over_1_5": 0,
        "over_2_5": 0,
        "over_3_5": 0,
        "under_2_5": 0,
        "recent_matches": [],
    }


def _finalize_team(team: dict[str, Any]) -> dict[str, Any]:
    played = team["played"]
    team["recent_matches"] = sorted(
        team.get("recent_matches", []),
        key=lambda row: str(row.get("kickoff_utc") or ""),
        reverse=True,
    )[:10]
    team["average_total_goals"] = (
        round((team["goals_for"] + team["goals_against"]) / played, 2)
        if played else None
    )
    team["scored_0_percentage"] = _percentage(team["scored_0_count"], played)
    team["scored_2plus_percentage"] = _percentage(team["scored_2plus_count"], played)
    team["markets"] = {
        key: {"count": team[key], "played": played, "percentage": _percentage(team[key], played)}
        for key in ("over_0_5", "over_1_5", "over_2_5", "over_3_5", "under_2_5")
    }
    return team


def build_season_goal_stats(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    """Build per-team frequencies from finished matches of each competition's latest season."""
    base = root / "data/processed/matches"
    competitions: list[dict[str, Any]] = []
    quality: dict[str, Any] = {
        "source_files_missing": [],
        "source_files_invalid": [],
        "matches_missing_id": 0,
        "competitions_configured": 0,
        "competitions_with_data": 0,
        "matches_scanned": 0,
        "matches_counted": 0,
        "excluded": {
            "invalid_record": 0,
            "wrong_competition": 0,
            "missing_season": 0,
            "outside_selected_season": 0,
            "not_finished": 0,
            "missing_team_identity": 0,
            "invalid_score": 0,
            "duplicate_match_id": 0,
        },
    }

    config = _read_json(
        root / "config/competitions.json", {}, quality, "config/competitions.json"
    )
    if not isinstance(config, dict) or not isinstance(config.get("competitions"), list):
        if (
            "config/competitions.json" not in quality["source_files_missing"]
            and "config/competitions.json" not in quality["source_files_invalid"]
        ):
            quality["source_files_invalid"].append("config/competitions.json")
        configured = []
    else:
        configured = config["competitions"]
    quality["competitions_configured"] = len(configured)

    for item in configured:
        if not isinstance(item, dict) or not isinstance(item.get("slug"), str):
            continue
        slug = item["slug"]
        source_label = f"data/processed/matches/{slug}.json"
        payload = _read_json(base / f"{slug}.json", [], quality, source_label)
        if not isinstance(payload, list):
            if source_label not in quality["source_files_invalid"]:
                quality["source_files_invalid"].append(source_label)
            payload = []
        records = [row for row in payload if isinstance(row, dict)]
        quality["matches_scanned"] += len(payload)
        if not records:
            continue

        seasons = [
            str(row["season"]).strip()
            for row in records
            if isinstance(row.get("season"), str) and row["season"].strip()
            and row.get("competition_slug") == slug
        ]
        if not seasons:
            continue
        selected_season = max(set(seasons), key=_season_key)
        teams: dict[str, dict[str, Any]] = {}
        seen_ids: set[str] = set()
        counted = 0
        competition_goals = 0
        competition_over_1_5 = 0
        competition_home_goals = 0
        competition_away_goals = 0

        for match in payload:
            if not isinstance(match, dict):
                quality["excluded"]["invalid_record"] += 1
                continue
            if match.get("competition_slug") != slug:
                quality["excluded"]["wrong_competition"] += 1
                continue
            season = match.get("season")
            if not isinstance(season, str) or not season.strip():
                quality["excluded"]["missing_season"] += 1
                continue
            if season.strip() != selected_season:
                quality["excluded"]["outside_selected_season"] += 1
                continue
            if str(match.get("status", "")).strip().lower() not in FINISHED_STATUSES:
                quality["excluded"]["not_finished"] += 1
                continue

            home_id, away_id = match.get("home_team_id"), match.get("away_team_id")
            home_name, away_name = match.get("home_team"), match.get("away_team")
            if not all(isinstance(value, str) and value.strip()
                       for value in (home_id, away_id, home_name, away_name)):
                quality["excluded"]["missing_team_identity"] += 1
                continue
            home_score, away_score = match.get("home_score"), match.get("away_score")
            if not _valid_score(home_score) or not _valid_score(away_score):
                quality["excluded"]["invalid_score"] += 1
                continue

            match_id = match.get("match_id") or match.get("provider_match_id")
            if match_id is None or not str(match_id).strip():
                # The match remains usable, but cannot participate in reliable deduplication.
                quality["matches_missing_id"] += 1
            else:
                match_key = str(match_id)
                if match_key in seen_ids:
                    quality["excluded"]["duplicate_match_id"] += 1
                    continue
                seen_ids.add(match_key)

            home = teams.setdefault(home_id, _team_stats(home_name.strip(), home_id))
            away = teams.setdefault(away_id, _team_stats(away_name.strip(), away_id))
            total_goals = home_score + away_score
            competition_goals += total_goals
            competition_home_goals += home_score
            competition_away_goals += away_score
            if total_goals >= 2:
                competition_over_1_5 += 1
            kickoff = match.get("kickoff_utc") or match.get("date")
            match_ref = str(match_id or match.get("id") or "")
            for team, goals_for, goals_against, venue, opponent_id, opponent_name in (
                (home, home_score, away_score, "home", away_id, away_name.strip()),
                (away, away_score, home_score, "away", home_id, home_name.strip()),
            ):
                team["recent_matches"].append({
                    "match_id": match_ref,
                    "kickoff_utc": kickoff,
                    "opponent_team_id": opponent_id,
                    "opponent": opponent_name,
                    "venue": venue,
                    "goals_for": goals_for,
                    "goals_against": goals_against,
                    "total_goals": total_goals,
                    "over_1_5": total_goals >= 2,
                })
                team["played"] += 1
                team["goals_for"] += goals_for
                team["goals_against"] += goals_against
                team[f"{venue}_played"] += 1
                team[f"{venue}_goals_for"] += goals_for
                team[f"{venue}_goals_against"] += goals_against
                if goals_for == 0:
                    team["scored_0_count"] += 1
                if goals_for >= 2:
                    team["scored_2plus_count"] += 1
                for threshold in THRESHOLDS:
                    if total_goals > threshold:
                        team[f"over_{threshold}_5"] += 1
                if total_goals < 3:
                    team["under_2_5"] += 1
            counted += 1

        if counted:
            quality["competitions_with_data"] += 1
        quality["matches_counted"] += counted
        competitions.append({
            "id": slug,
            "name": str(item.get("name") or slug),
            "country": str(item.get("country") or ""),
            "season": selected_season,
            "matches_counted": counted,
            "baseline": {
                "average_total_goals": round(competition_goals / counted, 4) if counted else None,
                "average_home_goals": round(competition_home_goals / counted, 4) if counted else None,
                "average_away_goals": round(competition_away_goals / counted, 4) if counted else None,
                "over_1_5_percentage": _percentage(competition_over_1_5, counted),
                "matches_counted": counted,
            },
            "teams": [_finalize_team(team) for team in sorted(
                teams.values(), key=lambda row: row["team_name"].casefold()
            )],
        })

    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "provider": "pitchapi_processed_history",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "scope": "same_competition_same_latest_season",
        "markets": ["over_0_5", "over_1_5", "over_2_5", "over_3_5", "under_2_5"],
        "competitions": competitions,
        "quality": quality,
    }


def main() -> None:
    output = ROOT / "data/processed/season-goals.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = build_season_goal_stats()
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{output}: {payload['quality']['competitions_with_data']} compétitions, "
          f"{payload['quality']['matches_counted']} matchs comptabilisés")


if __name__ == "__main__":
    main()


def _pre_match_kickoff(value: Any) -> datetime | None:
    """Parse an ISO kickoff only when it includes an explicit timezone."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _pre_match_valid(match: Any) -> bool:
    if not isinstance(match, dict):
        return False
    status = str(match.get("status", "")).strip().lower()
    has_identity = (
        isinstance(match.get("competition_slug"), str)
        and isinstance(match.get("season"), str)
        and bool(match.get("home_team_id"))
        and bool(match.get("away_team_id"))
        and _pre_match_kickoff(match.get("kickoff_utc")) is not None
    )
    if not has_identity:
        return False
    if status in FINISHED_STATUSES:
        return _valid_score(match.get("home_score")) and _valid_score(match.get("away_score"))
    # Include only explicit upcoming-fixture records as prediction targets.
    # Unknown/other statuses must not silently enter the feature set.
    return status in FIXTURE_STATUSES and status not in FINISHED_STATUSES


def _pre_match_is_result(match: dict[str, Any]) -> bool:
    return (
        str(match.get("status", "")).strip().lower() in FINISHED_STATUSES
        and _valid_score(match.get("home_score"))
        and _valid_score(match.get("away_score"))
    )


def _pre_match_empty_team() -> dict[str, dict[str, Any]]:
    return {
        "home": {"played": 0, "goals_for": 0, "goals_against": 0, "recent": []},
        "away": {"played": 0, "goals_for": 0, "goals_against": 0, "recent": []},
        "overall": {"played": 0, "goals_for": 0, "goals_against": 0, "recent": []},
    }


def _pre_match_means(
    bucket: dict[str, Any], maximum_matches: int | None = None
) -> dict[str, float | int | None]:
    recent = bucket.get("recent", [])
    if maximum_matches is not None:
        recent = recent[-maximum_matches:]
        played = len(recent)
        goals_for = sum(item["goals_for"] for item in recent)
        goals_against = sum(item["goals_against"] for item in recent)
    else:
        played = int(bucket["played"])
        goals_for = bucket["goals_for"]
        goals_against = bucket["goals_against"]
    return {
        "played": played,
        "goals_for_per_match": round(goals_for / played, 4) if played else None,
        "goals_against_per_match": round(goals_against / played, 4) if played else None,
    }


def _pre_match_snapshot(
    team: dict[str, Any], venue: str, competition_venue: dict[str, Any]
) -> dict[str, Any]:
    venue_stats = _pre_match_means(team[venue], maximum_matches=10)
    overall_stats = _pre_match_means(team["overall"], maximum_matches=10)
    competition_stats = _pre_match_means(competition_venue)
    if venue_stats["played"]:
        selected, source = venue_stats, "venue"
    elif overall_stats["played"]:
        selected, source = overall_stats, "overall_fallback"
    elif competition_stats["played"]:
        selected, source = competition_stats, "competition_fallback"
    else:
        selected, source = {
            "played": 0, "goals_for_per_match": None, "goals_against_per_match": None
        }, "unavailable"
    return {
        "venue": venue_stats,
        "recent_matches": [
            {"goals_for": row["goals_for"], "goals_against": row["goals_against"]}
            for row in team[venue].get("recent", [])[-10:]
        ],
        "overall": overall_stats,
        "competition_venue": competition_stats,
        "selected": selected,
        "selected_source": source,
    }


def build_pre_match_features(matches: Any) -> dict[str, Any]:
    """Build leakage-safe features from strictly earlier kickoffs in same competition/season.

    Fixtures sharing an exact kickoff timestamp are snapshotted together, before any
    result from that timestamp is added to team or competition aggregates.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    skipped = 0
    for match in matches:
        if not _pre_match_valid(match):
            skipped += 1
            continue
        groups.setdefault((match["competition_slug"], match["season"]), []).append(match)

    output: dict[str, Any] = {}
    for (competition_slug, season), records in groups.items():
        records.sort(key=lambda row: _pre_match_kickoff(row["kickoff_utc"]))
        teams: dict[str, dict[str, Any]] = {}
        league = {
            "home": {"played": 0, "goals_for": 0, "goals_against": 0},
            "away": {"played": 0, "goals_for": 0, "goals_against": 0},
        }
        cursor = 0
        while cursor < len(records):
            stamp = _pre_match_kickoff(records[cursor]["kickoff_utc"])
            end = cursor
            while end < len(records) and _pre_match_kickoff(records[end]["kickoff_utc"]) == stamp:
                end += 1
            batch = records[cursor:end]

            for match in batch:
                home_id, away_id = str(match["home_team_id"]), str(match["away_team_id"])
                home = teams.get(home_id, _pre_match_empty_team())
                away = teams.get(away_id, _pre_match_empty_team())
                match_id = match.get("match_id") or match.get("provider_match_id")
                if match_id is None or not str(match_id).strip():
                    skipped += 1
                    continue
                key = str(match_id)
                output[key] = {
                    "match_id": key,
                    "competition_slug": competition_slug,
                    "season": season,
                    "kickoff_utc": match["kickoff_utc"],
                    "home_team_id": home_id,
                    "away_team_id": away_id,
                    "home": _pre_match_snapshot(home, "home", league["home"]),
                    "away": _pre_match_snapshot(away, "away", league["away"]),
                    "competition": {
                        "home": _pre_match_means(league["home"]),
                        "away": _pre_match_means(league["away"]),
                    },
                    "history_cutoff_exclusive_utc": match["kickoff_utc"],
                }

            # Apply only completed results after every same-time fixture has been snapshotted.
            # Scheduled fixtures are feature targets, never historical observations.
            for match in batch:
                if not _pre_match_is_result(match):
                    continue
                home_id, away_id = str(match["home_team_id"]), str(match["away_team_id"])
                home = teams.setdefault(home_id, _pre_match_empty_team())
                away = teams.setdefault(away_id, _pre_match_empty_team())
                hs, aws = match["home_score"], match["away_score"]
                for bucket, gf, ga in (
                    (home["home"], hs, aws), (home["overall"], hs, aws),
                    (away["away"], aws, hs), (away["overall"], aws, hs),
                    (league["home"], hs, aws), (league["away"], aws, hs),
                ):
                    bucket["played"] += 1
                    bucket["goals_for"] += gf
                    bucket["goals_against"] += ga
                    if "recent" in bucket:
                        bucket["recent"].append({"goals_for": gf, "goals_against": ga})
                        if len(bucket["recent"]) > 10:
                            bucket["recent"].pop(0)
            cursor = end

    return {
        "schema_version": 1,
        "method": "strictly_prior_same_competition_season",
        "matches": output,
        "quality": {
            "matches_with_features": len(output),
            "matches_skipped": skipped,
            "competition_seasons": len(groups),
            "same_kickoff_batching": True,
        },
    }
