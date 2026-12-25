import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import groq
import httpx
import pytest
from pydantic import BaseModel

from taoyan.agents.taoyan.front import Chat, InCharacter, Move, decide
from taoyan.llm.provider import InvalidAnswer, Model, ModelUnavailable, make_chat
from taoyan.llm.settings import LlmSettings

SETTINGS = LlmSettings("gsk_secret", "openai/gpt-oss-120b", 8, 100, 1_000_000)


class Pick(BaseModel):
    action: str


def api_error(kind, status, headers=None, body=None):
    request = httpx.Request("POST", "https://api.groq.com/x")
    return kind("said gsk_secret", response=httpx.Response(status, headers=headers, request=request), body=body)


class FakeChat:
    """Answers with each item of `script` in turn; an exception is raised."""

    def __init__(self, *script, tokens=100):
        self.script, self.tokens, self.asked, self.sizes, self.efforts = list(script), tokens, [], [], []

    def __call__(self, max_tokens, effort):
        self.sizes.append(max_tokens)
        self.efforts.append(effort)
        return self

    def with_structured_output(self, schema, *, include_raw, **form):
        assert include_raw
        return self

    def invoke(self, messages):
        self.asked.append(messages)
        answer = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(answer, BaseException):
            raise answer
        return {"raw": SimpleNamespace(usage_metadata={"total_tokens": self.tokens}), "parsed": answer,
                "parsing_error": None}


@pytest.fixture
def model(clock):
    def make(*script, settings=SETTINGS, **kw):
        chat = FakeChat(*script, **kw)
        m = Model(settings, chat, clock.sleep, clock.monotonic)
        return m, chat
    return make


def ask(m):
    return m.ask("sys", "user", Pick, 500)


def test_answer(model):
    m, chat = model(Pick(action="go"))
    assert ask(m) == Pick(action="go") and m.calls_left == 7
    assert chat.asked == [[("system", "sys"), ("user", "user")]] and chat.sizes == [500]


def test_call_limit(model):
    m, chat = model(Pick(action="go"))
    for _ in range(8):
        ask(m)
    with pytest.raises(ModelUnavailable, match="all its model calls"):
        ask(m)
    assert len(chat.asked) == 8


def test_real_usage_is_counted_for_the_minute(model, clock):
    m, _ = model(Pick(action="go"), settings=LlmSettings("k", "m", 8, 100, 1000), tokens=900)
    ask(m)
    ask(m)
    assert clock.elapsed == 60


def test_rate_limited_once_then_retried(model, clock):
    m, chat = model(api_error(groq.RateLimitError, 429, {"retry-after": "5"}), Pick(action="go"))
    assert ask(m).action == "go"
    assert clock.slept == [5.0] and m.calls_left == 6 and len(chat.asked) == 2


@pytest.mark.parametrize("wait", ["61", "86400", "soon", "-1", "nan", None])
def test_long_rate_limit(model, clock, wait):
    m, chat = model(api_error(groq.RateLimitError, 429, {"retry-after": wait} if wait else {}))
    with pytest.raises(ModelUnavailable, match="Groq's limit is used up"):
        ask(m)
    assert len(chat.asked) == 1 and clock.slept == []


def test_second_rate_limit(model):
    m, chat = model(api_error(groq.RateLimitError, 429, {"retry-after": "1"}))
    with pytest.raises(ModelUnavailable, match="limit is used up"):
        ask(m)
    assert len(chat.asked) == 2


REQUEST = httpx.Request("POST", "https://api.groq.com/x")


