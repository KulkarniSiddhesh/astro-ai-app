import os
from typing import Callable

import httpx
from pydantic import BaseModel

from astro_ai.security import sanitize_for_llm


class AIResponse(BaseModel):
    provider: str
    answer: str
    grounded_facts: list[str]


def make_live_llm_callable(api_url: str, api_key: str, model: str) -> Callable[[str, dict], str]:
    """Create an OpenAI-compatible HTTPS LLM caller using strictly sanitized chart JSON."""

    def _call(question: str, safe_context: dict) -> str:
        system_prompt = (
            "You are a calm, practical, non-fear-mongering astrology guide supporting both "
            "Vedic (Sidereal) and Western (Tropical) traditions. Only cite facts present in "
            "the provided JSON chart context. Never make medical, legal, or fatalistic claims."
        )
        resp = httpx.post(
            api_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Chart context: {safe_context}\nQuestion: {question}"},
                ],
                "temperature": 0.4,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    return _call


class GroundedAIOrchestrator:
    """Multi-LLM circuit breaker grounded strictly on deterministic chart JSON."""

    def __init__(
        self,
        primary_fn: Callable[[str, dict], str] | None = None,
        fallback_fn: Callable[[str, dict], str] | None = None,
    ) -> None:
        self._primary_fn = primary_fn
        self._fallback_fn = fallback_fn

    @classmethod
    def from_env(cls) -> "GroundedAIOrchestrator":
        primary = None
        fallback = None
        if os.environ.get("LLM_API_KEY") and os.environ.get("LLM_API_URL"):
            primary = make_live_llm_callable(
                os.environ["LLM_API_URL"],
                os.environ["LLM_API_KEY"],
                os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            )
        if os.environ.get("FALLBACK_LLM_API_KEY") and os.environ.get("FALLBACK_LLM_API_URL"):
            fallback = make_live_llm_callable(
                os.environ["FALLBACK_LLM_API_URL"],
                os.environ["FALLBACK_LLM_API_KEY"],
                os.environ.get("FALLBACK_LLM_MODEL", "gpt-4o-mini"),
            )
        return cls(primary_fn=primary, fallback_fn=fallback)

    def ask(self, question: str, chart_json: dict) -> AIResponse:
        safe_context = sanitize_for_llm(chart_json)
        tradition = str(safe_context.get("tradition", "vedic")).upper()
        facts = [
            f"Tradition: {tradition}",
            f"Ascendant/Lagna: {safe_context.get('lagna_sign', 'Unknown')}",
            f"Sun: {safe_context.get('sun_sign', 'Unknown')}",
            f"Moon: {safe_context.get('moon_sign', 'Unknown')}",
            f"Active Dasha: {safe_context.get('active_mahadasha', 'Unknown')}",
        ]
        if self._primary_fn:
            try:
                text = self._primary_fn(question, safe_context)
                return AIResponse(provider="primary-llm", answer=text, grounded_facts=facts)
            except Exception:
                pass
        if self._fallback_fn:
            try:
                text = self._fallback_fn(question, safe_context)
                return AIResponse(provider="fallback-llm", answer=text, grounded_facts=facts)
            except Exception:
                pass
        return AIResponse(
            provider="deterministic-safe-fallback",
            answer=(
                f"Using your {tradition} chart ({safe_context.get('lagna_sign')} rising, "
                f"Sun in {safe_context.get('sun_sign')}, Moon in {safe_context.get('moon_sign')}, "
                f"{safe_context.get('active_mahadasha')} period), prioritize steady planning during "
                "your favorable daily window and avoid rushed commitments."
            ),
            grounded_facts=facts,
        )
