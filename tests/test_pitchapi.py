from pronofoot.pitchapi import PitchAPIClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return FakeResponse({"data": {"date": "2026-11-16", "matches": []}})


def test_get_matches_by_date_uses_documented_date_endpoint():
    session = FakeSession()
    client = PitchAPIClient(api_key="test-key", session=session)

    result = client.get_matches_by_date("2026-11-16", status="played")

    assert result["data"]["date"] == "2026-11-16"
    assert session.calls == [
        ("https://api.pitchapi.dev/v1/date/2026-11-16", {"status": "played"}, 30)
    ]


def test_get_matches_by_date_rejects_invalid_date_and_status():
    client = PitchAPIClient(api_key="test-key", session=FakeSession())

    import pytest

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        client.get_matches_by_date("16-11-2026")
    with pytest.raises(ValueError, match="status"):
        client.get_matches_by_date("2026-11-16", status="invalid")
