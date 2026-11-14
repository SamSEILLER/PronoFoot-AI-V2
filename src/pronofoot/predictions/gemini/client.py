"""Client Gemini avec grounding Google Search."""
from __future__ import annotations
import os
from typing import Any
from google import genai
from google.genai import types
from .prompts import build_prompt
from .response_parser import parse_json_response

class GeminiContextClient:
    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Secret GEMINI_API_KEY absent.")
        self.model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.client = genai.Client(api_key=api_key)

    def collect(self, match: dict[str, Any], phase: str, today: str) -> dict[str, Any]:
        response = self.client.models.generate_content(
            model=self.model, contents=build_prompt(match, phase, today),
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.1, max_output_tokens=5000,
            ),
        )
        parsed = parse_json_response(response.text or "")
        grounded_urls: dict[str, str] = {}
        queries: list[str] = []
        try:
            metadata = response.candidates[0].grounding_metadata
            for chunk in (metadata.grounding_chunks or []):
                web = getattr(chunk, "web", None)
                if web and getattr(web, "uri", None):
                    grounded_urls[web.uri] = getattr(web, "title", None) or web.uri
            queries = [str(q) for q in (metadata.web_search_queries or []) if q]
        except (AttributeError, IndexError, TypeError):
            pass
        facts = []
        for fact in parsed["facts"]:
            url = fact.get("source_url")
            if fact["status"] != "not_available" and (not url or url not in grounded_urls):
                continue
            if url and not fact.get("source_title"):
                fact["source_title"] = grounded_urls.get(url)
            facts.append(fact)
        usage = getattr(response, "usage_metadata", None)
        return {
            "facts": facts, "search_queries": queries,
            "grounded_sources": [{"title": title, "url": url} for url, title in grounded_urls.items()],
            "usage": {
                "prompt_tokens": getattr(usage, "prompt_token_count", None),
                "output_tokens": getattr(usage, "candidates_token_count", None),
            },
        }
