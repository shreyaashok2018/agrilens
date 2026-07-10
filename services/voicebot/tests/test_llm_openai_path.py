"""Tests for the OpenAI-format LLM path (anthropic/openai/groq/openrouter).

The provider client is faked — these verify the agentic loop mechanics:
tool-call execution, message threading, history conversion, and the forced
final answer when rounds run out.
"""

from types import SimpleNamespace

import pytest

import llm
from model_registry import MODELS
from session import Session


def _msg(content=None, tool_calls=None):
    return SimpleNamespace(content=content, tool_calls=tool_calls)


def _tool_call(call_id, name, arguments):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _response(message, prompt_tokens=100, completion_tokens=40):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens,
                              completion_tokens=completion_tokens),
    )


class _FakeClient:
    """Yields scripted responses and records every request payload."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)


@pytest.fixture
def groq_model(monkeypatch):
    monkeypatch.setenv("VOICEBOT_MODEL", "llama-3.1-8b")
    return MODELS["llama-3.1-8b"]


def test_direct_text_answer(monkeypatch, groq_model):
    fake = _FakeClient([_response(_msg(content="மழை வரும், தண்ணீர் விடாதீர்கள்."))])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)

    out = llm.generate_response("மழை வருமா?", Session(session_id="s1"))
    assert out == "மழை வரும், தண்ணீர் விடாதீர்கள்."
    # System prompt + user turn went out; tools were offered
    assert fake.calls[0]["messages"][0]["role"] == "system"
    assert fake.calls[0]["tools"], "tool definitions must be sent"


def test_tool_call_round_trip(monkeypatch, groq_model):
    fake = _FakeClient([
        _response(_msg(tool_calls=[
            _tool_call("c1", "get_crop_advisory", '{"crop_name": "rice"}')])),
        _response(_msg(content="நெல் அறிவுரை: தண்ணீர் 2 செமீ.")),
    ])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)
    executed = {}
    monkeypatch.setitem(
        llm._DISPATCH, "get_crop_advisory",
        lambda **kw: executed.update(kw) or {"advisory": "2cm water"},
    )

    out = llm.generate_response("நெல் நிலை?", Session(session_id="s1"))
    assert out == "நெல் அறிவுரை: தண்ணீர் 2 செமீ."
    assert executed == {"crop_name": "rice"}
    # Second request must thread the tool result back
    second = fake.calls[1]["messages"]
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "c1"
               for m in second)


def test_rounds_exhausted_forces_text_answer(monkeypatch, groq_model):
    # Model wants tools on every round → after the cap, one no-tools call
    # must produce text instead of the error message.
    fake = _FakeClient([
        _response(_msg(tool_calls=[_tool_call("c1", "get_weather_forecast", "{}")])),
        _response(_msg(tool_calls=[_tool_call("c2", "get_weather_forecast", "{}")])),
        _response(_msg(content="இன்று மழை இல்லை.")),  # forced final
    ])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)
    monkeypatch.setitem(llm._DISPATCH, "get_weather_forecast",
                        lambda **kw: {"condition": "clear"})

    out = llm.generate_response("வானிலை?", Session(session_id="s1"))
    assert out == "இன்று மழை இல்லை."
    assert "tools" not in fake.calls[2]  # final call offers no tools


def test_history_converted_to_openai_roles(monkeypatch, groq_model):
    fake = _FakeClient([_response(_msg(content="ok"))])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)

    session = Session(session_id="s1")
    session.history = [
        {"role": "user",  "parts": [{"text": "பயிர் நிலை?"}]},
        {"role": "model", "parts": [{"text": "நல்லா இருக்கு."}]},
    ]
    llm.generate_response("அடுத்த கேள்வி", session)

    roles = [m["role"] for m in fake.calls[0]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_provider_error_returns_tamil_fallback(monkeypatch, groq_model):
    def _boom(spec):
        raise RuntimeError("provider down")
    monkeypatch.setattr(llm, "_openai_client", _boom)

    out = llm.generate_response("hi", Session(session_id="s1"))
    assert out == llm._ERR_RESPONSE


def test_history_persisted_after_openai_turn(monkeypatch, groq_model):
    fake = _FakeClient([_response(_msg(content="answer"))])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)

    session = Session(session_id="s1")
    llm.generate_response("q", session)
    assert session.history[-2]["parts"][0]["text"] == "q"
    assert session.history[-1]["parts"][0]["text"] == "answer"


def test_markdown_stripped_from_answers(monkeypatch, groq_model):
    # TTS reads '**groundnut**' as 'asterisk asterisk groundnut' — every
    # final answer must be plain speech, whatever the model emitted.
    fake = _FakeClient([_response(_msg(
        content="## Advice\n**Groundnut**: spray *neem oil* on `leaves`.\n- water daily"))])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)

    out = llm.generate_response("groundnut?", Session(session_id="s1"))
    assert out == "Advice\nGroundnut: spray neem oil on leaves.\nwater daily"
    for symbol in ("*", "#", "`"):
        assert symbol not in out


def test_strip_markdown_leaves_plain_tamil_untouched():
    text = "நிலக்கடலைக்கு 2 நாள் கழித்து தண்ணீர் விடவும். மழை வரலாம்."
    assert llm._strip_markdown(text) == text


def test_turn_stats_captured_for_metrics(monkeypatch, groq_model):
    # Two rounds (tool call + final) — tokens must accumulate across both,
    # and tool usage must be recorded for the metrics log.
    fake = _FakeClient([
        _response(_msg(tool_calls=[
            _tool_call("c1", "get_market_price", '{"commodity": "tomato"}')])),
        _response(_msg(content="₹1800/quintal"), prompt_tokens=200,
                  completion_tokens=60),
    ])
    monkeypatch.setattr(llm, "_openai_client", lambda spec: fake)
    monkeypatch.setitem(llm._DISPATCH, "get_market_price",
                        lambda **kw: {"price": 1800})

    session = Session(session_id="s1")
    llm.generate_response("தக்காளி விலை?", session)

    stats = session.last_stats
    assert stats["model"] == "llama-3.1-8b"
    assert stats["tool_rounds"] == 1
    assert stats["tools_called"] == ["get_market_price"]
    assert stats["input_tokens"] == 300    # 100 + 200
    assert stats["output_tokens"] == 100   # 40 + 60