@pytest.mark.parametrize("error, text", [
    (api_error(groq.AuthenticationError, 401), "Groq rejected the API key"),
    (api_error(groq.PermissionDeniedError, 403), "Groq rejected the API key"),
    (api_error(groq.NotFoundError, 404), "Groq does not offer the model openai/gpt-oss-120b"),
    (api_error(groq.BadRequestError, 400), "Groq refused the request"),
    (api_error(groq.APIStatusError, 413), "Groq refused the request"),
    (api_error(groq.InternalServerError, 503), "Groq is having trouble"),
    (groq.APIConnectionError(request=REQUEST), "Groq could not be reached"),
    (groq.APITimeoutError(request=REQUEST), "Groq could not be reached"),
    (RuntimeError("gsk_secret"), "the model stopped unexpectedly"),
])
def test_failures_have_fixed_text(model, error, text):
    m, _ = model(error)
    with pytest.raises(ModelUnavailable) as e:
        ask(m)
    assert str(e.value) == text and "gsk_secret" not in repr(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__


def test_unparsable_answer(model):
    m, _ = model(None)
    with pytest.raises(InvalidAnswer):
        ask(m)


@pytest.mark.parametrize("code", ["json_validate_failed", "tool_use_failed"])
def test_an_answer_that_groq_refuses(model, code):
    m, _ = model(api_error(groq.BadRequestError, 400, body={"error": {"code": code}}))
    with pytest.raises(InvalidAnswer):
        ask(m)


# --- the real Groq client against a local stand-in for its API ---

@pytest.fixture
def groq_api(monkeypatch):
    api = SimpleNamespace(requests=[], reply=None)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            api.requests.append((self.path, self.headers["Authorization"], body))
            status, headers, data = api.reply
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    monkeypatch.setenv("GROQ_API_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    yield api
    server.shutdown()
    server.server_close()


def completion(answer, strict, end=None):
    """How Groq sends an answer that was asked for in the strict form, or else as a function to call."""
    called = [{"id": "c", "type": "function", "function": {"name": "Pick", "arguments": answer}}]
    return {"id": "x", "object": "chat.completion", "created": 1, "model": "m",
            "usage": {"prompt_tokens": 40, "completion_tokens": 2, "total_tokens": 42},
            "choices": [{"index": 0, "finish_reason": end or ("stop" if strict else "tool_calls"), "message": {
                "role": "assistant", "content": answer if strict else None} | ({} if strict else {"tool_calls": called})}]}


both_forms = pytest.mark.parametrize("strict", [False, True])


def real(clock):
    return Model(SETTINGS, None, clock.sleep, clock.monotonic)


@both_forms
def test_real_client_sends_and_parses(groq_api, clock, strict):
    groq_api.reply = (200, {}, completion('{"action": "go"}', strict))
    assert real(clock).ask("sys", "user", Pick, 500, strict) == Pick(action="go")
    [(path, key, body)] = groq_api.requests
    assert path.endswith("/chat/completions") and key == "Bearer gsk_secret"
    assert (body["model"], body["reasoning_effort"]) == ("openai/gpt-oss-120b", "low")
    assert 500 in (body.get("max_tokens"), body.get("max_completion_tokens"))
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert "gsk_secret" not in json.dumps(body)
    assert ("tools" in body, "response_format" in body) == (not strict, strict)


@pytest.mark.parametrize("character, parts", [("", Move), ("You are proud.", InCharacter)], ids=["plain", "character"])
def test_no_part_of_a_decision_can_be_left_out(groq_api, clock, character, parts):
    """A real model answered "hello" twice with a reply that had no text. As a function to call, it did so even when every
    part was required."""
    groq_api.reply = (200, {}, completion("{}", strict=True))
    assert decide(real(clock), Chat([("owner", "hello")]), [], character=character) is None
    form = groq_api.requests[0][2]["response_format"]["json_schema"]
    assert (form["name"], form["strict"], form["schema"]["additionalProperties"]) == ("Move", True, False)
    assert list(form["schema"]["required"]) == list(form["schema"]["properties"]) == list(parts.model_fields)


@both_forms
@pytest.mark.parametrize("answer", ['{"nope": 1}', "Hello!"])
def test_real_client_bad_answer(groq_api, clock, answer, strict):
    groq_api.reply = (200, {}, completion(answer, strict))
    with pytest.raises(InvalidAnswer):
        real(clock).ask("sys", "user", Pick, 500, strict)


@both_forms
@pytest.mark.parametrize("answer", ["", '{"action": "g'])
def test_an_answer_that_was_cut_off(groq_api, clock, answer, strict):
    """In the strict form, LangChain would close the second one, as if it were whole."""
    groq_api.reply = (200, {}, completion(answer, strict, end="length"))
    with pytest.raises(InvalidAnswer):
        real(clock).ask("sys", "user", Pick, 500, strict)


def test_real_client_does_not_retry_by_itself(groq_api, clock):
    groq_api.reply = (429, {"retry-after": "900"}, {"error": {"message": "slow down"}})
    with pytest.raises(ModelUnavailable, match="limit is used up"):
        ask(real(clock))
    assert len(groq_api.requests) == 1


def test_real_client_rejected_key(groq_api, clock):
    groq_api.reply = (401, {}, {"error": {"message": "Invalid API Key", "code": "invalid_api_key"}})
    with pytest.raises(ModelUnavailable, match="rejected the API key"):
        ask(real(clock))


def test_make_chat():
    chat = make_chat(SETTINGS, 500, "medium")
    assert (chat.max_tokens, chat.max_retries, chat.model_name) == (500, 0, "openai/gpt-oss-120b")
    assert "gsk_secret" not in repr(chat)


def test_fresh_counts_anew_but_shares_the_limit_per_minute(model, clock):
    m, chat = model(Pick(action="x"), settings=LlmSettings("k", "m", 2, 3, 1_000_000))
    ask(m), ask(m)
    with pytest.raises(ModelUnavailable):
        ask(m)
    other = m.fresh()
    assert (m.calls_left, other.calls_left) == (0, 2)
    ask(other)
    assert clock.slept == []
    ask(other)                              # the fourth within a minute
    assert clock.slept == [pytest.approx(60)] and len(chat.asked) == 4


def test_the_reasoning_effort_of_a_new_count(model):
    m, chat = model(Pick(action="go"))
    for one in (m, m.fresh("medium"), m.fresh("medium").fresh()):
        ask(one)
    assert chat.efforts == ["low", "medium", "low"]
