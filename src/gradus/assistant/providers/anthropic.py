"""Anthropic Claude provider.

Uses stdlib urllib; no hard dependency on `anthropic` package. Secrets never logged.
"""
from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any

from .base import ProviderAdapter


def _tools_to_anthropic(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in tools:
        out.append({
            "name": t.get("name", "unknown"),
            "description": f"Tool {t.get('name','unknown')}",
            "input_schema": t.get("schema", {"type": "object", "properties": {}}),
        })
    return out


def _messages_to_anthropic(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Return (system, anthropic_messages).

    Anthropic separates system prompt; tool results are user messages with tool_result blocks.
    Our internal `tool` role -> anthropic user with tool_result.
    """
    system = None
    anth: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            system = str(m.get("content", ""))
        elif role == "user":
            anth.append({"role": "user", "content": [{"type": "text", "text": str(m.get("content", ""))}]})
        elif role == "assistant":
            content_blocks: list[dict[str, Any]] = []
            if m.get("content") is not None:
                content_blocks.append({"type": "text", "text": str(m.get("content"))})
            for tc in m.get("tool_calls") or []:
                content_blocks.append({
                    "type": "tool_use",
                    "id": tc.get("id", "toolu_1"),
                    "name": tc.get("name", "unknown"),
                    "input": tc.get("arguments", {}),
                })
            anth.append({"role": "assistant", "content": content_blocks if content_blocks else [{"type": "text", "text": ""}]})
        elif role == "tool":
            # tool result -> user with tool_result
            anth.append({
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": str(m.get("tool_call_id", "")),
                    "content": str(m.get("content", "")),
                }]
            })
    return system, anth


class AnthropicProvider(ProviderAdapter):
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 60,
    ) -> None:
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY") or os.getenv("GRADUS_ANTHROPIC_API_KEY") or ""
        self.model = model or os.getenv("GRADUS_LLM_MODEL") or os.getenv("ANTHROPIC_MODEL") or "claude-3-5-sonnet-20241022"
        self.base_url = (base_url or os.getenv("GRADUS_ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        self.timeout = timeout

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs) -> dict[str, Any]:
        if not self.api_key:
            return {"role": "assistant", "content": "Anthropic not configured: set ANTHROPIC_API_KEY / GRADUS_ANTHROPIC_API_KEY. Use --provider fake for offline.", "tool_calls": [], "provider_error": {"type": "configuration", "status_code": None, "provider": "anthropic", "message": "Anthropic not configured"}}

        url = f"{self.base_url}/v1/messages"
        system, anth_msgs = _messages_to_anthropic(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": kwargs.get("max_tokens", 800),
            "messages": anth_msgs,
        }
        if system:
            body["system"] = system
        if tools:
            body["tools"] = _tools_to_anthropic(tools)

        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:2000]
            return {"role": "assistant", "content": f"Anthropic error {e.code}: {err_body[:500]}", "tool_calls": [], "provider_error": {"type": "http", "status_code": e.code, "provider": "anthropic", "message": f"Anthropic error {e.code}: {err_body[:500]}"}}
        except Exception as e:
            return {"role": "assistant", "content": f"Anthropic request failed: {e}", "tool_calls": [], "provider_error": {"type": "network", "status_code": None, "provider": "anthropic", "message": f"Anthropic request failed: {e}"}}}

        try:
            # payload content is list of blocks
            content_blocks = payload.get("content", [])
            text_parts = []
            tcs: list[dict[str, Any]] = []
            for b in content_blocks:
                if b.get("type") == "text":
                    text_parts.append(b.get("text", ""))
                elif b.get("type") == "tool_use":
                    tcs.append({"id": b.get("id", ""), "name": b.get("name", ""), "arguments": b.get("input", {})})
            content = "\n".join(text_parts) if text_parts else None
            # Anthropic may return empty text when tool_use only
            return {"role": "assistant", "content": content, "tool_calls": tcs}
        except Exception as e:
            return {"role": "assistant", "content": f"Failed to parse Anthropic response: {e}", "tool_calls": [], "provider_error": {"type": "parse", "status_code": None, "provider": "anthropic", "message": f"Failed to parse Anthropic response: {e}"}}
