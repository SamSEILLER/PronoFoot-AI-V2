from pronofoot.catalogue_audit import build_catalogue_audit


def test_catalogue_audit_preserves_provider_fields_and_suggestions():
    configured = [
        {"name": "Ligue des champions UEFA", "country": "Europe", "slug": "uefa-champions-league"}
    ]
    payload = {
        "data": {
            "leagues": [
                {
                    "id": "l_ABC123",
                    "name": "UEFA Champions League",
                    "country_code": "UEFA",
                    "seasons": ["2025/2026"],
                }
            ]
        }
    }

    result = build_catalogue_audit(configured, payload)
    assert result["catalogue_count"] == 1
    assert result["catalogue"][0]["id"] == "l_ABC123"
    assert result["catalogue"][0]["country_code"] == "UEFA"
    assert result["suggestions"][0]["candidates"][0]["id"] == "l_ABC123"
    assert "aucun identifiant fournisseur" in result["warning"]


def test_catalogue_audit_rejects_invalid_payload():
    try:
        build_catalogue_audit([], {"data": {"leagues": None}})
    except ValueError as exc:
        assert "data.leagues" in str(exc)
    else:
        raise AssertionError("Un catalogue invalide doit être rejeté.")
