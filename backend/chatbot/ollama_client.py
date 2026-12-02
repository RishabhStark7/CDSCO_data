"""Local Ollama HTTP client with graceful degradation when Ollama is unavailable."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_MODEL

logger = logging.getLogger(__name__)

OLLAMA_INSTALL_INSTRUCTIONS = (
    "Ollama is optional and currently not running. Deterministic regulatory search and grounded "
    "database summaries remain fully operational. To enable local AI synthesis: "
    "1) Install Ollama for Windows from https://ollama.com/download, "
    "2) Run `ollama pull qwen2.5:3b` (or any free local model such as `llama3.1:8b` or `mistral`), "
    "3) Start Ollama (`ollama serve`), and configure your preferred model in Settings."
)


class OllamaClient:
    """Client for a locally running Ollama server (zero paid APIs)."""

    def __init__(
        self,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model: str = DEFAULT_OLLAMA_MODEL,
        timeout: float = 22.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def health(self) -> dict[str, Any]:
        """Check whether Ollama is reachable and list installed local models."""
        try:
            with httpx.Client(timeout=2.5, trust_env=False) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
                    exact_ready = any(
                        m == self.model or m.split(":")[0] == self.model.split(":")[0]
                        for m in models
                    )
                    effective_model = self.model if exact_ready else (models[0] if models else self.model)
                    model_ready = bool(exact_ready or models)
                    return {
                        "available": True,
                        "base_url": self.base_url,
                        "configured_model": effective_model,
                        "model_installed": model_ready,
                        "installed_models": models,
                        "message": (
                            f"Ollama connected ({effective_model} ready)."
                            if model_ready
                            else f"Ollama connected, but model '{self.model}' is not pulled yet. Run `ollama pull {self.model}`."
                        ),
                        "install_instructions": None if model_ready else f"Run `ollama pull {self.model}` in Command Prompt or PowerShell.",
                    }
        except Exception as exc:
            logger.debug("Ollama health check unavailable: %s", exc)

        return {
            "available": False,
            "base_url": self.base_url,
            "configured_model": self.model,
            "model_installed": False,
            "installed_models": [],
            "message": "Ollama is not running locally. Chatbot is operating in deterministic database-grounded mode.",
            "install_instructions": OLLAMA_INSTALL_INSTRUCTIONS,
        }

    def generate(self, prompt: str, system_prompt: str, model: str | None = None) -> tuple[bool, str]:
        """Generate a response from local Ollama; returns (success, text_or_error)."""
        target_model = model or self.model
        try:
            http_timeout = httpx.Timeout(connect=2.0, read=self.timeout, write=5.0, pool=2.0)
            with httpx.Client(timeout=http_timeout, trust_env=False) as client:
                resp = client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": target_model,
                        "prompt": prompt,
                        "system": system_prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0.1,
                            "num_ctx": 2048,
                            "num_predict": 240,
                        },
                    },
                )
                if resp.status_code == 200:
                    text = (resp.json().get("response") or "").strip()
                    if text:
                        return True, text
                return False, f"Ollama HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            return False, str(exc)
