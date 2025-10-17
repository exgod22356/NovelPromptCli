"""OpenAI-compatible API client wrapper."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, Generator, Iterable, Optional

import httpx

from .logging_utils import DEFAULT_LOGGER_NAME


class APIError(RuntimeError):
    """Raised when the OpenAI-compatible API returns an error."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class CompletionResponse:
    text: str
    raw: Dict[str, Any]
    model: str
    finish_reason: Optional[str] = None
    usage: Optional[Dict[str, Any]] = None


@dataclass
class StreamChunk:
    text: str
    finish_reason: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None


class OpenAIClient:
    """Simplified client for OpenAI-compatible endpoints."""

    def __init__(
        self,
        api_key: str,
        api_base: str,
        timeout: int = 60,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        if not api_key:
            raise APIError("API key is required. Set NOVELPROMPT_API_KEY or configure via config set api_key <key>.")
        self.api_key = api_key
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout
        merged_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if headers:
            merged_headers.update(headers)
        self._client = httpx.Client(base_url=self.api_base, headers=merged_headers, timeout=timeout)
        self._logger = logging.getLogger(DEFAULT_LOGGER_NAME)

    # ------------------------------------------------------------------
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "OpenAIClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------
    def _request(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._log_event("request", endpoint, payload, label="payload")
        try:
            response = self._client.post(endpoint, json=payload)
        except httpx.RequestError as exc:
            self._log_event("request_error", endpoint, str(exc), label="error", level=logging.ERROR)
            raise APIError(f"Network error contacting API: {exc}") from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = self._extract_error_message(exc.response)
            self._log_event(
                "response_error",
                endpoint,
                {"status_code": exc.response.status_code, "detail": detail},
                label="payload",
                level=logging.ERROR,
            )
            raise APIError(detail, status_code=exc.response.status_code) from exc
        try:
            data = response.json()
        except json.JSONDecodeError:
            self._log_event("response_decode_error", endpoint, response.text, label="body", level=logging.ERROR)
            raise
        self._log_event("response", endpoint, data, label="payload")
        return data

    def _stream_request(
        self, endpoint: str, payload: Dict[str, Any], mode: str
    ) -> Generator[StreamChunk, None, None]:
        self._log_event("stream_request", endpoint, payload, label="payload")
        try:
            stream_ctx = self._client.stream("POST", endpoint, json=payload)
        except httpx.RequestError as exc:
            self._log_event("stream_request_error", endpoint, str(exc), label="error", level=logging.ERROR)
            raise APIError(f"Network error contacting API: {exc}") from exc

        with stream_ctx as response:
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = self._extract_error_message(exc.response)
                self._log_event(
                    "stream_response_error",
                    endpoint,
                    {"status_code": exc.response.status_code, "detail": detail},
                    label="payload",
                    level=logging.ERROR,
                )
                raise APIError(detail, status_code=exc.response.status_code) from exc

            stream_completed = False
            for line in response.iter_lines():
                if not line:
                    continue
                if line.startswith("data: "):
                    data = line.removeprefix("data: ").strip()
                else:
                    data = line.strip()
                if data == "[DONE]" or data == "{\"done\":true}":
                    self._log_event("stream_complete", endpoint)
                    stream_completed = True
                    break
                try:
                    event_payload = json.loads(data)
                except json.JSONDecodeError:
                    self._log_event("stream_chunk_decode_error", endpoint, data, label="raw", level=logging.WARNING)
                    continue
                self._log_event("stream_chunk", endpoint, event_payload, label="payload")
                chunk_text, finish_reason = self._extract_stream_text(event_payload, mode=mode)
                if chunk_text is not None:
                    yield StreamChunk(text=chunk_text, finish_reason=finish_reason, raw=event_payload)
            if not stream_completed:
                self._log_event("stream_complete", endpoint)

    # ------------------------------------------------------------------
    def generate(
        self,
        messages: Iterable[Dict[str, Any]],
        model: str,
        stream: bool = False,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> CompletionResponse | Generator[StreamChunk, None, None]:
        payload = {
            "model": model,
            "messages": list(messages),
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if extra:
            payload.update(extra)

        endpoint = self._resolve_endpoint(model, mode="chat")
        if stream:
            return self._stream_request(endpoint, {**payload, "stream": True}, mode="chat")
        data = self._request(endpoint, payload)
        text = self._extract_text(data)
        finish_reason = self._extract_finish_reason(data)
        usage = data.get("usage")
        return CompletionResponse(text=text, raw=data, model=model, finish_reason=finish_reason, usage=usage)

    def generate_completion(
        self,
        prompt: str,
        model: str,
        stream: bool = False,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> CompletionResponse | Generator[StreamChunk, None, None]:
        payload = {
            "model": model,
            "prompt": prompt,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if extra:
            payload.update(extra)

        endpoint = self._resolve_endpoint(model, mode="completion")
        if stream:
            return self._stream_request(endpoint, {**payload, "stream": True}, mode="completion")
        data = self._request(endpoint, payload)
        text = self._extract_completion_text(data)
        finish_reason = self._extract_finish_reason(data)
        usage = data.get("usage")
        return CompletionResponse(text=text, raw=data, model=model, finish_reason=finish_reason, usage=usage)

    # ------------------------------------------------------------------
    def _resolve_endpoint(self, model: str, mode: str) -> str:
        if mode == "chat":
            return "/chat/completions"
        if mode == "completion":
            return "/completions"
        raise ValueError(f"Unknown mode: {mode}")

    @staticmethod
    def _extract_text(data: Dict[str, Any]) -> str:
        choices = data.get("choices", [])
        if not choices:
            return ""
        parts = []
        for choice in choices:
            delta = choice.get("message", {}).get("content")
            if delta:
                parts.append(delta)
        return "".join(parts)

    @staticmethod
    def _extract_completion_text(data: Dict[str, Any]) -> str:
        choices = data.get("choices", [])
        if not choices:
            return ""
        return "".join(choice.get("text", "") for choice in choices)

    @staticmethod
    def _extract_finish_reason(data: Dict[str, Any]) -> Optional[str]:
        choices = data.get("choices", [])
        for choice in choices:
            reason = choice.get("finish_reason")
            if reason:
                return reason
        return None

    @staticmethod
    def _extract_stream_text(payload: Dict[str, Any], mode: str) -> tuple[Optional[str], Optional[str]]:
        choices = payload.get("choices", [])
        if not choices:
            return None, None
        text = ""
        finish_reason = None
        for choice in choices:
            if mode == "chat":
                delta = choice.get("delta") or {}
                if "content" in delta:
                    text += delta["content"]
            else:
                fragment = choice.get("text")
                if fragment:
                    text += fragment
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
        return text or None, finish_reason

    @staticmethod
    def _extract_error_message(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except json.JSONDecodeError:
            return f"HTTP {response.status_code}: {response.text}"
        if isinstance(payload, dict):
            if "error" in payload and isinstance(payload["error"], dict):
                message = payload["error"].get("message")
                if message:
                    return f"HTTP {response.status_code}: {message}"
            if "message" in payload:
                return f"HTTP {response.status_code}: {payload['message']}"
        return f"HTTP {response.status_code}: {response.text}"

    def _log_event(
        self,
        kind: str,
        endpoint: str,
        content: Any | None = None,
        *,
        label: str = "data",
        level: int = logging.INFO,
    ) -> None:
        if content is None:
            self._logger.log(level, "openai.%s endpoint=%s", kind, endpoint)
            return
        formatted = self._format_for_log(content)
        self._logger.log(level, "openai.%s endpoint=%s %s=%s", kind, endpoint, label, formatted)

    @staticmethod
    def _format_for_log(content: Any) -> str:
        if isinstance(content, bytes):
            return content.decode("utf-8", errors="replace")
        if isinstance(content, str):
            return content
        try:
            return json.dumps(content, ensure_ascii=False)
        except (TypeError, ValueError):
            return repr(content)


def infer_mode(model: str | None) -> str:
    """Infer API mode (chat vs completion) from model name."""

    if not model:
        return "chat"
    lowered = model.lower()
    if lowered.startswith("text-") or lowered.startswith("code-"):
        return "completion"
    if "instruct" in lowered or lowered.startswith("gpt-3") and "turbo" not in lowered:
        return "completion"
    return "chat"
