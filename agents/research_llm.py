"""Fail over a single research model call while keeping each provider's schema binding."""

import json
import logging
import os
from contextvars import ContextVar

import httpx
from groq import APIConnectionError as GroqConnectionError
from openai import APIConnectionError as OpenAIConnectionError
from langchain_core.utils.json import parse_partial_json
from pydantic import ValidationError

from agents.llm_provider import get_llm, get_structured_output_llm

logger = logging.getLogger(__name__)

PROVIDER_KEYS = {
    "groq": ("GROQ_API_KEY",),
    "gemini": ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    "cerebras": ("CEREBRAS_API_KEY",),
}
UNAVAILABLE_STATUSES = {401, 402, 403, 404, 408, 429, 500, 502, 503, 504}

# LangGraph copies the context into its workers. Each worker records fallbacks
# in the same per-request set, with no state shared between research requests.
mock_calls: ContextVar[set[str] | None] = ContextVar("mock_calls", default=None)


def _provider_failure(error: BaseException | None) -> tuple[bool, int | None]:
    transport_failure = False
    while error is not None:
        if isinstance(error, (
            GroqConnectionError, OpenAIConnectionError, httpx.TransportError, TimeoutError,
        )):
            transport_failure = True
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        if isinstance(status, int) and status in UNAVAILABLE_STATUSES:
            return True, status
        error = error.__cause__
    return transport_failure, None


class EmptySummaryError(ValueError):
    pass


class ResearchLLM:
    def __init__(self, primary, schema=None):
        self.primary = primary
        self.schema = schema

    def with_structured_output(self, schema):
        return ResearchLLM(self.primary, schema)

    def stream_summary(self, prompt, publish):
        schema = json.dumps(self.schema.model_json_schema())
        prompt += (
            "\nReturn only one JSON object, with no Markdown fences. "
            "Write the executive_summary field first. Use this schema:\n" + schema
        )

        def generate(llm, _provider):
            raw = ""
            shown = ""
            try:
                for chunk in llm.stream(prompt):
                    raw += chunk.text
                    if not raw.strip():
                        continue
                    try:
                        partial = parse_partial_json(raw.lstrip())
                    except ValueError:
                        continue
                    summary = partial.get("executive_summary") if isinstance(partial, dict) else None
                    if isinstance(summary, str) and summary != shown:
                        shown = summary
                        publish(shown)
                report = self.schema.model_validate_json(raw)
                if not report.executive_summary.strip():
                    raise EmptySummaryError()
                if report.executive_summary != shown:
                    publish(report.executive_summary)
                return report
            except Exception:
                if shown:
                    publish("")
                raise

        return self._invoke_with_fallback(prompt, generate, retry_invalid_output=True)

    def invoke(self, messages):
        def generate(llm, provider):
            if self.schema:
                llm = get_structured_output_llm(llm, self.schema, provider=provider)
            return llm.invoke(messages)

        return self._invoke_with_fallback(messages, generate)

    def _invoke_with_fallback(self, messages, generate, *, retry_invalid_output=False):
        operation = self.schema.__name__ if self.schema else "memory"
        providers = () if self.primary == "mock" else (
            self.primary, *(provider for provider in PROVIDER_KEYS if provider != self.primary)
        )

        for provider in providers:
            has_key = any(os.getenv(key) for key in PROVIDER_KEYS[provider])
            # Gemini can also use ambient credentials through Vertex AI.
            if not has_key and (provider, self.primary) != ("gemini", "gemini"):
                continue

            try:
                llm = get_llm(
                    provider, timeout=12, max_retries=1 if provider == "gemini" else 0
                )
            except (ValueError, OpenAIConnectionError, GroqConnectionError) as error:
                _, status = _provider_failure(error)
                logger.warning(
                    "Research provider setup failed | provider=%s | step=%s | status_code=%s | error=%s",
                    provider, operation, status, type(error).__name__,
                )
                continue
            try:
                response = generate(llm, provider)
            except Exception as error:
                unavailable, status = _provider_failure(error)
                invalid_stream = retry_invalid_output and isinstance(
                    error, (ValidationError, EmptySummaryError)
                )
                if not unavailable and not invalid_stream:
                    raise
                logger.warning(
                    "Research provider unavailable | provider=%s | step=%s | status_code=%s | error=%s",
                    provider, operation, status, type(error).__name__,
                )
                continue

            if provider != self.primary:
                logger.info("Research fallback succeeded | provider=%s | step=%s", provider, operation)
            return response

        calls = mock_calls.get()
        if calls is not None:
            calls.add(operation)
        if self.primary != "mock":
            logger.warning("Research fell back to mock | step=%s", operation)
        llm = get_llm("mock")
        if self.schema:
            llm = llm.with_structured_output(self.schema)
        return llm.invoke(messages)
