# LLM provider setup — ChatGPT, Claude, or local LLM

Gradus assistant uses **one orchestrator, one replaceable provider** (`src/gradus/assistant/providers/factory.py:1`). No heavy dependency: `openai`/`anthropic` packages *not required* (uses stdlib `urllib`). Works with any OpenAI-compatible API.

## Quick start

Offline (no key, for tests):
```bash
PYTHONPATH=src:. python scripts/assistant_demo.py --provider fake --text "Mark measures 11-12 as difficult"
```

## ChatGPT (OpenAI)

```bash
export OPENAI_API_KEY=sk-...            # or GRADUS_OPENAI_API_KEY
PYTHONPATH=src:. python scripts/assistant_demo.py --provider openai --model gpt-4o-mini --text "Look at measures 11-12"
# server:
PYTHONPATH=src:. python scripts/assistant_demo.py --server --provider openai --model gpt-4o-mini
# prints http://127.0.0.1:8765 ; stop with Ctrl+C. Use --port 8766 or --port 0 as needed.
```

## Claude (Anthropic)

```bash
export ANTHROPIC_API_KEY=sk-ant-...      # or GRADUS_ANTHROPIC_API_KEY
PYTHONPATH=src:. python scripts/assistant_demo.py --provider anthropic --model claude-3-5-sonnet-20241022 --text "Mark measures 11-12 as difficult as leap_to_chord"
```

## Local LLM (Ollama / LM Studio / vLLM) — any OpenAI-compatible endpoint

Ollama:
```bash
ollama run llama3.1   # or qwen2.5, mistral
# Ollama serves at http://localhost:11434/v1
PYTHONPATH=src:. python scripts/assistant_demo.py --provider local --model llama3.1 --base-url http://localhost:11434/v1 --text "Look at measures 11-12"
```

LM Studio:
```bash
# LM Studio -> Developer -> Start Server at http://localhost:1234
PYTHONPATH=src:. python scripts/assistant_demo.py --provider local --base-url http://localhost:1234/v1 --model <loaded-model> --text "Flag measures 11-12 as difficult"
```

vLLM / other:
```bash
export GRADUS_LLM_BASE_URL=http://localhost:8000/v1
export GRADUS_LLM_MODEL=<model>
PYTHONPATH=src:. python scripts/assistant_demo.py --provider local --text "..."
```

## Env vars and config file

Precedence: CLI `--provider/--model/--base-url` > env > `.local/llm.toml` > defaults.

Env:
- `GRADUS_LLM_PROVIDER` / `LLM_PROVIDER` : fake|openai|anthropic|local
- `GRADUS_LLM_MODEL` / `OPENAI_MODEL` / `ANTHROPIC_MODEL`
- `GRADUS_LLM_BASE_URL` / `OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL`
- `OPENAI_API_KEY` / `GRADUS_OPENAI_API_KEY`
- `ANTHROPIC_API_KEY` / `GRADUS_ANTHROPIC_API_KEY`

Config file `.local/llm.toml` (copy from `.local/llm.toml.example`):
```toml
provider = "openai"
model = "gpt-4o-mini"
base_url = "https://api.openai.com/v1"
```

Keys are read at runtime and **never printed or sent to browser** (`src/gradus/app/assistant_server.py`).

## No extra installs needed

Core uses `partitura` only (`pyproject.toml:11`). Optional `pip install openai anthropic` works but not required — the providers use `urllib` if those packages absent. Local models need no API key (dummy `ollama` used).

## How tool calling works

All providers receive same `TOOL_SCHEMAS` (`src/gradus/assistant/tool_registry.py:17`: `resolve_selection`, `flag_difficulty`, `read_difficulties`, etc.). OpenAI path converts to `tools: [{type:function}]`; Anthropic to `tools: [{input_schema}]`. The LLM proposes tool calls, the app validates `selection_handle` freshness, `occurrence_id in view`, `normalized_kind in CATALOG_OBJECT_IDS` (`src/gradus/score_understanding/models.py:90`) before executing. Local models without tool support fall back to hard-coded parsers (`src/gradus/assistant/kind_parser.py:16`).
