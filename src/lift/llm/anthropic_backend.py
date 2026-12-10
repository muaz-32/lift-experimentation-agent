"""Backend for Claude via the official Anthropic SDK."""

from __future__ import annotations

import anthropic

from .base import Conversation, ModelTurn, ToolCall, ToolResult, ToolSpec

DEFAULT_MODEL = "claude-opus-5-5"


class AnthropicConversation(Conversation):
    def __init__(
        self,
        system: str,
        tools: list[ToolSpec],
        *,
        model: str = DEFAULT_MODEL,
        effort: str = "high",
        max_tokens: int = 16000,
    ) -> None:
        self.model = model
        # Reads ANTHROPIC_API_KEY (or an `ant auth login` profile) from the environment.
        self._client = anthropic.Anthropic(max_retries=5)
        self._system = system
        self._effort = effort
        self._max_tokens = max_tokens
        self._tools = [
            {"name": t.name, "description": t.description, "input_schema": t.parameters}
            for t in tools
        ]
        self._messages: list[dict] = []

    def add_user_message(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def next_turn(self) -> ModelTurn:
        resp = self._client.beta.messages.create(
            model=self.model,
            max_tokens=self._max_tokens,
            system=self._system,
            tools=self._tools,
            messages=self._messages,
            thinking={"type": "adaptive"},
            output_config={"effort": self._effort},
            # Caches the growing conversation prefix between agent steps.
            cache_control={"type": "ephemeral"},
            # If a request is declined by a safety classifier, retry it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        # Append the full content (thinking + tool_use blocks) unchanged.
        self._messages.append({"role": "assistant", "content": resp.content})

        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [
            ToolCall(id=b.id, name=b.name, arguments=dict(b.input or {}))
            for b in resp.content
            if b.type == "tool_use"
        ]

        if resp.stop_reason == "refusal":
            stop = "refusal"
        elif calls:
            stop = "tool_use"
        elif resp.stop_reason == "max_tokens":
            stop = "max_tokens"
        else:
            stop = "end"

        u = resp.usage
        input_tokens = (
            (u.input_tokens or 0)
            + (u.cache_read_input_tokens or 0)
            + (u.cache_creation_input_tokens or 0)
        )
        return ModelTurn(
            text=text,
            tool_calls=calls,
            stop_reason=stop,
            input_tokens=input_tokens,
            output_tokens=u.output_tokens or 0,
        )

    def add_tool_results(self, results: list[ToolResult]) -> None:
        # All results for one turn go back in a single user message.
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
        )
