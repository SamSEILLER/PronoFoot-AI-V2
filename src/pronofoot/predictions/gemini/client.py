"""Client Gemini via l'Interactions API et Google Search grounding."""
from __future__ import annotations
import os
from typing import Any
from google import genai
from .prompts import build_prompt
from .response_parser import parse_json_response

class GeminiContextClient:
    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Secret GEMINI_API_KEY absent.")
        self.model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.client = genai.Client(api_key=api_key)

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    def collect(self, match: dict[str, Any], phase: str, today: str) -> dict[str, Any]:
        interaction = self.client.interactions.create(
            model=self.model,
            input=build_prompt(match, phase, today),
            tools=[{"type": "google_search"}],
        )
        response_text = self._field(interaction, "output_text")
        if not response_text:
            raise RuntimeError("Gemini n'a retourné aucun texte exploitable.")
        parsed = parse_json_response(response_text)

        grounded_urls: dict[str, str] = {}
        for step in (self._field(interaction, "steps", []) or []):
            if self._field(step, "type") == "google_search_result":
                for source in (self._field(step, "sources", []) or []):
                    uri = self._field(source, "url") or self._field(source, "uri")
                    if uri:
                        grounded_urls[str(uri)] = self._field(source, "title") or str(uri)

        facts = []
        for fact in parsed["facts"]:
            url = fact.get("source_url")
            if fact["status"] != "not_available" and (not url or url not in grounded_urls):
                continue
            if url and not fact.get("source_title"):
                fact["source_title"] = grounded_urls.get(url)
            facts.append(fact)

        usage = self._field(interaction, "usage")
        return {
            "facts": facts,
            "search_queries": [],
            "grounded_sources": [{"title": title, "url": url} for url, title in grounded_urls.items()],
            "usage": {
                "prompt_tokens": self._field(usage, "input_tokens"),
                "output_tokens": self._field(usage, "output_tokens"),
            },
        }
