"""OpenAI-compatible provider — works for OpenAI (ChatGPT) and local LLMs (Ollama, LM Studio, vLLM).

No hard dependency on `openai` package; uses stdlib urllib. If `openai` is installed it is *not* required.
Secrets are read from environment / .local config and never logged.
"""
from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any

from .base import ProviderAdapter, ProviderError


def _tools_to_openai(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in tools:
        name = t.get("name", "unknown")
        schema = t.get("schema", {})
        out.append({
            "type": "function",
            "function": {
                "name": name,
                "description": f"Tool {name} - see schema",
                "parameters": schema,
            }
        })
    return out


def _openai_messages_to_api(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map internal messages (system/user/assistant/tool) to OpenAI chat format.

    Internal: {"role":"system","content":...}, {"role":"user","content":...,"id":...},
              {"role":"assistant","content":..., "tool_calls": [...]},
              {"role":"tool","tool_call_id":..., "content": json}
    OpenAI expects tool messages as {"role":"tool","tool_call_id":..., "content":...}
    """
    api = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            api.append({"role": "system", "content": str(m.get("content", ""))})
        elif role == "user":
            api.append({"role": "user", "content": str(m.get("content", ""))})
        elif role == "assistant":
            ass: dict[str, Any] = {"role": "assistant"}
            # content may be None when tool_calls present
            if m.get("content") is not None:
                ass["content"] = str(m.get("content"))
            else:
                ass["content"] = None
            tcs = m.get("tool_calls")
            if tcs:
                # our internal already uses {id,name,arguments:dict} -> map to OpenAI
                ass["tool_calls"] = [
                    {
                        "id": tc.get("id", f"call_{i}"),
                        "type": "function",
                        "function": {
                            "name": tc.get("name", "unknown"),
                            "arguments": json.dumps(tc.get("arguments", {})),
                        }
                    }
                    for i, tc in enumerate(tcs)
                ]
            api.append(ass)
        elif role == "tool":
            api.append({
                "role": "tool",
                "tool_call_id": str(m.get("tool_call_id", "")),
                "content": str(m.get("content", "")),
            })
        else:
            # fallback as user
            api.append({"role": "user", "content": str(m.get("content", ""))})
    return api


class OpenAICompatProvider(ProviderAdapter):
    """Works with OpenAI API and any OpenAI-compatible endpoint (Ollama, LMStudio, vLLM).

    Args:
        api_key: Bearer token. For local Ollama, can be "ollama" or dummy.
        base_url: e.g. "https://api.openai.com/v1" or "http://localhost:11434/v1"
        model: e.g. "gpt-4o-mini", "gpt-4o", "llama3.1", "qwen2.5"
        timeout: seconds
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 60,
    ) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY") or os.getenv("GRADUS_OPENAI_API_KEY") or ""
        self.base_url = (base_url or os.getenv("GRADUS_LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = model or os.getenv("GRADUS_LLM_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini"
        self.timeout = timeout
        # For Ollama local, base_url often http://localhost:11434/v1 and api_key can be dummy
        if "localhost" in self.base_url or "127.0.0.1" in self.base_url:
            if not self.api_key:
                self.api_key = "ollama"

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs) -> dict[str, Any]:
        if not self.api_key:
            return {"role": "assistant", "content": "LLM provider not configured: set OPENAI_API_KEY / GRADUS_OPENAI_API_KEY or GRADUS_LLM_BASE_URL for local. Falling back: use --provider fake for offline.", "tool_calls": [], "provider_error": {"type": "configuration", "status_code": None, "provider": "openai_compat", "message": "LLM provider not configured"}}

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        body: dict[str, Any] = {
            "model": self.model,
            "messages": _openai_messages_to_api(messages),
            "temperature": kwargs.get("temperature", 0.2),
            "max_tokens": kwargs.get("max_tokens", 800),
        }
        if tools:
            body["tools"] = _tools_to_openai(tools)
            body["tool_choice"] = "auto"

        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:2000]
            return {"role": "assistant", "content": f"OpenAI-compatible API error {e.code}: {err_body[:500]}", "tool_calls": [], "provider_error": {"type": "http", "status_code": e.code, "provider": "openai_compat", "message": f"OpenAI-compatible API error {e.code}: {err_body[:500]}"}}
        except Exception as e:
            return {"role": "assistant", "content": f"OpenAI-compatible request failed: {e}", "tool_calls": [], "provider_error": {"type": "network", "status_code": None, "provider": "openai_compat", "message": f"OpenAI-compatible request failed: {e}"}}

        # Parse OpenAI response
        try:
            choice = payload["choices"][0]["message"]
            content = choice.get("content")
            raw_tcs = choice.get("tool_calls") or []
            tcs: list[dict[str, Any]] = []
            for tc in raw_tcs:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                arg_str = fn.get("arguments", "{}")
                try:
                    args = json.loads(arg_str) if isinstance(arg_str, str) else dict(arg_str)
                except Exception:
                    args = {}
                tcs.append({"id": tc.get("id", f"call_{name}"), "name": name, "arguments": args})
            return {"role": "assistant", "content": content, "tool_calls": tcs}
        except Exception as e:
            return {"role": "assistant", "content": f"Failed to parse OpenAI response: {e} payload={str(payload)[:800]}", "tool_calls": [], "provider_error": {"type": "parse", "status_code": None, "provider": "openai_compat", "message": f"Failed to parse OpenAI response: {e}"}}
