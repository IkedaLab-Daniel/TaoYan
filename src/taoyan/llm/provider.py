"""The only code that knows about Groq. To use another provider, change `make_chat` and `_problem`."""
from __future__ import annotations

import time
from collections.abc import Callable

import groq
from langchain_core.language_models import BaseChatModel
from langchain_groq import ChatGroq
from pydantic import BaseModel

from taoyan.llm.settings import LlmSettings
from taoyan.llm.throttle import Throttle

_TIMEOUT = 30.0
_MAX_RETRY_WAIT = 60.0
_CHARS_PER_TOKEN = 3        # low on purpose, so that estimates are high
_NOT_IN_FORM = ("json_validate_failed", "tool_use_failed")


class ModelUnavailable(Exception):
    """No answer can be had now. The text is fixed, and never holds the key or the provider's message."""


class InvalidAnswer(Exception):
    """The model answered, but not in the form that was asked for."""


def make_chat(settings: LlmSettings, max_tokens: int, effort: str) -> BaseChatModel:
    return ChatGroq(model=settings.model, api_key=settings.api_key, max_tokens=max_tokens, temperature=0,
                    reasoning_effort=effort, max_retries=0, timeout=_TIMEOUT)


class Model:
    """Asks for typed answers, within the limits per run and per minute."""

    def __init__(self, settings: LlmSettings, chat_factory: Callable[[int, str], BaseChatModel] | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 throttle: Throttle | None = None, effort: str = "low") -> None:
        self._settings = settings
        self._chat = chat_factory or (lambda max_tokens, effort: make_chat(settings, max_tokens, effort))
        self._sleep = sleep
        self._effort = effort
        self._throttle = throttle or Throttle(settings.requests_per_minute, settings.tokens_per_minute, sleep, clock)
        self.calls_left = settings.calls_per_run

    def fresh(self, effort: str = "low") -> Model:
        """The same model for another run: a new count of calls, and still the same limits per minute. `effort` is how
        long it thinks."""
        return Model(self._settings, self._chat, self._sleep, throttle=self._throttle, effort=effort)

    def ask[T: BaseModel](self, system: str, user: str, schema: type[T], max_output: int, strict: bool = False) -> T:
        """Without `strict` the model may leave out parts of the answer. With it none is missing, but an answer with lists
        fails too often: in 3 of 8 summaries a real model forgot a quote, and Groq refused them."""
        try:
            return self._call(system, user, schema, max_output, strict)
        except groq.RateLimitError as e:
            wait = _retry_after(e)
        if wait is None or self.calls_left <= 0:
            raise ModelUnavailable("Groq's limit is used up")
        self._sleep(wait)
        try:
            return self._call(system, user, schema, max_output, strict)
        except groq.RateLimitError:
            raise ModelUnavailable("Groq's limit is used up") from None

    def _call[T: BaseModel](self, system: str, user: str, schema: type[T], max_output: int, strict: bool) -> T:
        if self.calls_left <= 0:
            raise ModelUnavailable("this run has used all its model calls")
        estimate = (len(system) + len(user)) // _CHARS_PER_TOKEN + max_output
        self._throttle.wait_for(estimate)
        self.calls_left -= 1
        used = estimate
        form = {"method": "json_schema", "strict": True} if strict else {"method": "function_calling"}
        try:
            chat = self._chat(max_output, self._effort).with_structured_output(schema, include_raw=True, **form)
            answer = chat.invoke([("system", system), ("user", user)])
            used = (getattr(answer["raw"], "usage_metadata", None) or {}).get("total_tokens") or estimate
        except groq.RateLimitError:
            raise
        except Exception as e:
            raise _problem(e, self._settings.model) from None
        finally:
            self._throttle.record(used)
        if not isinstance(answer["parsed"], schema) or _is_cut_off(answer["raw"]):
            raise InvalidAnswer("the model's answer was not in the expected form")
        return answer["parsed"]


def _is_cut_off(raw: object) -> bool:
    """Whether there was no room for the whole answer. LangChain closes it then, as if it were whole."""
    return (getattr(raw, "response_metadata", None) or {}).get("finish_reason") == "length"


def _retry_after(e: groq.RateLimitError) -> float | None:
    """How long Groq says to wait, or None if it is unknown or too long to be worth it."""
    try:
        wait = float(e.response.headers.get("retry-after", ""))
    except ValueError:
        return None
    return wait if 0 <= wait <= _MAX_RETRY_WAIT else None       # also refuses NaN


def _problem(e: Exception, model: str) -> Exception:
    if isinstance(e, groq.BadRequestError) and _code(e) in _NOT_IN_FORM:
        return InvalidAnswer("the model's answer was not in the expected form")
    if isinstance(e, (groq.AuthenticationError, groq.PermissionDeniedError)):
        return ModelUnavailable("Groq rejected the API key")
    if isinstance(e, groq.NotFoundError):
        return ModelUnavailable(f"Groq does not offer the model {model}")
    if isinstance(e, groq.APIConnectionError):      # includes timeouts
        return ModelUnavailable("Groq could not be reached")
    if isinstance(e, groq.APIStatusError):
        return ModelUnavailable("Groq is having trouble" if e.status_code >= 500 else "Groq refused the request")
    return ModelUnavailable("the model stopped unexpectedly")


def _code(e: groq.APIStatusError) -> object:
    error = e.body.get("error") if isinstance(e.body, dict) else None
    return error.get("code") if isinstance(error, dict) else None
