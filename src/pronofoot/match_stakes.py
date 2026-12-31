"""Étiquettes d'enjeu (Titre, Europe, Maintien, Derby).

Information seulement : aucun λ ni aucun pourcentage n'est modifié.

Pour chaque match à venir, la fin de saison est simulée des milliers de fois. On
compare la chance d'atteindre chaque objectif selon que l'équipe gagne ou perd ce
match. Si l'écart atteint ``THRESHOLD``, l'étiquette est affichée.

Les six championnats couverts se jouent en matchs aller-retour : les matchs
restants sont donc toutes les affiches domicile/extérieur pas encore jouées.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from pronofoot.historical_v3 import (
    FINISHED_STATUSES,
    FIXTURE_STATUSES,
    _kickoff,
    _read_rows,
    _season_key,
    _valid_score,
)
from pronofoot.status import ROOT

OUTPUT_NAME = "data/processed/match-stakes.json"
DERBIES_NAME = "config/derbies.json"
THRESHOLD = 0.15
SIMULATIONS = 20000
# Poids (en matchs) de la moyenne du championnat dans la force de chaque équipe.
PRIOR_MATCHES = 10

# Nombre d'équipes, places européennes, places de relégation ou barrage.
# Approximation : les coupes peuvent décaler les places européennes.
LEAGUES = {
    "gb-premier-league": (20, 6, 3),
    "de-bundesliga": (18, 6, 3),
    "es-la-liga": (20, 6, 3),
    "it-serie-a": (20, 6, 3),
    "fr-ligue-1": (18, 6, 3),
    "pt-primeira-liga": (18, 4, 3),
}


def _match_id(row: dict[str, Any]) -> str:
    return str(row.get("match_id") or row.get("provider_match_id") or "").strip()


def _is_finished(row: dict[str, Any]) -> bool:
    return (str(row.get("status") or "").strip().lower() in FINISHED_STATUSES
            and _valid_score(row.get("home_score")) and _valid_score(row.get("away_score")))


def calculate_league_stakes(
    slug: str, finished: list[dict[str, Any]], fixtures: list[dict[str, Any]],
    simulations: int = SIMULATIONS, seed: int = 1,
) -> dict[str, list[dict[str, Any]]] | None:
    """Enjeux par match pour un championnat et une saison.

    Renvoie ``None`` si le calendrier ne permet pas une simulation fiable.
    """
    size, europe, relegation = LEAGUES[slug]
    teams = sorted({str(r[f"{side}_team_id"]) for r in finished + fixtures
                    for side in ("home", "away")})
    if len(teams) != size:
        return None
    index = {team: i for i, team in enumerate(teams)}
    pair = lambda r: (index[str(r["home_team_id"])], index[str(r["away_team_id"])])

    played = [pair(r) for r in finished]
    if not played or len(set(played)) != len(played):
        return None
    done = set(played)
    remaining = [(h, a) for h in range(size) for a in range(size) if h != a and (h, a) not in done]
    position = {match: j for j, match in enumerate(remaining)}

    points, scored, conceded, count = (np.zeros(size) for _ in range(4))
    for (h, a), row in zip(played, finished):
        hs, away = row["home_score"], row["away_score"]
        points[h] += 3 if hs > away else 1 if hs == away else 0
        points[a] += 3 if away > hs else 1 if hs == away else 0
        scored[h] += hs
        conceded[h] += away
        scored[a] += away
        conceded[a] += hs
        count[h] += 1
        count[a] += 1

    total = len(finished)
    mean_home = (sum(r["home_score"] for r in finished) + 20 * 1.5) / (total + 20)
    mean_away = (sum(r["away_score"] for r in finished) + 20 * 1.2) / (total + 20)
    mean = (mean_home + mean_away) / 2

    # La force réelle des équipes est incertaine : une valeur tirée par saison simulée.
    rng = np.random.default_rng(seed)
    scale = 1 / ((count + PRIOR_MATCHES) * mean)
    attack = rng.gamma(scored + PRIOR_MATCHES * mean, scale, (simulations, size))
    defence = rng.gamma(conceded + PRIOR_MATCHES * mean, scale, (simulations, size))
    home = np.array([h for h, _ in remaining])
    away = np.array([a for _, a in remaining])
    goals_home = rng.poisson(mean_home * attack[:, home] * defence[:, away]).astype(np.int16)
    goals_away = rng.poisson(mean_away * attack[:, away] * defence[:, home]).astype(np.int16)

    table_points = np.tile(points, (simulations, 1))
    table_diff = np.tile(scored - conceded, (simulations, 1))
    table_scored = np.tile(scored, (simulations, 1))
    for j, (h, a) in enumerate(remaining):
        x, y = goals_home[:, j].astype(float), goals_away[:, j].astype(float)
        table_points[:, h] += 3 * (x > y) + (x == y)
        table_points[:, a] += 3 * (y > x) + (x == y)
        table_diff[:, h] += x - y
        table_diff[:, a] += y - x
        table_scored[:, h] += x
        table_scored[:, a] += y
    # Classement : points, différence de buts, buts marqués, puis tirage au sort.
    key = (table_points * 1e8 + (table_diff + 1000) * 1e4 + table_scored
           + rng.random((simulations, size)))

    objectives = {"titre": lambda rank: rank < 1,
                  "europe": lambda rank: rank < europe,
                  "maintien": lambda rank: rank < size - relegation}

    result: dict[str, list[dict[str, Any]]] = {}
    for fixture in fixtures:
        h, a = pair(fixture)
        j = position.get((h, a))
        if j is None:
            continue
        x, y = goals_home[:, j].astype(float), goals_away[:, j].astype(float)
        stakes = []
        for side, me, other, mine, theirs in (("home", h, a, x, y), ("away", a, h, y, x)):
            chances: dict[str, dict[str, float]] = {}
            for outcome, (g1, g2) in (("win", (1, 0)), ("loss", (0, 1))):
                # On impose le résultat de ce match ; le reste de la saison ne change pas.
                forced = {}
                for team, new_for, new_against, old_for, old_against in (
                    (me, g1, g2, mine, theirs), (other, g2, g1, theirs, mine)
                ):
                    old_points = 3 * (old_for > old_against) + (old_for == old_against)
                    forced[team] = (
                        key[:, team]
                        + ((3 if new_for > new_against else 0) - old_points) * 1e8
                        + ((new_for - new_against) - (old_for - old_against)) * 1e4
                        + (new_for - old_for)
                    )
                own = forced[me]
                rank = ((key > own[:, None]).sum(axis=1)
                        - (key[:, me] > own) - (key[:, other] > own)
                        + (forced[other] > own))
                chances[outcome] = {name: float(reached(rank).mean())
                                    for name, reached in objectives.items()}
            for name in objectives:
                swing = chances["win"][name] - chances["loss"][name]
                if swing >= THRESHOLD:
                    stakes.append({
                        "objective": name, "side": side,
                        "team": fixture.get(f"{side}_team"),
                        "chance_if_win": round(chances["win"][name], 3),
                        "chance_if_loss": round(chances["loss"][name], 3),
                        "swing": round(swing, 3),
                    })
        result[_match_id(fixture)] = stakes
    return result


def _derbies(root: Path) -> dict[str, set[frozenset[str]]]:
    payload = json.loads((root / DERBIES_NAME).read_text(encoding="utf-8"))
    return {slug: {frozenset(clubs) for clubs in payload.get(slug, [])} for slug in LEAGUES}


def build_stakes(root: Path = ROOT, generated_at: datetime | None = None) -> dict[str, Any]:
    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    derbies = _derbies(root)
    matches: dict[str, Any] = {}
    unavailable: list[str] = []

    for slug in LEAGUES:
        history = _read_rows(root / "data/processed/matches" / f"{slug}.json")
        future = _read_rows(root / "data/processed/matches_future" / f"{slug}.json")
        seasons = {str(r.get("season") or "").strip() for r in history + future} - {""}
        if not seasons:
            continue
        season = max(seasons, key=_season_key)
        this_season = lambda r: str(r.get("season") or "").strip() == season
        finished = {_match_id(r): r for r in history if this_season(r) and _is_finished(r)}
        fixtures = []
        for row in future:
            kickoff = _kickoff(row.get("kickoff_utc"))
            if (
                this_season(row) and _match_id(row) and _match_id(row) not in finished
                and str(row.get("status") or "").strip().lower() in FIXTURE_STATUSES
                and kickoff is not None and kickoff.astimezone(UTC) > current
            ):
                fixtures.append(row)
        if not fixtures:
            continue

        stakes = calculate_league_stakes(slug, list(finished.values()), fixtures)
        if stakes is None:
            unavailable.append(slug)
        for fixture in fixtures:
            match_id = _match_id(fixture)
            derby = frozenset((fixture.get("home_team"), fixture.get("away_team"))) in derbies[slug]
            entries = (stakes or {}).get(match_id, [])
            if derby or entries:
                matches[match_id] = {
                    "competition_slug": slug,
                    "home_team": fixture.get("home_team"),
                    "away_team": fixture.get("away_team"),
                    "kickoff_utc": fixture.get("kickoff_utc"),
                    "derby": derby,
                    "stakes": entries,
                }

    return {
        "schema_version": 1,
        "information_only": True,
        "threshold": THRESHOLD,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "competitions": sorted(LEAGUES),
        "unavailable_competitions": unavailable,
        "matches": matches,
    }


def main() -> None:
    payload = build_stakes()
    output = ROOT / OUTPUT_NAME
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Enjeux : {len(payload['matches'])} matchs étiquetés.")
    if payload["unavailable_competitions"]:
        print("Simulation impossible :", ", ".join(payload["unavailable_competitions"]))


if __name__ == "__main__":
    main()
