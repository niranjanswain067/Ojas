"""
llama-cpp-python back-end for the Ojas LLM client.

Loads a GGUF model file via llama-cpp-python, enforces one-generation-at-a-
time thread safety, and exposes the LLMClient interface.

Usage
-----
    from backend.app.llm.llama_cpp_client import LlamaCppClient
    client = LlamaCppClient()          # loads model from settings
    text   = client.generate("Hello")
    for tok in client.stream("Hello"):
        print(tok, end="", flush=True)
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from backend.app.llm.client import (
    LLMClient,
    ToolTurnResponse,
    parse_tool_calls_from_message,
)
from backend.app.config import get_settings

logger = logging.getLogger(__name__)

# Project root — used to resolve relative model paths
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


class LlamaCppClient(LLMClient):
    """
    Concrete LLMClient that wraps llama-cpp-python's Llama class.

    Thread safety
    -------------
    llama.cpp is not thread-safe for simultaneous inferences.  A single
    threading.Lock ensures only one call to generate() or stream() runs at a
    time.  Callers that arrive while the lock is held will block until the
    current generation finishes.
    """

    def __init__(self) -> None:
        self._llm = None                  # llama_cpp.Llama instance
        self._lock = threading.Lock()     # one inference at a time
        self._model_name: str = ""
        self._model_path_used: str = ""
        self._load_time_seconds: float = 0.0
        self._last_error: str | None = None
        self._context_size: int = 0

        self._load_model()

    # ------------------------------------------------------------------
    # Model loading
    # ------------------------------------------------------------------

    def _load_model(self) -> None:
        """
        Load the GGUF model from the path specified in settings.
        On any error: log the exception, set _last_error, leave _llm = None.
        This method never raises so the app can start even without a model.
        """
        settings = get_settings()
        model_path_str = settings.model_path

        # Resolve relative paths against the project root
        model_path = Path(model_path_str)
        if not model_path.is_absolute():
            model_path = _PROJECT_ROOT / model_path

        self._model_path_used = str(model_path)
        self._model_name = model_path.name

        if not model_path.exists():
            self._last_error = f"Model file not found: {model_path}"
            logger.error(self._last_error)
            return

        try:
            # Import here so the rest of the module can be imported even if
            # llama-cpp-python is not installed (surfaces a clear ImportError).
            from llama_cpp import Llama  # type: ignore[import]

            logger.info("Loading model: %s", model_path)
            t0 = time.perf_counter()

            try:
                self._llm = Llama(
                    model_path=str(model_path),
                    n_ctx=settings.n_ctx,
                    n_threads=settings.n_threads,
                    n_threads_batch=settings.n_threads,
                    n_batch=settings.n_batch,
                    n_ubatch=min(512, settings.n_batch),
                    n_gpu_layers=settings.n_gpu_layers,
                    flash_attn=True,
                    no_perf=True,
                    verbose=False,
                )
            except Exception:
                self._llm = Llama(
                    model_path=str(model_path),
                    n_ctx=settings.n_ctx,
                    n_threads=settings.n_threads,
                    n_threads_batch=settings.n_threads,
                    n_batch=settings.n_batch,
                    n_gpu_layers=settings.n_gpu_layers,
                    verbose=False,
                )

            try:
                from llama_cpp import LlamaRAMCache  # type: ignore[import]

                self._llm.set_cache(LlamaRAMCache(capacity_bytes=256 * 1024 * 1024))
                logger.info("Prompt prefix KV cache enabled (256 MB RAM).")
            except Exception as cache_exc:
                logger.debug("LlamaRAMCache unavailable: %s", cache_exc)

            self._load_time_seconds = time.perf_counter() - t0
            self._context_size = settings.n_ctx
            self._last_error = None

            logger.info(
                "Model loaded in %.2f s  (ctx=%d, threads=%d, gpu_layers=%d)",
                self._load_time_seconds,
                settings.n_ctx,
                settings.n_threads,
                settings.n_gpu_layers,
            )

        except ImportError:
            self._last_error = (
                "llama-cpp-python is not installed. "
                "Run: pip install llama-cpp-python"
            )
            logger.error(self._last_error)

        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            logger.exception("Failed to load model from %s", model_path)

    # ------------------------------------------------------------------
    # LLMClient interface
    # ------------------------------------------------------------------

    def is_loaded(self) -> bool:
        return self._llm is not None

    def get_info(self) -> dict:
        return {
            "backend": "llama_cpp",
            "model_name": self._model_name,
            "model_path": self._model_path_used,
            "load_time_seconds": round(self._load_time_seconds, 3),
            "context_size": self._context_size,
            "last_error": self._last_error,
        }

    def generate(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> str:
        """
        Blocking text generation.  Acquires the inference lock, calls
        create_chat_completion, and returns the assistant reply as a string.
        Returns an empty string if the model is not loaded or an error occurs.
        """
        if not self.is_loaded():
            logger.warning("generate() called but model is not loaded.")
            return ""

        stop = stop or []

        with self._lock:
            try:
                response = self._llm.create_chat_completion(  # type: ignore[union-attr]
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=max_tokens,
                    temperature=temperature,
                    repeat_penalty=1.15,
                    stop=stop,
                    stream=False,
                )
                content: str = response["choices"][0]["message"]["content"] or ""
                return content.strip()

            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("generate() failed")
                return ""

    def stream(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> Iterator[str]:
        """
        Streaming token generator.  Acquires the inference lock and yields
        individual token strings as the model produces them.

        Note: the lock is held for the ENTIRE duration of streaming.  This
        means a second caller will block until the stream is exhausted or the
        generator is garbage-collected.  For Ojas's single-user, single-task
        design this is the correct behaviour.
        """
        if not self.is_loaded():
            logger.warning("stream() called but model is not loaded.")
            return

        stop = stop or []

        with self._lock:
            try:
                response_iter = self._llm.create_chat_completion(  # type: ignore[union-attr]
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stop=stop,
                    stream=True,
                )

                for chunk in response_iter:
                    delta = chunk["choices"][0].get("delta", {})
                    token = delta.get("content", "")
                    if token:
                        yield token

            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("stream() failed")
                return

    # ------------------------------------------------------------------
    # Override generate_with_system to use the native chat API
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
        Use llama.cpp's native chat-completion format with separate system
        and user message roles instead of a manually formatted string.
        """
        if not self.is_loaded():
            logger.warning("generate_with_system() called but model is not loaded.")
            return ""

        stop = stop or []

        with self._lock:
            try:
                response = self._llm.create_chat_completion(  # type: ignore[union-attr]
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user",   "content": user},
                    ],
                    max_tokens=max_tokens,
                    temperature=temperature,
                    repeat_penalty=1.15,
                    stop=stop,
                    stream=False,
                )
                content: str = response["choices"][0]["message"]["content"] or ""
                return content.strip()

            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("generate_with_system() failed")
                return ""

    def stream_with_system(
        self,
        system: str,
        user: str,
        max_tokens: int = 512,
        temperature: float = 0.2,
        stop: list[str] | None = None,
    ) -> Iterator[str]:
        """
        Use llama.cpp's native chat-completion streaming with separate system
        and user message roles, yielding tokens as they are produced.
        """
        if not self.is_loaded():
            logger.warning("stream_with_system() called but model is not loaded.")
            return

        stop = stop or []

        with self._lock:
            try:
                response_iter = self._llm.create_chat_completion(  # type: ignore[union-attr]
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user",   "content": user},
                    ],
                    max_tokens=max_tokens,
                    temperature=temperature,
                    repeat_penalty=1.15,
                    stop=stop,
                    stream=True,
                )

                for chunk in response_iter:
                    delta = chunk["choices"][0].get("delta", {})
                    token = delta.get("content", "")
                    if token:
                        yield token

            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("stream_with_system() failed")
                return

    def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 2048,
        temperature: float = 0.1,
        on_token: Callable[[str], None] | None = None,
    ) -> ToolTurnResponse:
        """
        Run one tool-calling chat turn via llama.cpp `create_chat_completion`.
        Streams text tokens live via `on_token` when provided, and falls back
        gracefully to `<tool_call>` prompt mode if the GGUF chat template
        rejects native `tools` arguments.
        """
        if not self.is_loaded():
            logger.warning("generate_with_tools() called but model is not loaded.")
            return ToolTurnResponse(content="Model is not loaded.")

        def _run_stream_or_blocking(call_kwargs: dict[str, Any]) -> dict[str, Any]:
            if on_token is None:
                resp = self._llm.create_chat_completion(**call_kwargs)  # type: ignore[union-attr]
                return resp["choices"][0]["message"]

            stream_kwargs = {**call_kwargs, "stream": True}
            content_parts: list[str] = []
            tc_accum: dict[int, dict[str, Any]] = {}
            suppress_stream = False

            for chunk in self._llm.create_chat_completion(**stream_kwargs):  # type: ignore[union-attr]
                delta = chunk["choices"][0].get("delta", {})
                tok = delta.get("content") or ""
                if tok:
                    content_parts.append(tok)
                    joined_so_far = "".join(content_parts)
                    if "<tool_call>" in joined_so_far:
                        suppress_stream = True
                    if not suppress_stream:
                        on_token(tok)

                for tc_delta in delta.get("tool_calls") or []:
                    idx = int(tc_delta.get("index", 0))
                    entry = tc_accum.setdefault(
                        idx,
                        {"id": tc_delta.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if tc_delta.get("id"):
                        entry["id"] = tc_delta["id"]
                    fn = tc_delta.get("function") or {}
                    if fn.get("name"):
                        entry["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        entry["function"]["arguments"] += fn["arguments"]

            msg_out: dict[str, Any] = {"content": "".join(content_parts)}
            if tc_accum:
                msg_out["tool_calls"] = [tc_accum[k] for k in sorted(tc_accum)]
            return msg_out

        with self._lock:
            try:
                tool_names = [t.get("function", {}).get("name", "") for t in tools if isinstance(t, dict)]
                augmented_msgs = list(messages)
                if tools and augmented_msgs and augmented_msgs[0].get("role") == "system":
                    hint = (
                        "\n\nAvailable tools: "
                        f"{', '.join(n for n in tool_names if n)}. "
                        'To call a tool, emit: <tool_call>{"name": "<tool_name>", "arguments": {<args>}}</tool_call>'
                    )
                    if "To call a tool, emit:" not in str(augmented_msgs[0].get("content", "")):
                        augmented_msgs[0] = {
                            **augmented_msgs[0],
                            "content": f"{augmented_msgs[0].get('content', '')}{hint}",
                        }

                kwargs: dict[str, Any] = {
                    "messages": augmented_msgs,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "repeat_penalty": 1.15,
                    "stop": ["Available tools:", "### TOOL CALL FORMAT"],
                    "stream": False,
                }
                if tools:
                    kwargs["tools"] = tools
                    kwargs["tool_choice"] = "auto"

                msg = _run_stream_or_blocking(kwargs)
                return parse_tool_calls_from_message(msg)
            except Exception as exc:
                logger.warning(
                    "Native create_chat_completion(tools=...) failed (%s); falling back to <tool_call> prompt mode.",
                    exc,
                )
                try:
                    tool_desc = json.dumps(tools, indent=2)
                    fallback_msgs: list[dict[str, Any]] = []
                    for m in messages:
                        role = m.get("role", "user")
                        if role == "tool":
                            tname = m.get("name") or "tool"
                            fallback_msgs.append(
                                {
                                    "role": "user",
                                    "content": f"[TOOL RESULT ({tname})]:\n{m.get('content', '')}",
                                }
                            )
                        elif role == "assistant" and m.get("tool_calls"):
                            tc_json = json.dumps(m.get("tool_calls"))
                            text = str(m.get("content") or "").strip()
                            combined = f"{text}\n{tc_json}".strip()
                            fallback_msgs.append({"role": "assistant", "content": combined})
                        else:
                            fallback_msgs.append({"role": role, "content": str(m.get("content") or "")})

                    instruction = (
                        "\n\n### AVAILABLE TOOLS\n"
                        "To call a tool, respond ONLY with:\n"
                        '<tool_call>{"name": "<tool_name>", "arguments": {<args>}}</tool_call>\n'
                        f"Tools JSON:\n{tool_desc}"
                    )
                    if fallback_msgs and fallback_msgs[0].get("role") == "system":
                        fallback_msgs[0] = {
                            **fallback_msgs[0],
                            "content": f"{fallback_msgs[0].get('content', '')}{instruction}",
                        }
                    else:
                        fallback_msgs.insert(0, {"role": "system", "content": instruction.strip()})

                    msg = _run_stream_or_blocking(
                        {
                            "messages": fallback_msgs,
                            "max_tokens": max_tokens,
                            "temperature": temperature,
                            "stream": False,
                        }
                    )
                    return parse_tool_calls_from_message(msg)
                except Exception as fallback_exc:
                    self._last_error = f"{type(fallback_exc).__name__}: {fallback_exc}"
                    logger.exception("generate_with_tools() fallback failed")
                    return ToolTurnResponse(content=f"LLM tool turn error: {fallback_exc}")


