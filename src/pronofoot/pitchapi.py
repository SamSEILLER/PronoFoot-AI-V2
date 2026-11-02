"""Client HTTP minimal pour Pitch API.

Le contrat d'authentification et l'URL doivent être confirmés avec la documentation
actuelle du fournisseur avant toute collecte réelle.
"""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urljoin

import requests


class PitchAPIError(RuntimeError):
    """Erreur de communication ou de réponse Pitch API."""


class PitchAPIClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: int | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("PITCHAPI_BASE_URL", "")).strip()
        self.api_key = api_key if api_key is not None else os.getenv("PITCHAPI_KEY", "")
        self.timeout = timeout or int(os.getenv("PITCHAPI_TIMEOUT_SECONDS", "30"))
        if not self.base_url:
            raise ValueError("PITCHAPI_BASE_URL est requis.")
        if not self.api_key:
            raise ValueError("PITCHAPI_KEY est requis.")
        self.auth_header = os.getenv("PITCHAPI_AUTH_HEADER", "Authorization")
        self.auth_prefix = os.getenv("PITCHAPI_AUTH_PREFIX", "Bearer").strip()
        token = f"{self.auth_prefix} {self.api_key}".strip()
        self.session = requests.Session()
        self.session.headers.update({self.auth_header: token, "Accept": "application/json"})

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = urljoin(self.base_url.rstrip("/") + "/", path.lstrip("/"))
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            raise PitchAPIError(f"Échec de la requête Pitch API ({url}): {exc}") from exc
