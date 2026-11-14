from pronofoot.predictions.gemini.response_parser import parse_json_response


def test_parse_keeps_sourced_facts_and_not_available():
    payload = parse_json_response('{"facts":['
        '{"category":"weather","value":"Pluie possible","status":"probable",'
        '"source_url":"https://meteo.example/forecast"},'
        '{"category":"absence","value":"Aucune information fiable trouvée",'
        '"status":"not_available","source_url":null}]}')
    assert len(payload["facts"]) == 2
    assert payload["facts"][0]["status"] == "probable"
    assert payload["facts"][1]["status"] == "not_available"


def test_parse_drops_unsourced_assertions():
    payload = parse_json_response('{"facts":[{"category":"absence","value":"Joueur blessé",'
        '"status":"confirmed","source_url":null}]}')
    assert payload["facts"] == []
