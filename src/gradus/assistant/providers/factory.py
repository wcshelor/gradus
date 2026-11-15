"""Provider factory — one orchestrator, one replaceable provider, minimal deps.

Supports:
  --provider fake                (offline, default, no key)
  --provider openai   (ChatGPT)  needs OPENAI_API_KEY or GRADUS_OPENAI_API_KEY
  --provider anthropic (Claude)  needs ANTHROPIC_API_KEY
  --provider local / ollama      needs GRADUS_LLM_BASE_URL (e.g. http://localhost:11434/v1)
  --provider openai_compat       same as openai but custom base_url for any OpenAI-compatible local model

All providers speak same internal contract: ProviderAdapter.complete(messages, tools) -> {role, content, tool_calls[]}
Secrets read from env / .local/llm.toml (if present) and never printed.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .base import ProviderAdapter
from .fake import FakeProvider


def _load_local_config() -> dict[str, str]:
    """Optional .local/llm.toml or .local/datasets.toml [llm] section."""
    cfg: dict[str, str] = {}
    # Try .local/llm.toml (simple key = "value" parser, no dep)
    for p in [Path(".local/llm.toml"), Path(".local/datasets.toml")]:
        if not p.exists():
            continue
        try:
            text = p.read_text()
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip().lower()
                v = v.strip().strip('"').strip("'")
                # only pick llm-related keys
                if k in ("provider", "model", "base_url", "api_key", "openai_api_key", "anthropic_api_key"):
                    cfg[k] = v
                # also support [llm] header? naive
                if k.startswith("llm."):
                    cfg[k[4:]] = v
        except Exception:
            pass
    return cfg


def get_provider(
    name: str | None = None,
    *,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    **kwargs: Any,
) -> ProviderAdapter:
    # Priority: explicit arg > env GRADUS_LLM_PROVIDER > env LLM_PROVIDER > config file > default fake
    cfg = _load_local_config()
    prov = (name
            or os.getenv("GRADUS_LLM_PROVIDER")
            or os.getenv("LLM_PROVIDER")
            or cfg.get("provider")
            or "fake").strip().lower()

    # Normalize aliases
    aliases = {
        "chatgpt": "openai",
        "gpt": "openai",
        "claude": "anthropic",
        "ollama": "local",
        "lmstudio": "local",
        "vllm": "local",
        "openai_compat": "openai",
        "openai-compatible": "openai",
    }
    prov = aliases.get(prov, prov)

    # Common overrides
    model = model or os.getenv("GRADUS_LLM_MODEL") or cfg.get("model")
    base_url = base_url or os.getenv("GRADUS_LLM_BASE_URL") or cfg.get("base_url")

    if prov == "fake":
        return FakeProvider()
    if prov in ("openai", "openai_compat", "local"):
        from .openai_compat import OpenAICompatProvider

        # For local, allow dummy key if base_url is localhost
        key = api_key
        if prov == "local":
            # local uses same compat provider but defaults to ollama url if none given
            base_url = base_url or "http://localhost:11434/v1"
            # try ollama-specific env as well
            key = key or os.getenv("OLLAMA_API_KEY") or "ollama"
        return OpenAICompatProvider(api_key=key, base_url=base_url, model=model, **kwargs)
    if prov == "anthropic":
        from .anthropic import AnthropicProvider

        return AnthropicProvider(api_key=api_key, model=model, base_url=base_url, **kwargs)

    # fallback
    return FakeProvider()


def list_providers() -> list[str]:
    return ["fake", "openai (ChatGPT)", "anthropic (Claude)", "local (Ollama/LMStudio/vLLM via http://localhost:11434/v1)"]


def provider_help() -> str:
    return """
Provider selection (one orchestrator, one adapter):

  --provider fake       offline deterministic (default, no key, for tests)
  --provider openai     ChatGPT: set OPENAI_API_KEY or GRADUS_OPENAI_API_KEY
                        opts: --model gpt-4o-mini  --base-url https://api.openai.com/v1
  --provider anthropic  Claude: set ANTHROPIC_API_KEY or GRADUS_ANTHROPIC_API_KEY
  --provider local      Local LLM via OpenAI-compatible endpoint
                        set GRADUS_LLM_BASE_URL=http://localhost:11434/v1
                        model e.g. llama3.1, qwen2.5, mistral
                        Ollama example:  ollama run llama3.1  ->  --provider local --model llama3.1
                        LM Studio: set base_url http://localhost:1234/v1

Env vars (no secrets printed):
  GRADUS_LLM_PROVIDER, GRADUS_LLM_MODEL, GRADUS_LLM_BASE_URL,
  OPENAI_API_KEY / GRADUS_OPENAI_API_KEY,
  ANTHROPIC_API_KEY / GRADUS_ANTHROPIC_API_KEY

Config file (optional): .local/llm.toml
  provider = "openai"
  model = "gpt-4o-mini"
  base_url = "http://localhost:11434/v1"

Never commit keys; all configs read at runtime and never echoed.
""".strip()
