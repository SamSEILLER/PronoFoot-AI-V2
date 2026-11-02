"""Client REST minimal pour Odds-API.io ; aucune clé n'est journalisée."""
from __future__ import annotations

import os
from typing import Any

import requests


DEFAULT_BASE_URL = "https://api.odds-api.io/v3"


class OddsAPIError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class OddsAPIClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 timeout: int | None = None, session: requests.Session | None = None):
        self.base_url = (base_url or os.getenv("ODDS_API_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("ODDS_API_KEY", "")
        self.timeout = timeout if timeout is not None else int(os.getenv("ODDS_API_TIMEOUT_SECONDS", "30"))
        if not self.base_url.startswith("https://"):
            raise ValueError("ODDS_API_BASE_URL doit utiliser HTTPS.")
        if not self.api_key:
            raise ValueError("ODDS_API_KEY est requis.")
        if self.timeout <= 0:
            raise ValueError("Le timeout doit être strictement positif.")
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "PronoFoot-AI-V2"})

    def get_json(self, path: str, params: dict[str, Any]) -> tuple[Any, dict[str, str]]:
        query = {**params, "apiKey": self.api_key}
        try:
            response = self.session.get(
                f"{self.base_url}/{path.lstrip('/')}", params=query, timeout=self.timeout
            )
            headers = {
                key: value for key, value in response.headers.items()
                if key.lower() in {
                    "retry-after", "x-ratelimit-limit", "x-ratelimit-remaining",
                    "x-ratelimit-reset", "ratelimit-limit", "ratelimit-remaining",
                    "ratelimit-reset",
                }
            }
            if response.status_code == 429:
                raise OddsAPIError(
                    "Odds-API.io a répondu HTTP 429 ; arrêt immédiat des appels.",
                    status_code=429, retry_after=response.headers.get("Retry-After"),
                )
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                raise OddsAPIError("Réponse Odds-API.io non JSON.") from exc
            if isinstance(payload, dict) and payload.get("error"):
                raise OddsAPIError("Odds-API.io a retourné une erreur applicative.")
            return payload, headers
        except OddsAPIError:
            raise
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            raise OddsAPIError(f"Erreur HTTP Odds-API.io ({status or 'inconnue'}).", status_code=status) from exc
        except requests.RequestException as exc:
            raise OddsAPIError(f"Erreur réseau Odds-API.io ({exc.__class__.__name__}).") from exc
