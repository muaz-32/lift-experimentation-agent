"""Pick an LLM backend from configuration. (Shared design with bugfix-agent.)"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .base import Conversation, ConversationFactory, ModelTurn, ToolCall, ToolResult, ToolSpec

__all__ = [
    "Conversation",
    "ConversationFactory",
    "ModelTurn",
    "ToolCall",
    "ToolResult",
    "ToolSpec",
    "PROVIDERS",
    "build_conversation_factory",
]


@dataclass(frozen=True)
class _Preset:
    base_url: str | None
    key_env: str | None


# Free / OpenAI-compatible providers. "anthropic" is handled separately.
PROVIDERS: dict[str, _Preset] = {
    "gemini": _Preset("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "groq": _Preset("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": _Preset("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "ollama": _Preset("http://localhost:11434/v1", None),
    "openai-compatible": _Preset(None, "LLM_API_KEY"),
}


class ConfigError(Exception):
    pass


def build_conversation_factory(
    provider: str | None = None, model: str | None = None
) -> tuple[ConversationFactory, str]:
    """Return (factory, "provider/model") from args or LLM_PROVIDER / LLM_MODEL env vars."""
    provider = (provider or os.getenv("LLM_PROVIDER") or "").strip().lower()
    model = (model or os.getenv("LLM_MODEL") or "").strip() or None

    if provider == "anthropic":
        from .anthropic_backend import DEFAULT_MODEL, AnthropicConversation

        chosen = model or DEFAULT_MODEL
        effort = os.getenv("CLAUDE_EFFORT", "high")

        def make_claude(system: str, tools: list[ToolSpec]) -> Conversation:
            return AnthropicConversation(system, tools, model=chosen, effort=effort)

        return make_claude, f"anthropic/{chosen}"

    if provider not in PROVIDERS:
        names = ", ".join([*PROVIDERS, "anthropic"])
        raise ConfigError(
            f"Unknown or missing LLM provider {provider!r}. Set LLM_PROVIDER in .env to one of: {names}."
        )
    if not model:
        raise ConfigError(f"Set LLM_MODEL in .env (a {provider} model that supports tool calling).")

    preset = PROVIDERS[provider]
    base_url = preset.base_url or os.getenv("LLM_BASE_URL")
    if not base_url:
        raise ConfigError("Set LLM_BASE_URL for the openai-compatible provider.")
    api_key = os.getenv(preset.key_env) if preset.key_env else None
    if preset.key_env and not api_key:
        raise ConfigError(f"Set {preset.key_env} in .env for the {provider} provider.")

    from .openai_compat import OpenAICompatConversation

    # Some free tiers cap a whole request (prompt + room for the reply) at ~8,000 tokens,
    # so the reply budget is modest by default.
    max_tokens = int(os.getenv("LLM_MAX_TOKENS", "4096"))

    def make_compat(system: str, tools: list[ToolSpec]) -> Conversation:
        return OpenAICompatConversation(system, tools, model=model, base_url=base_url, api_key=api_key,
                                        max_tokens=max_tokens)

    return make_compat, f"{provider}/{model}"
