"""Provider-neutral types the agent loop talks to.

Each provider keeps its own native message history inside a `Conversation`,
so provider-specific details (thinking blocks, thought signatures, tool-call
id formats) round-trip untouched. The agent only sees the types below.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the tool's arguments


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    parse_error: str | None = None  # set when the model sent malformed JSON


@dataclass
class ToolResult:
    call_id: str
    name: str
    content: str
    is_error: bool = False


@dataclass
class ModelTurn:
    text: str
    tool_calls: list[ToolCall]
    # "tool_use" | "end" | "max_tokens" | "refusal"
    stop_reason: str
    input_tokens: int = 0
    output_tokens: int = 0


class Conversation(ABC):
    """One agent run's chat history with a specific provider."""

    model: str

    @abstractmethod
    def add_user_message(self, text: str) -> None: ...

    @abstractmethod
    def next_turn(self) -> ModelTurn:
        """Call the model and append its reply to the history."""

    @abstractmethod
    def add_tool_results(self, results: list[ToolResult]) -> None:
        """Answer every tool call from the last turn, in one go."""

    def compact(self, keep_last: int) -> None:
        """Shorten old tool outputs, keeping the `keep_last` most recent ones in full.

        Optional: backends that can't safely edit their history leave it as is.
        """


# (system_prompt, tools) -> a fresh Conversation
ConversationFactory = Callable[[str, list[ToolSpec]], Conversation]
