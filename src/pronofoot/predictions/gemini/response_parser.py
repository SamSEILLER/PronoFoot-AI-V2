"""Validation stricte des faits retournés par Gemini et de leurs sources."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

CATEGORIES = {"weather", "absence", "stakes", "other"}
STATUSES = {"confirmed", "probable", "uncertain", "not_available"}
TEAMS = {"Strasbourg", "Brest", "both", "null", None}


def parse_json_response(text: str, allowed_source_urls: set[str] | None = None) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Réponse Gemini vide.")
    cleaned = re.sub(r"^\`\`\`(?:json)?\s*|\s*\`\`\`$", "", text.strip(), flags=re.I)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON Gemini invalide : {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("facts"), list):
        raise ValueError("La réponse Gemini doit contenir facts[]")

    facts = []
    for raw in payload["facts"]:
        if not isinstance(raw, dict):
            continue
        category = raw.get("category")
        status = raw.get("status")
        value = raw.get("value")
        if category not in CATEGORIES or status not in STATUSES or not isinstance(value, str) or not value.strip():
            continue

        url = raw.get("source_url")
        if url:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.netloc:
                url = None
        if status != "not_available":
            if not url or (allowed_source_urls is not None and url not in allowed_source_urls):
                continue
        else:
            url = None

        team = raw.get("team")
        if team not in TEAMS:
            team = None
        facts.append({
            "category": category,
            "team": team,
            "value": value.strip(),
            "status": status,
            "source_title": raw.get("source_title") if isinstance(raw.get("source_title"), str) else None,
            "source_url": url,
            "published_at": raw.get("published_at") if isinstance(raw.get("published_at"), str) else None,
            "note": raw.get("note") if isinstance(raw.get("note"), str) else None,
        })
    return {"facts": facts}
