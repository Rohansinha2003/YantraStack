"""The two providers that use a language model, against stand-ins for their servers.

No request leaves this computer here. These tests show what is sent and how answers are handled.
They do not show how well a real model interprets requests.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx2
import pytest
import scenes
from conftest import raises
from yantra_ai.intent import NotUnderstood, check
from yantra_ai.providers import Claude, LocalServer, create, schema

anthropic = pytest.importorskip("anthropic")
arm = pytest.fixture(scenes.arm)
STEPS = {"steps": [{"action": "pick_and_place", "object": 3, "place": "tray"}], "question": "", "answer": ""}


def claude(reply, status=200, **options):
    """The real SDK, with a stand-in where the network would begin."""
    sent = []

    def answer(request):
        sent.append((request, json.loads(request.content)))
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(status, json=reply)
    client = anthropic.Anthropic(api_key="test-key", max_retries=0, http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(answer)))
    return Claude(client=client, **options), sent


def message(text, stop="end_turn"):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": stop, "stop_sequence": None, "stop_details": None,
            "content": [{"type": "text", "text": text}] if text is not None else [], "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_claude_is_given_lists_and_chooses_from_them(arm):
    provider, sent = claude(message(json.dumps(STEPS)))
    intent = check(provider.interpret("put the red box on the tray", arm), arm)
    assert [(s.action, s.object, s.place) for s in intent.steps] == [("pick_and_place", 3, "tray")]
    request, body = sent[0]
    assert request.url.path == "/v1/messages" and "server-side-fallback-2026-07-01" in request.headers["anthropic-beta"]
    assert body["model"] == "claude-opus-5-6" and body["fallbacks"] == "default" and body["output_config"]["effort"] == "medium"
    form = body["output_config"]["format"]["schema"]["properties"]["steps"]["items"]["properties"]
    assert form["object"]["anyOf"][0]["enum"] == [1, 2, 3, 4] and form["place"]["anyOf"][0]["enum"] == ["shelf_1", "shelf_2", "tray"]
    assert "navigate" not in form["action"]["enum"], "only what this robot can do"
    said = json.dumps(body)
    assert "red" in said and "tools" not in body
    assert '"image"' not in said, "the picture stays here unless sharing was allowed"


def test_a_picture_is_only_sent_when_allowed(arm):
    provider, sent = claude(message(json.dumps(STEPS)), share_picture=True)
    provider.interpret("put the red box on the tray", arm)
    kinds = [c["type"] for c in sent[0][1]["messages"][0]["content"]]
    assert kinds == ["text", "image", "text"]


@pytest.mark.parametrize("text, stop, says", [
    (None, "refusal", "declined"), ('{"steps": [', "max_tokens", "no complete answer"), ("{}", "schema_enforcement_failed", "no complete answer"), ("not json", "end_turn", "incomplete"), (None, "end_turn", "incomplete"),
])
def test_an_answer_of_claude_that_cannot_be_used_becomes_a_question(arm, text, stop, says):
    with pytest.raises(NotUnderstood, match=says):
        claude(message(text, stop))[0].interpret("put the red box on the tray", arm)


@pytest.mark.parametrize("status, says", [(401, "credentials"), (403, "credentials"), (404, "not available"), (429, "limiting"), (500, "error"), (0, "cannot be reached")])
def test_a_failure_of_claude_points_to_the_offline_interpreter(arm, status, says):
    reply = {"type": "error", "error": {"type": "x", "message": "no"}} if status else httpx2.ConnectError("offline")
    with raises("PROVIDER_UNAVAILABLE"), pytest.MonkeyPatch.context():
        claude(reply, status)[0].interpret("x", arm)
    try:
        claude(reply, status)[0].interpret("x", arm)
    except Exception as exc:
        assert says in str(exc) and "offline" in str(exc)


def test_without_credentials_claude_is_reported_as_not_set_up(arm, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    def forbidden(request):
        raise AssertionError("nothing may be sent without credentials")
    client = anthropic.Anthropic(max_retries=0, http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(forbidden)))
    with raises("PROVIDER_UNAVAILABLE"):
        Claude(client=client).interpret("x", arm)


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            Handler.asked.append((self.path, json.loads(self.rfile.read(int(self.headers["content-length"])))))
            status, body = Handler.reply
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass
    Handler.asked, Handler.reply = [], (200, {"choices": [{"message": {"content": json.dumps(STEPS)}}]})
    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{http.server_port}/v1"
    yield Handler
    http.shutdown()
    http.server_close()


def test_a_model_server_on_this_computer(arm, server):
    provider = LocalServer(url=server.url, model="small-model")
    assert check(provider.interpret("put the red box on the tray", arm), arm).steps[0].object == 3
    path, body = server.asked[-1]
    assert path == "/v1/chat/completions" and body["model"] == "small-model" and body["response_format"]["json_schema"]["schema"] == json.loads(json.dumps(schema(arm)))
    assert "image_url" not in json.dumps(body)
    for reply in ((200, b"<html>"), (200, {"choices": []}), (200, {"choices": [{"message": {"content": "sure!"}}]})):
        server.reply = reply
        with pytest.raises(NotUnderstood):
            provider.interpret("x", arm)
    server.reply = (500, {})
    with raises("PROVIDER_UNAVAILABLE"):
        provider.interpret("x", arm)


def test_a_local_provider_stays_local(monkeypatch, arm):
    for url in ("http://models.example.com/v1", "http://8.8.8.8/v1", "file:///etc/passwd", "ftp://127.0.0.1/"):
        with raises("ADDRESS_REFUSED"):
            LocalServer(url=url, model="m")
    LocalServer(url="http://192.168.1.20:8000/v1", model="m")
    monkeypatch.delenv("YANTRA_LOCAL_LLM_MODEL", raising=False)
    with raises("NOT_CONFIGURED"):
        LocalServer(url="http://localhost:1/v1")
    with raises("PROVIDER_UNAVAILABLE"):
        LocalServer(url="http://127.0.0.1:9/v1", model="m", timeout_s=2).interpret("x", arm)
    with raises("UNKNOWN_PROVIDER"):
        create("magic")
