"""Backend for any OpenAI-compatible chat API.

Covers the free options: Google Gemini, Groq, OpenRouter, and local Ollama.
"""

from __future__ import annotations

import json

from openai import BadRequestError, OpenAI

from .base import Conversation, ModelTurn, ToolCall, ToolResult, ToolSpec

MAX_TOOL_JSON_RETRIES = 3


def _error_body(e: BadRequestError) -> dict:
    body = e.body if isinstance(e.body, dict) else {}
    inner = body.get("error", body)
    return inner if isinstance(inner, dict) else body


# Provider errors that mean "the model produced something malformed", not "your
# request is wrong". The model can fix these if we tell it what went wrong.
FEEDBACK = {
    # A tool call whose arguments weren't valid JSON.
    "tool_use_failed": (
        "Your last tool call was rejected because its arguments were not valid JSON",
        "Check the quotes and brackets, then make the tool call again.",
    ),
    # A reply the provider couldn't parse at all, e.g. a tool call written as plain text.
    "output_parse_failed": (
        "Your last reply could not be parsed",
        "To take an action, make a real tool call instead of describing it in text.",
    ),
}


def _recoverable_code(e: BadRequestError) -> str | None:
    for code in (getattr(e, "code", None), _error_body(e).get("code")):
        if code in FEEDBACK:
            return code
    return None


def _failed_generation(e: BadRequestError) -> str:
    value = _error_body(e).get("failed_generation")
    return value if isinstance(value, str) else ""


class OpenAICompatConversation(Conversation):
    def __init__(
        self,
        system: str,
        tools: list[ToolSpec],
        *,
        model: str,
        base_url: str,
        api_key: str | None,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> None:
        self.model = model
        # Free tiers rate-limit hard; the SDK retries 429s with backoff.
        self._client = OpenAI(
            base_url=base_url, api_key=api_key or "not-needed", max_retries=6, timeout=300
        )
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]
        self._messages: list[dict] = [{"role": "system", "content": system}]
        self.tool_json_retries = 0
        self._trimmed: set[str] = set()

    def add_user_message(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def _create(self):
        """Call the API, retrying when the provider rejects malformed model output.

        Some providers (e.g. Groq) validate the model's output server-side and
        return a 400 (`tool_use_failed`, `output_parse_failed`) instead of passing
        it through. Models tend to repeat the same mistake if simply resampled,
        so we show the model what it generated and ask it to try again.
        """
        for attempt in range(MAX_TOOL_JSON_RETRIES + 1):
            try:
                return self._client.chat.completions.create(
                    model=self.model,
                    messages=self._messages,
                    tools=self._tools,
                    tool_choice="auto",
                    max_tokens=self._max_tokens,
                    temperature=self._temperature if attempt == 0 else max(self._temperature, 0.7),
                )
            except BadRequestError as e:
                code = _recoverable_code(e)
                if code is None or attempt == MAX_TOOL_JSON_RETRIES:
                    raise
                self.tool_json_retries += 1
                problem, advice = FEEDBACK[code]
                bad = _failed_generation(e)
                self._messages.append({
                    "role": "user",
                    "content": f"[harness] {problem}" + (f":\n{bad[:1500]}\n" if bad else ".\n") + advice,
                })

    def next_turn(self) -> ModelTurn:
        resp = self._create()
        choice = resp.choices[0]
        msg = choice.message

        tool_calls: list[ToolCall] = []
        history_calls: list[dict] = []
        for tc in msg.tool_calls or []:
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args)
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
                err = None
            except (json.JSONDecodeError, ValueError) as e:
                args, err = {}, f"Could not parse tool arguments as JSON: {e}"
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args, parse_error=err))

            entry = {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": raw_args},
            }
            # Keep provider extras (e.g. Gemini's thought signatures) so they round-trip.
            entry.update(tc.model_extra or {})
            history_calls.append(entry)

        history_msg: dict = {"role": "assistant", "content": msg.content or ""}
        if history_calls:
            history_msg["tool_calls"] = history_calls
        self._messages.append(history_msg)

        if tool_calls:
            stop = "tool_use"
        elif choice.finish_reason == "length":
            stop = "max_tokens"
        elif choice.finish_reason == "content_filter":
            stop = "refusal"
        else:
            stop = "end"

        usage = resp.usage
        return ModelTurn(
            text=msg.content or "",
            tool_calls=tool_calls,
            stop_reason=stop,
            input_tokens=(usage.prompt_tokens or 0) if usage else 0,
            output_tokens=(usage.completion_tokens or 0) if usage else 0,
        )

    TRIM_OVER_CHARS = 800  # outputs longer than this get shortened once they're old
    TRIM_KEEP_CHARS = 300

    def compact(self, keep_last: int) -> None:
        """Every request re-sends the whole history, so long old outputs (whole files,
        test logs) cost tokens on every later step. Keep their start and a note instead."""
        tool_msgs = [m for m in self._messages if m.get("role") == "tool"]
        old = tool_msgs[:-keep_last] if keep_last else tool_msgs
        for m in old:
            content = m.get("content") or ""
            # Tracked by call id: extra keys in a message would be sent to the provider.
            if len(content) > self.TRIM_OVER_CHARS and m["tool_call_id"] not in self._trimmed:
                m["content"] = (
                    content[: self.TRIM_KEEP_CHARS]
                    + f"\n[... {len(content) - self.TRIM_KEEP_CHARS} more characters trimmed to save space;"
                    " run the tool again if you need them ...]"
                )
                self._trimmed.add(m["tool_call_id"])

    def add_tool_results(self, results: list[ToolResult]) -> None:
        for r in results:
            content = f"ERROR: {r.content}" if r.is_error else r.content
            self._messages.append({"role": "tool", "tool_call_id": r.call_id, "content": content})
