"""Client Gemini avec Google Search Grounding via l'Interactions API."""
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

    def _grounding_metadata(self, interaction: Any) -> tuple[list[str], list[dict[str, str]]]:
        queries: list[str] = []
        sources: dict[str, str] = {}
        for step in self._field(interaction, "steps", []) or []:
            step_type = self._field(step, "type")
            if step_type == "google_search_call":
                arguments = self._field(step, "arguments", {}) or {}
                for query in self._field(arguments, "queries", []) or []:
                    if isinstance(query, str) and query.strip() and query not in queries:
                        queries.append(query.strip())
            elif step_type == "model_output":
                for block in self._field(step, "content", []) or []:
                    if self._field(block, "type") != "text":
                        continue
                    for annotation in self._field(block, "annotations", []) or []:
                        if self._field(annotation, "type") != "url_citation":
                            continue
                        url = self._field(annotation, "url")
                        title = self._field(annotation, "title")
                        if isinstance(url, str) and url.startswith("https://"):
                            sources[url] = title.strip() if isinstance(title, str) and title.strip() else url
        return queries, [{"url": url, "title": title} for url, title in sources.items()]

    def collect(self, match: dict[str, Any], phase: str, today: str) -> dict[str, Any]:
        interaction = self.client.interactions.create(
            model=self.model,
            input=build_prompt(match, phase, today),
            tools=[{"type": "google_search"}],
        )
        response_text = self._field(interaction, "output_text")
        if not response_text:
            raise RuntimeError("Gemini n'a retourné aucun texte exploitable.")

        queries, sources = self._grounding_metadata(interaction)
        source_urls = {source["url"] for source in sources}
        parsed = parse_json_response(response_text, allowed_source_urls=source_urls)
        source_titles = {source["url"]: source["title"] for source in sources}
        for fact in parsed["facts"]:
            if fact["source_url"] in source_titles:
                fact["source_title"] = source_titles[fact["source_url"]]

        usage = self._field(interaction, "usage")
        return {
            "facts": parsed["facts"],
            "search_queries": queries,
            "grounded_sources": sources,
            "usage": {
                "prompt_tokens": self._field(usage, "input_tokens"),
                "output_tokens": self._field(usage, "output_tokens"),
            },
        }
