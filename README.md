# AstroAI Enterprise MVP (Increment 1)

100% AI-first Vedic astrology microservice scaffolded with enterprise security, deterministic chart math, multi-LLM circuit breakers, and a hard 100% code coverage CI/CD gate.

## Modules
- `src/astro_ai/security.py`: AES-256-GCM envelope encryption for birth PII (`PIIVault`) and zero-PII LLM payload sanitizer (`sanitize_for_llm`).
- `src/astro_ai/ephemeris.py`: Deterministic Vedic chart engine (D1 Lagna, D9 Navamsa, Nakshatra, Mahadasha, Mangal Dosha, Daily Panchang).
- `src/astro_ai/ai_orchestrator.py`: Grounded AI service with primary -> fallback -> deterministic safe fallback circuit breaker.
- `src/astro_ai/journal.py`: Prediction Accuracy Journal & confidence calibration tracker.
- `src/astro_ai/api.py`: FastAPI REST endpoints (`/healthz`, `/v1/charts/generate`, `/v1/ai/ask`, `/v1/journal/predictions`).

## Running Tests & 100% Coverage Gate
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
# In CI/CD with pytest-cov:
PYTHONPATH=src pytest --cov=src/astro_ai --cov-branch --cov-fail-under=100
```
