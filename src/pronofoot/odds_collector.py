"""Collecte les marchés Unibet des matchs PitchAPI dans les prochaines 48 heures."""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .odds_api import OddsAPIClient, OddsAPIError

# Le module est installé dans site-packages par le workflow : __file__ ne pointe
# alors plus vers le checkout. Le workflow fournit explicitement ce chemin.
ROOT = Path(os.getenv("PRONOFOOT_PROJECT_ROOT") or Path.cwd()).resolve()
FUTURE_DIR = ROOT / "data" / "processed" / "matches_future"
RAW_DIR = ROOT / "data" / "raw" / "odds-api"
PROCESSED_DIR = ROOT / "data" / "processed" / "odds" / "unibet"
BOOKMAKER = "Unibet"
HORIZON = timedelta(hours=48)
MATCH_TOLERANCE_SECONDS = 600
MAX_REQUESTS_DEFAULT = 20
EVENTS_LIMIT = 5000

LEAGUE_ALIASES = {
    "gb-premier-league": ["england premier league", "premier league", "english premier league"],
    "de-bundesliga": ["germany bundesliga", "bundesliga", "german bundesliga"],
    "es-la-liga": ["spain laliga", "spain la liga", "la liga"],
    "it-serie-a": ["italy serie a", "serie a", "italian serie a"],
    "fr-ligue-1": ["france ligue 1", "france-ligue-1", "ligue 1", "french ligue 1"],
    "fr-ligue-2": ["france ligue 2", "ligue 2", "french ligue 2"],
    "be-first-division-a": ["belgium first division a", "belgian pro league", "jupiler pro league", "first division a", "pro league"],
    "pt-primeira-liga": ["portugal liga portugal", "primeira liga", "liga portugal"],
    "us-mls": ["usa mls", "united states mls", "major league soccer"],
    "jp-j1-league": ["japan j1 league", "j1 league", "j. league", "japan j league", "j league"],
    "uefa-champions-league": ["international clubs uefa champions league", "uefa champions league", "champions league"],
    "uefa-europa-league": ["international clubs uefa europa league", "uefa europa league", "europa league"],
}
CLUB_LABELS = {
    "ac", "afc", "as", "calcio", "cd", "cf", "cp", "fc", "fco", "fk", "fsv",
    "gnk", "hsc", "kks", "kvc", "kv", "ogc", "osc", "pfc", "rc", "rsc", "sad",
    "sc", "sk", "sl", "ssc", "sv", "tsg", "ud", "usl",
}
TEAM_ALIASES = {
    "athletic bilbao": "athletic club", "inter milano": "inter",
    "bayern munich": "bayern munich", "juventus turin": "juventus",
    "olympique marseille": "marseille", "stade rennais": "rennes",
    "olympique lyon": "lyon", "olympique lyonnais": "lyon",
    "rc strasbourg alsace": "strasbourg", "strasbourg alsace": "strasbourg",
    "ogc nice": "nice", "stade brest 29": "brest", "aj auxerre": "auxerre",
    "angers sco": "angers", "sevilla fc": "sevilla", "sl benfica": "benfica",
    "benfica lisbon": "benfica", "sporting cp": "sporting",
    # Variantes constatées dans les événements Odds-API.io du 2026-11-02.
    "ca osasuna": "osasuna", "stade reims": "reims",
    "sochaux montbeliard": "sochaux", "nancy lorraine": "nancy",
    "acf fiorentina": "fiorentina", "atalanta bc": "atalanta",
    "gil vicente barcelos": "gil vicente",
    "galatasaray istanbul": "galatasaray", "lask linz": "lask",
    "feyenoord rotterdam": "feyenoord",
    # Odds-API.io écrit Bodoe là où PitchAPI utilise Bodø.
    "bodoe glimt": "bodo glimt",
    # Variantes Odds-API.io vérifiées dans le flux brut du 2026-11-03.
    "fenerbahce istanbul": "fenerbahce",
    "borussia dortmund": "dortmund",
    "real betis seville": "real betis",
    "racing club lens": "lens",
    "como 1907": "como",
    "yellow red mechelen": "mechelen",
    "sabah masazir": "sabah",
    "olympiacos piraeus": "olympiacos",
    # Variantes vérifiées dans la collecte du 2026-11-03 à 18:47 UTC.
    "lillestroem": "lillestrom",
    "ferencvarosi budapest": "ferencvaros",
    "real sociedad san sebastian": "real sociedad",
    # Variantes vérifiées dans la collecte Unibet du 2026-11-03 à 20:16 UTC.
    # L'apostrophe inversée de Be`er est séparée en deux tokens par normalize_name.
    "hapoel be er sheva": "hapoel beer sheva",
    "celtic glasgow": "celtic",
    "besiktas istanbul": "besiktas",
    "scu torreense": "torreense",
    # Variantes vérifiées dans la collecte Unibet du 2026-11-06.
    "royal charleroi": "sporting charleroi",
    "oud heverlee leuven": "oh leuven",
    "07 elversberg": "elversberg",
    "mainz 05": "mainz",
    "paderborn 07": "paderborn",
    "espanyol barcelona": "espanyol",
    "rc deportivo a coruna": "deportivo a coruna",
    "estac troyes": "troyes",
    "grenoble foot": "grenoble",
    "us boulogne": "boulogne",
    "ea guingamp": "guingamp",
    "clermont foot 63": "clermont foot",
    "rodez aveyron football": "rodez",
    "stade lavallois mfc": "laval",
    "us lecce": "lecce",
    "lazio rome": "lazio",
    "casa pia lisbon": "casa pia",
    "red bull new york": "new york red bulls",
    "los angeles galaxy": "la galaxy",
    # Variantes vérifiées dans le flux Odds-API.io du 2026-11-07.
    "kaa gent": "gent",
    "krc genk": "genk",
    "saint truidense vv": "saint truiden",
    "1 cologne": "1 koln",
    "genoa cfc": "genoa",
    "estoril praia": "estoril",
    "maritimo madeira": "maritimo",
    "santa clara azores": "santa clara",
}


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("ø", "o").replace("ł", "l").replace("ß", "ss")
    text = text.replace("æ", "ae").replace("œ", "oe").replace("’", "'").replace("'", "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    tokens = re.sub(r"[^a-z0-9]+", " ", text).split()
    tokens = ["saint" if token == "st" else token for token in tokens]
    tokens = [token for token in tokens if token not in CLUB_LABELS and token not in {"da", "de", "the"}]
    normalized = " ".join(tokens)
    return TEAM_ALIASES.get(normalized, normalized).replace("munchen", "munich")


def competition_for_event(event: dict[str, Any]) -> str | None:
    league = event.get("league")
    if not isinstance(league, dict):
        return None
    values = [normalize_name(league.get("name")), normalize_name(league.get("slug"))]
    exact = [
        slug for slug, aliases in LEAGUE_ALIASES.items()
        if any(normalize_name(alias) in values for alias in aliases)
    ]
    if len(exact) == 1:
        return exact[0]
    # Pas de rapprochement par sous-chaîne : éviter de confondre, par exemple,
    # deux championnats dont le nom contient simplement "Premier League".
    return None


def extract_items(payload: Any, key: str) -> list[dict[str, Any]]:
    value = payload
    if isinstance(value, dict) and "data" in value:
        value = value["data"]
    if isinstance(value, dict):
        value = value.get(key)
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value
    raise ValueError(f"Réponse Odds-API.io inattendue : liste {key} absente.")


def load_pitch_fixtures(now: datetime, deadline: datetime, paths: list[Path] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fixtures: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for path in (paths if paths is not None else sorted(FUTURE_DIR.glob("*.json"))):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("le fichier doit contenir une liste")
            for record in records:
                if not isinstance(record, dict):
                    continue
                kickoff = parse_datetime(record.get("kickoff_utc"))
                if (
                    record.get("match_category") != "future"
                    or kickoff is None or not now <= kickoff <= deadline
                    or not record.get("provider_match_id")
                    or not record.get("home_team") or not record.get("away_team")
                ):
                    continue
                fixtures.append({
                    "competition_slug": str(record.get("competition_slug") or path.stem),
                    "pitchapi_match_id": str(record["provider_match_id"]),
                    "home_team": str(record["home_team"]),
                    "away_team": str(record["away_team"]),
                    "kickoff": kickoff,
                })
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            errors.append({"stage": "local_fixtures", "file": str(path.relative_to(ROOT)), "error": str(exc)})
    return fixtures, errors


def match_events(fixtures: list[dict[str, Any]], events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    odds_fixtures: list[dict[str, Any]] = []
    for event in events:
        kickoff = parse_datetime(event.get("date"))
        competition_slug = competition_for_event(event)
        if (
            not event.get("id") or not event.get("home") or not event.get("away")
            or kickoff is None or competition_slug is None
        ):
            continue
        odds_fixtures.append({
            "event": event, "id": str(event["id"]), "competition_slug": competition_slug,
            "home": str(event["home"]), "away": str(event["away"]), "kickoff": kickoff,
        })

    candidates: dict[str, list[tuple[dict[str, Any], int]]] = {}
    diagnostics: dict[str, dict[str, int]] = {}
    reverse: dict[str, list[str]] = {}
    for fixture in fixtures:
        found: list[tuple[dict[str, Any], int]] = []
        same_competition = [
            odds for odds in odds_fixtures
            if odds["competition_slug"] == fixture["competition_slug"]
        ]
        same_teams = [
            odds for odds in same_competition
            if normalize_name(odds["home"]) == normalize_name(fixture["home_team"])
            and normalize_name(odds["away"]) == normalize_name(fixture["away_team"])
        ]
        within_tolerance = 0
        same_competition_time = 0
        for odds in same_competition:
            delta = abs(int((odds["kickoff"] - fixture["kickoff"]).total_seconds()))
            if delta <= MATCH_TOLERANCE_SECONDS:
                same_competition_time += 1
        for odds in same_teams:
            delta = abs(int((odds["kickoff"] - fixture["kickoff"]).total_seconds()))
            if delta <= MATCH_TOLERANCE_SECONDS:
                found.append((odds, delta))
                within_tolerance += 1
                reverse.setdefault(odds["id"], []).append(fixture["pitchapi_match_id"])
        diagnostics[fixture["pitchapi_match_id"]] = {
            "same_competition_candidates": len(same_competition),
            "same_competition_time_candidates": same_competition_time,
            "same_team_candidates": len(same_teams),
            "within_time_tolerance_candidates": within_tolerance,
        }
        candidates[fixture["pitchapi_match_id"]] = found

    matched: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    for fixture in fixtures:
        found = candidates[fixture["pitchapi_match_id"]]
        unique = len(found) == 1 and len(reverse.get(found[0][0]["id"], [])) == 1
        if unique:
            odds, delta = found[0]
            matched.append({
                **fixture, "odds_api_event_id": odds["id"],
                "odds_event": odds["event"], "kickoff_delta_seconds": delta,
            })
        else:
            diagnostic = diagnostics[fixture["pitchapi_match_id"]]
            if found:
                reason = "ambiguous_candidates"
            elif diagnostic["same_competition_candidates"] == 0:
                # Les événements du flux ont déjà été filtrés par compétition.
                # Si aucun événement n'a été reçu dans cette compétition, le
                # constat est celui d'un événement absent du flux, sauf si le
                # slug demandé n'est lui-même pas connu dans notre référentiel.
                reason = (
                    "event_not_found_in_provider_feed"
                    if fixture["competition_slug"] in LEAGUE_ALIASES
                    else "competition_not_found"
                )
            elif diagnostic["same_team_candidates"] == 0 and diagnostic["same_competition_time_candidates"] == 0:
                reason = "event_not_found_in_provider_feed"
            elif diagnostic["same_team_candidates"] == 0:
                reason = "team_names_mismatch"
            else:
                reason = "kickoff_outside_tolerance"
            classification = (
                "absent_from_odds_api_feed"
                if reason in {"competition_not_found", "event_not_found_in_provider_feed"}
                else "unmatched"
            )
            exclusions.append({
                "pitchapi_match_id": fixture["pitchapi_match_id"],
                "competition_slug": fixture["competition_slug"],
                "home_team": fixture["home_team"], "away_team": fixture["away_team"],
                "kickoff_utc": fixture["kickoff"].isoformat(),
                "decision": "unmatched" if not found else "ambiguous",
                "classification": classification,
                "diagnostic_reason": reason,
                **diagnostic,
                "candidate_count": len(found),
            })
    return matched, exclusions


def market_line_count(markets: Any) -> int:
    if not isinstance(markets, list):
        return 0
    return sum(len(market.get("odds", [])) for market in markets if isinstance(market, dict) and isinstance(market.get("odds"), list))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_collection(now: datetime | None = None, client: OddsAPIClient | None = None,
                   max_requests: int | None = None) -> dict[str, Any]:
    generated = (now or datetime.now(UTC)).astimezone(UTC)
    deadline = generated + HORIZON
    request_cap = max_requests if max_requests is not None else int(os.getenv("ODDS_MAX_REQUESTS_PER_RUN", str(MAX_REQUESTS_DEFAULT)))
    if request_cap < 1:
        raise ValueError("ODDS_MAX_REQUESTS_PER_RUN doit être supérieur ou égal à 1.")
    client = client or OddsAPIClient()
    stamp = generated.strftime("%H%M%SZ")
    day = generated.strftime("%Y-%m-%d")
    raw_responses: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    headers_seen: list[dict[str, str]] = []
    rate_limited = False

    future_files = sorted(FUTURE_DIR.glob("*.json")) if FUTURE_DIR.is_dir() else []
    fixtures, local_errors = load_pitch_fixtures(generated, deadline, paths=future_files)
    errors.extend(local_errors)
    event_params = {
        "sport": "football", "status": "pending", "bookmaker": BOOKMAKER,
        "from": generated.isoformat().replace("+00:00", "Z"),
        "to": deadline.isoformat().replace("+00:00", "Z"), "limit": str(EVENTS_LIMIT),
    }
    events: list[dict[str, Any]] = []
    requests_attempted = 0
    # Ne pas consommer de quota Odds-API.io si PitchAPI ne fournit aucun
    # match éligible dans la fenêtre. Le rapport NO_FIXTURES reste versionné.
    if fixtures:
        try:
            payload, headers = client.get_json("/events", event_params)
            requests_attempted += 1
            headers_seen.append(headers)
            raw_responses.append({"endpoint": "/events", "params": event_params, "response": payload, "rate_limit_headers": headers})
            events = extract_items(payload, "events")
            if len(events) >= EVENTS_LIMIT:
                errors.append({"stage": "events", "error": "La réponse atteint la limite de 5000 événements ; couverture potentiellement tronquée."})
        except OddsAPIError as exc:
            requests_attempted += 1
            errors.append({"stage": "events", "error": str(exc), "http_status": exc.status_code, "retry_after": exc.retry_after})
            rate_limited = exc.status_code == 429
        except ValueError as exc:
            errors.append({"stage": "events", "error": str(exc)})

    # Le filtre date de l'API est doublé par un contrôle local strict.
    bounded_events = []
    for event in events:
        kickoff = parse_datetime(event.get("date"))
        if kickoff is not None and generated <= kickoff <= deadline:
            bounded_events.append(event)
    matched, exclusions = match_events(fixtures, bounded_events)
    odds_by_id: dict[str, dict[str, Any]] = {}
    for item in matched:
        odds_by_id[item["odds_api_event_id"]] = item

    remaining = max(0, request_cap - requests_attempted)
    batches = [
        list(odds_by_id.keys())[index:index + 10]
        for index in range(0, len(odds_by_id), 10)
    ]
    selected_batches = batches[:remaining]
    skipped_ids = [event_id for batch in batches[remaining:] for event_id in batch]
    returned_events: dict[str, dict[str, Any]] = {}
    raw_batch_files: list[str] = []
    batch_file_by_event: dict[str, str] = {}

    for index, batch in enumerate(selected_batches, start=1):
        params = {"eventIds": ",".join(batch), "bookmakers": BOOKMAKER}
        try:
            payload, headers = client.get_json("/odds/multi", params)
            requests_attempted += 1
            headers_seen.append(headers)
            raw_name = f"odds-multi-{index:03d}-{stamp}.json"
            batch_file_path = f"data/raw/odds-api/{day}/{raw_name}"
            raw_batch_files.append(batch_file_path)
            raw_responses.append({
                "endpoint": "/odds/multi", "params": params,
                "response": payload, "rate_limit_headers": headers,
            })
            for event in extract_items(payload, "events"):
                if event.get("id") is not None:
                    event_id = str(event["id"])
                    returned_events[event_id] = event
                    batch_file_by_event[event_id] = batch_file_path
        except OddsAPIError as exc:
            requests_attempted += 1
            errors.append({"stage": "odds_multi", "event_ids": batch, "error": str(exc), "http_status": exc.status_code, "retry_after": exc.retry_after})
            if exc.status_code == 429:
                rate_limited = True
                break
        except ValueError as exc:
            errors.append({"stage": "odds_multi", "event_ids": batch, "error": str(exc)})

    normalized_events = []
    for event_id, match in odds_by_id.items():
        odds_event = returned_events.get(event_id)
        bookmaker_data = odds_event.get("bookmakers") if isinstance(odds_event, dict) else None
        markets = bookmaker_data.get(BOOKMAKER) if isinstance(bookmaker_data, dict) else None
        if not isinstance(markets, list):
            markets = []
            status = "not_returned" if odds_event is None else "no_unibet_markets"
        else:
            status = "available" if markets else "no_unibet_markets"
        normalized_events.append({
            "pitchapi_match_id": match["pitchapi_match_id"],
            "competition_slug": match["competition_slug"],
            "home_team": match["home_team"], "away_team": match["away_team"],
            "kickoff_utc": match["kickoff"].isoformat(),
            "odds_api_event_id": event_id,
            "odds_api_home": match["odds_event"].get("home"),
            "odds_api_away": match["odds_event"].get("away"),
            "odds_api_kickoff_utc": match["odds_event"].get("date"),
            "kickoff_delta_seconds": match["kickoff_delta_seconds"],
            "bookmaker": BOOKMAKER, "odds_status": status,
            # Conserver le tableau fournisseur entier : noms, lignes, sélections,
            # prix, updatedAt et champs supplémentaires ne sont pas transformés.
            "markets": markets,
            "market_count": len(markets),
            "price_line_count": market_line_count(markets),
            "raw_response_file": batch_file_by_event.get(event_id),
        })

    skipped = [
        {"odds_api_event_id": event_id, "decision": "skipped_request_budget"}
        for event_id in skipped_ids
    ]
    fixtures_by_competition: dict[str, int] = {}
    for fixture in fixtures:
        slug = fixture["competition_slug"]
        fixtures_by_competition[slug] = fixtures_by_competition.get(slug, 0) + 1
    summary = {
        "project_root": str(ROOT),
        "future_data_directory": str(FUTURE_DIR),
        "future_files_found": len(future_files),
        "future_files": [path.name for path in future_files],
        "future_files_with_errors": len(local_errors),
        "fixtures_by_competition": fixtures_by_competition,
        "pitchapi_fixtures_in_window": len(fixtures),
        "odds_api_events_in_window": len(bounded_events),
        "uniquely_matched_events": len(matched),
        "unmatched_or_ambiguous_fixtures": len(exclusions),
        "fixtures_not_matched": sum(item["classification"] == "unmatched" for item in exclusions),
        "fixtures_absent_from_odds_api_feed": sum(
            item["classification"] == "absent_from_odds_api_feed" for item in exclusions
        ),
        "events_with_unibet_markets": sum(item["odds_status"] == "available" for item in normalized_events),
        "events_without_unibet_markets": sum(item["odds_status"] == "no_unibet_markets" for item in normalized_events),
        "events_not_returned_by_multi": sum(item["odds_status"] == "not_returned" for item in normalized_events),
        "market_count": sum(item["market_count"] for item in normalized_events),
        "price_line_count": sum(item["price_line_count"] for item in normalized_events),
        "requests_attempted": requests_attempted,
        "request_budget": request_cap,
        "events_skipped_request_budget": len(skipped),
        "rate_limit_reached": rate_limited,
        "bookmaker_requested": BOOKMAKER,
    }
    if not fixtures:
        status = "NO_FIXTURES"
    elif rate_limited:
        status = "PARTIAL_RATE_LIMITED"
    elif errors or skipped:
        status = "PARTIAL"
    else:
        status = "COMPLETE"

    raw_paths = []
    for index, raw in enumerate(raw_responses):
        filename = f"odds-events-{stamp}.json" if raw["endpoint"] == "/events" else f"odds-multi-{index:03d}-{stamp}.json"
        path = RAW_DIR / day / filename
        write_json(path, {
            "provider": "Odds-API.io", "collected_at_utc": generated.isoformat(),
            "endpoint": raw["endpoint"], "params": raw["params"],
            "rate_limit_headers": raw["rate_limit_headers"], "response": raw["response"],
        })
        raw_paths.append(str(path.relative_to(ROOT)))

    snapshot = {
        "provider": "Odds-API.io", "bookmaker": BOOKMAKER,
        "generated_at_utc": generated.isoformat(),
        "window_start_utc": generated.isoformat(), "window_end_utc": deadline.isoformat(),
        "window_hours": 48, "status": status,
        "summary": summary, "events": normalized_events,
        # Keep the legacy combined list; expose the two causes separately too.
        "unmatched_fixtures": exclusions,
        "matchmaking_failures": [
            item for item in exclusions if item["classification"] == "unmatched"
        ],
        "fixtures_absent_from_odds_api_feed": [
            item for item in exclusions if item["classification"] == "absent_from_odds_api_feed"
        ],
        "request_budget_skips": skipped,
        "errors": errors, "rate_limit_headers": headers_seen,
        "raw_response_files": raw_paths,
        "note": "Les marchés et lignes sont conservés tels que renvoyés par Unibet via Odds-API.io. Une absence d’événement ou de marché dans le flux est une information de couverture, pas une erreur de collecte. Aucun prix historique n'est substitué.",
    }
    processed_path = PROCESSED_DIR / day / f"snapshot-{stamp}.json"
    report_path = PROCESSED_DIR / day / f"collection-report-{stamp}.json"
    write_json(processed_path, snapshot)
    write_json(report_path, {
        "provider": "Odds-API.io", "generated_at_utc": generated.isoformat(),
        "status": status, "summary": summary, "errors": errors,
        "raw_response_files": raw_paths, "snapshot_file": str(processed_path.relative_to(ROOT)),
    })
    return snapshot


def main() -> int:
    try:
        report = run_collection()
    except Exception as exc:
        generated = datetime.now(UTC)
        stamp = generated.strftime("%H%M%SZ")
        day = generated.strftime("%Y-%m-%d")
        report_path = PROCESSED_DIR / day / f"collection-report-{stamp}.json"
        write_json(report_path, {
            "provider": "Odds-API.io",
            "generated_at_utc": generated.isoformat(),
            "status": "FAILED",
            "summary": {"requests_attempted": 0, "request_budget": int(os.getenv("ODDS_MAX_REQUESTS_PER_RUN", str(MAX_REQUESTS_DEFAULT)))},
            "errors": [{"stage": "collection", "error": str(exc)}],
            "raw_response_files": [],
            "snapshot_file": None,
        })
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"status": report["status"], **report["summary"]}, ensure_ascii=False, indent=2))
    return 1 if report["status"] in {"NO_FIXTURES", "PARTIAL_RATE_LIMITED"} or report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
