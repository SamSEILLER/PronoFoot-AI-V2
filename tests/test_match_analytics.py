import json

from pronofoot.match_analytics import collect_recent_match_analytics, _standings_positions_before, write_match_analytics_partitions


class FakeClient:
    def __init__(self):
        self.stats_calls = []
        self.shots_calls = []

    def get_match_stats(self, match_id):
        self.stats_calls.append(match_id)
        return {"data": {"match_id": match_id, "periods": []}}

    def get_match_shots(self, match_id):
        self.shots_calls.append(match_id)
        return {"data": {"match_id": match_id, "periods": []}}


def test_collects_unique_recent_matches_for_upcoming_teams(tmp_path):
    past_root = tmp_path / "past"
    future_root = tmp_path / "future"
    past_root.mkdir()
    future_root.mkdir()
    slug = "fr-ligue-1"

    past = [
        {
            "provider_match_id": f"m_{i:06d}",
            "season": "2026/2027",
            "status": "finished",
            "kickoff_utc": f"2026-08-{i:02d}T18:00:00Z",
            "home_team": "Team A",
            "home_team_id": "t_AAAAAA",
            "away_team": "Team B",
            "away_team_id": "t_BBBBBB",
        }
        for i in range(1, 7)
    ]
    (past_root / f"{slug}.json").write_text(json.dumps(past), encoding="utf-8")
    (future_root / f"{slug}.json").write_text(json.dumps([{
        "season": "2026/2027",
        "home_team_id": "t_AAAAAA",
        "home_team": "Team A",
        "away_team_id": "t_BBBBBB",
        "away_team": "Team B",
    }]), encoding="utf-8")

    client = FakeClient()
    output = tmp_path / "match-analytics.json"
    result = collect_recent_match_analytics(
        client,
        [{"slug": slug, "name": "Ligue 1"}],
        matches_root=past_root,
        future_root=future_root,
        output_path=output,
        matches_per_team=2,
    )

    assert set(client.stats_calls) == {"m_000005", "m_000006"}
    assert client.stats_calls == client.shots_calls
    assert result["summary"] == {
        "matches_selected": 2,
        "stats_available": 2,
        "shots_available": 2,
    }
    saved = json.loads(output.read_text(encoding="utf-8"))
    team_a = next(team for team in saved["competitions"][0]["teams"] if team["team_id"] == "t_AAAAAA")
    assert team_a["recent_match_ids"] == ["m_000006", "m_000005"]


def test_analytics_unavailable_is_recorded_without_aborting(tmp_path):
    class UnavailableClient(FakeClient):
        def get_match_stats(self, match_id):
            raise RuntimeError("ANALYTICS_UNAVAILABLE")

    past_root = tmp_path / "past"
    future_root = tmp_path / "future"
    past_root.mkdir()
    future_root.mkdir()
    match = {
        "provider_match_id": "m_ABC123", "season": "2026/2027",
        "status": "finished", "kickoff_utc": "2026-08-01T18:00:00Z",
        "home_team": "A", "home_team_id": "t_AAAAAA",
        "away_team": "B", "away_team_id": "t_BBBBBB",
    }
    (past_root / "league.json").write_text(json.dumps([match]), encoding="utf-8")
    (future_root / "league.json").write_text(json.dumps([{
        "season": "2026/2027", "home_team_id": "t_AAAAAA",
        "away_team_id": "t_BBBBBB",
    }]), encoding="utf-8")

    result = collect_recent_match_analytics(
        UnavailableClient(), [{"slug": "league", "name": "League"}],
        matches_root=past_root, future_root=future_root,
        output_path=tmp_path / "out.json", matches_per_team=1,
    )

    stored = result["competitions"][0]["matches"][0]
    assert stored["stats_status"] == "unavailable"
    assert stored["stats_status_reason"] == "ANALYTICS_UNAVAILABLE"
    assert stored["shots_status"] == "available"


def test_historical_positions_use_only_matches_before_target_kickoff():
    history = [
        {
            "season": "2026/2027", "status": "finished",
            "kickoff_utc": "2026-08-01T18:00:00Z",
            "home_team": "A", "home_team_id": "A",
            "away_team": "C", "away_team_id": "C",
            "home_score": 2, "away_score": 0,
        },
        {
            "season": "2026/2027", "status": "finished",
            "kickoff_utc": "2026-08-02T18:00:00Z",
            "home_team": "D", "home_team_id": "D",
            "away_team": "B", "away_team_id": "B",
            "home_score": 1, "away_score": 0,
        },
        {
            "season": "2026/2027", "status": "finished",
            "kickoff_utc": "2026-08-03T18:00:00Z",
            "home_team": "C", "home_team_id": "C",
            "away_team": "B", "away_team_id": "B",
            "home_score": 1, "away_score": 0,
        },
        {
            "season": "2026/2027", "status": "finished",
            "kickoff_utc": "2026-08-04T18:00:00Z",
            "home_team": "A", "home_team_id": "A",
            "away_team": "D", "away_team_id": "D",
            "home_score": 1, "away_score": 0,
        },
        # Ce résultat postérieur ne doit pas influencer le classement avant la cible.
        {
            "season": "2026/2027", "status": "finished",
            "kickoff_utc": "2026-08-06T18:00:00Z",
            "home_team": "B", "home_team_id": "B",
            "away_team": "A", "away_team_id": "A",
            "home_score": 5, "away_score": 0,
        },
    ]
    target = {
        "season": "2026/2027",
        "kickoff_utc": "2026-08-05T18:00:00Z",
        "home_team_id": "A",
        "away_team_id": "B",
    }

    assert _standings_positions_before(target, history) == (1, 4)


def test_partition_writer_chunks_matches_and_builds_manifest(tmp_path):
    matches = [
        {"match_id": f"m_{i:03d}", "season": "2026/2027", "home_team_id": "A", "away_team_id": "B"}
        for i in range(51)
    ]
    analytics = {
        "provider": "pitchapi",
        "generated_at_utc": "2026-12-01T00:00:00Z",
        "competitions": [{
            "id": "fr-ligue-1",
            "name": "Ligue 1",
            "teams": [
                {"team_id": "A", "team_name": "Team A", "recent_match_ids": [m["match_id"] for m in matches]},
                {"team_id": "B", "team_name": "Team B", "recent_match_ids": [m["match_id"] for m in matches]},
            ],
            "matches": matches,
        }],
    }
    root = tmp_path / "partitions"
    manifest_path = tmp_path / "manifest.json"
    manifest = write_match_analytics_partitions(analytics, output_root=root, manifest_path=manifest_path)

    assert manifest["total_matches"] == 51
    assert manifest["total_files"] == 2
    listed = manifest["partitions"][0]["files"]
    assert [file["matches"] for file in listed] == [50, 1]
    recovered = []
    for file in listed:
        payload = json.loads((root / file["path"]).read_text(encoding="utf-8"))
        recovered.extend(payload["matches"])
        assert payload["season"] == "2026/2027"
    assert [item["match_id"] for item in recovered] == [item["match_id"] for item in matches]
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["total_files"] == 2



def test_collect_analytics_does_not_write_aggregate_by_default(tmp_path):
    past_root = tmp_path / "past"
    future_root = tmp_path / "future"
    past_root.mkdir()
    future_root.mkdir()
    result = collect_recent_match_analytics(
        FakeClient(), [], matches_root=past_root, future_root=future_root,
    )
    assert result["competitions"] == []
    assert not (tmp_path / "match-analytics.json").exists()
