"""Client REST minimal pour PitchAPI (historique de matchs uniquement)."""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urljoin

import requests
from dotenv import load_dotenv

from .errors import PitchAPIError

# Charge .env en local ; les variables d'environnement GitHub Actions restent prioritaires.
load_dotenv()

DEFAULT_BASE_URL = "https://api.pitchapi.dev"


class PitchAPIClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: int | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("PITCHAPI_BASE_URL") or DEFAULT_BASE_URL).strip()
        self.api_key = api_key if api_key is not None else os.getenv("PITCHAPI_KEY", "")
        self.timeout = timeout if timeout is not None else int(os.getenv("PITCHAPI_TIMEOUT_SECONDS", "30"))

        if not self.base_url.startswith("https://"):
            raise ValueError("PITCHAPI_BASE_URL doit utiliser HTTPS.")
        if not self.api_key:
            raise ValueError("PITCHAPI_KEY est requis.")
        if self.timeout <= 0:
            raise ValueError("Le timeout doit être strictement positif.")

        auth_header = os.getenv("PITCHAPI_AUTH_HEADER", "X-API-KEY").strip()
        auth_prefix = os.getenv("PITCHAPI_AUTH_PREFIX", "").strip()
        if not auth_header:
            raise ValueError("PITCHAPI_AUTH_HEADER ne peut pas être vide.")

        token = f"{auth_prefix} {self.api_key}".strip()
        self.session = session or requests.Session()
        self.session.headers.update({auth_header: token, "Accept": "application/json"})

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = urljoin(self.base_url.rstrip("/") + "/", path.lstrip("/"))
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "inconnu"
            raise PitchAPIError(f"PitchAPI a répondu avec le statut HTTP {status}.") from exc
        except (requests.RequestException, ValueError) as exc:
            raise PitchAPIError(f"Impossible de lire la réponse PitchAPI : {exc.__class__.__name__}.") from exc

        if not isinstance(payload, dict):
            raise PitchAPIError("Réponse PitchAPI inattendue : un objet JSON était attendu.")
        if "error" in payload:
            error = payload.get("error")
            code = error.get("code", "UNKNOWN_ERROR") if isinstance(error, dict) else "UNKNOWN_ERROR"
            raise PitchAPIError(f"PitchAPI a retourné une erreur : {code}.")
        if "data" not in payload:
            raise PitchAPIError("Réponse PitchAPI inattendue : enveloppe 'data' absente.")
        return payload

    def list_leagues(self) -> dict[str, Any]:
        """Retourne le catalogue des ligues et les saisons annoncées."""
        return self.get_json("/v1/leagues")

    def get_league_matches(
        self,
        league_id: str,
        season: str,
        status: str = "played",
    ) -> dict[str, Any]:
        """Retourne les matchs d'une saison ; 'played' exclut les futurs fixtures."""
        if not league_id:
            raise ValueError("league_id est requis.")
        if not season:
            raise ValueError("season est requis.")
        if status not in {"played", "upcoming", "all"}:
            raise ValueError("status doit être 'played', 'upcoming' ou 'all'.")
        return self.get_json(
            f"/v1/leagues/{league_id}/matches",
            params={"season": season, "status": status},
        )
