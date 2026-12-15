"""
Abstract LLM client interface for Ojas.

All LLM back-ends (llama.cpp, future OpenAI-compatible servers, etc.) must
implement this interface so the rest of the codebase stays back-end agnostic.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import json
import re
from typing import Any, Callable, Iterator
import uuid


@dataclass
class ToolCallRequest:
    """Normalized tool invocation emitted by an LLM turn."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolTurnResponse:
    """Normalized assistant turn containing text content and/or tool calls."""

    content: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)


def _safe_parse_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args.strip() or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def parse_tool_calls_from_message(message: dict[str, Any]) -> ToolTurnResponse:
    """
    Parse structured OpenAI-style `tool_calls` OR Qwen/Hermes `<tool_call>{...}</tool_call>`
    / fenced JSON tool calls from an assistant message dict.
    """
    raw_content = str(message.get("content") or "").strip()
    parsed_calls: list[ToolCallRequest] = []

    raw_tc_list = message.get("tool_calls") or []
    if isinstance(raw_tc_list, list):
        for tc in raw_tc_list:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            name = str(fn.get("name") or tc.get("name") or "").strip()
            if name:
                parsed_calls.append(
                    ToolCallRequest(
                        id=str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                        name=name,
                        arguments=_safe_parse_args(fn.get("arguments", tc.get("arguments"))),
                    )
                )

    cleaned_content = raw_content
    if not parsed_calls and raw_content:
        # 1. Qwen/Hermes <tool_call>...</tool_call> tags
        xml_matches = list(re.finditer(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", raw_content, re.DOTALL))
        for m in xml_matches:
            try:
                obj = json.loads(m.group(1))
                name = str(obj.get("name") or obj.get("tool") or "").strip()
                if name:
                    parsed_calls.append(
                        ToolCallRequest(
                            id=f"call_{uuid.uuid4().hex[:8]}",
                            name=name,
                            arguments=_safe_parse_args(obj.get("arguments", obj.get("parameters", {}))),
                        )
                    )
            except Exception:
                continue
        if xml_matches:
            cleaned_content = re.sub(r"<tool_call>.*?</tool_call>", "", raw_content, flags=re.DOTALL).strip()

        # 2. Fallback: fenced JSON block or raw JSON {"name": "...", "arguments": {...}}
        if not parsed_calls:
            for fence in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", raw_content, re.DOTALL):
                try:
                    obj = json.loads(fence.group(1))
                    name = str(obj.get("name") or obj.get("tool") or "").strip()
                    if name and ("arguments" in obj or "parameters" in obj):
                        parsed_calls.append(
                            ToolCallRequest(
                                id=f"call_{uuid.uuid4().hex[:8]}",
                                name=name,
                                arguments=_safe_parse_args(obj.get("arguments", obj.get("parameters", {}))),
                            )
                        )
                        cleaned_content = cleaned_content.replace(fence.group(0), "").strip()
                except Exception:
                    continue

            if not parsed_calls and raw_content.startswith("{") and raw_content.endswith("}"):
                try:
                    obj = json.loads(raw_content)
                    name = str(obj.get("name") or obj.get("tool") or "").strip()
                    if name and ("arguments" in obj or "parameters" in obj):
                        parsed_calls.append(
                            ToolCallRequest(
                                id=f"call_{uuid.uuid4().hex[:8]}",
                                name=name,
                                arguments=_safe_parse_args(obj.get("arguments", obj.get("parameters", {}))),
                            )
                        )
                        cleaned_content = ""
                except Exception:
                    pass

    return ToolTurnResponse(content=cleaned_content, tool_calls=parsed_calls)


class LLMClient(ABC):
    """
    Abstract base class for language-model clients.

    Every concrete implementation must provide:
    - generate()   — blocking full-response generation
    - stream()     — token-by-token streaming generator
    - is_loaded()  — health probe (False means the model is unavailable)
    - get_info()   — metadata dict for the health endpoint
    """

    # ------------------------------------------------------------------
    # Core API
    # ------------------------------------------------------------------

    @abstractmethod
    def generate(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> str:
        """
        Generate a completion for *prompt* and return the full response text.

        Parameters
        ----------
        prompt:      The user / system prompt string.
        max_tokens:  Maximum number of tokens to generate.
        temperature: Sampling temperature (0 = deterministic, 1 = creative).
        stop:        Optional list of stop sequences.

        Returns
        -------
        The generated text as a plain string (stripped of leading/trailing
        whitespace).  Returns an empty string on error.
        """

    @abstractmethod
    def stream(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> Iterator[str]:
        """
        Stream the completion for *prompt*, yielding one token string at a
        time as they are produced by the model.

        Parameters
        ----------
        Same as generate().

        Yields
        ------
        Individual token strings.  The caller is responsible for joining them.
        """

    @abstractmethod
    def is_loaded(self) -> bool:
        """
        Return True if the model is loaded and ready to generate.
        Return False if the model failed to load or has not been initialised.
        This method must never raise — it is used as a health probe.
        """

    @abstractmethod
    def get_info(self) -> dict:
        """
        Return a metadata dict for the health / status endpoint.

        Expected keys (all optional but recommended):
          model_name       (str)   — filename or display name of the model
          model_path       (str)   — resolved path used at load time
          load_time_seconds (float) — seconds taken to load the model
          context_size     (int)   — context window in tokens
          last_error       (str | None) — last exception message, if any
          backend          (str)   — e.g. "llama_cpp"
        """

    # ------------------------------------------------------------------
    # Convenience helpers (concrete, non-abstract)
    # ------------------------------------------------------------------

    def generate_with_system(
        self,
        system: str,
        user: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> str:
        """
        Convenience wrapper: format a system + user message pair into a
        simple prompt string and call generate().

        Concrete implementations that use a native chat API (e.g.
        create_chat_completion) can override this to pass the messages
        directly instead of building a string.
        """
        prompt = f"<|system|>\n{system}\n<|user|>\n{user}\n<|assistant|>\n"
        return self.generate(prompt, max_tokens=max_tokens,
                             temperature=temperature, stop=stop)

    def stream_with_system(
        self,
        system: str,
        user: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> Iterator[str]:
        """
        Stream completion for a system + user message pair, yielding one token
        string at a time.
        """
        prompt = f"<|system|>\n{system}\n<|user|>\n{user}\n<|assistant|>\n"
        yield from self.stream(prompt, max_tokens=max_tokens,
                               temperature=temperature, stop=stop)

    def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 2048,
        temperature: float = 0.1,
        on_token: Callable[[str], None] | None = None,
    ) -> ToolTurnResponse:
        """
        Execute a chat completion turn with tool definitions and return a
        normalized ToolTurnResponse. Concrete implementations can override
        this to use native tool-calling APIs.
        """
        tool_spec = json.dumps(tools, indent=2) if tools else "[]"
        history_lines = [
            f"Available tools (call by outputting <tool_call>{{\"name\": \"...\", \"arguments\": {{...}}}}</tool_call>):\n{tool_spec}"
        ]
        for msg in messages:
            role = msg.get("role", "user").upper()
            content = msg.get("content") or ""
            history_lines.append(f"[{role}]\n{content}")
        raw = self.generate(
            "\n\n".join(history_lines),
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return parse_tool_calls_from_message({"content": raw})


