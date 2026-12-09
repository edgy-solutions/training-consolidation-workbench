"""Every LLM call attempt is logged and counted; litellm itself no longer retries."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from src.dspy_modules import llm_calls
from src.dspy_modules.config import build_lm
from src.dspy_modules.llm_calls import LoggedLM
from src.llm_settings import llm_settings


class _Stub:
    """A local endpoint that counts requests and answers each with a 500 after `delay` seconds."""

    def __init__(self, delay=0.0):
        hits = self.hits = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                time.sleep(delay)
                try:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'{"error":"stub"}')
                except OSError:
                    pass  # the client gave up first

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def no_backoff(monkeypatch):
    monkeypatch.setattr(llm_calls, "_sleep", lambda s: None)


def test_settings_default_to_litellms_old_limit_and_retry_count():
    s = llm_settings({})
    assert (s.timeout_s, s.retries) == (600, 3)
    s = llm_settings({"LLM_TIMEOUT_S": "900", "LLM_RETRIES": "0"})
    assert (s.timeout_s, s.retries) == (900, 0)
    lm = build_lm(llm_settings({"OLLAMA_MODEL": "m"}))
    assert isinstance(lm, LoggedLM)
    assert lm.num_retries == 0 and lm.kwargs["timeout"] == 600 and lm.retries == 3


def test_every_attempt_reaches_the_server_once_and_is_logged(no_backoff, capsys):
    stub = _Stub()
    try:
        lm = LoggedLM("ollama_chat/m", api_base=stub.url, api_key="", retries=2, timeout_s=30, cache=False)
        mark = llm_calls.mark()
        with pytest.raises(Exception):
            lm.forward(prompt="hi")
    finally:
        stub.close()
    attempts = llm_calls.calls_since(mark)
    assert len(stub.hits) == 3, "litellm must not retry on its own"
    assert [a["attempt"] for a in attempts] == [1, 2, 3]
    assert len({a["call"] for a in attempts}) == 1
    assert all(a["outcome"] != "ok" for a in attempts)
    out = capsys.readouterr().out
    assert out.count("RETRY in") == 2 and "not retried" in out


def test_the_client_sets_the_time_limit(no_backoff):
    # The 10-minute limit seen on host A was litellm's client default (timeout=600); the server waits.
    stub = _Stub(delay=60)
    try:
        lm = LoggedLM("ollama_chat/m", api_base=stub.url, api_key="", retries=0, timeout_s=0.5, cache=False)
        mark = llm_calls.mark()
        with pytest.raises(Exception):
            lm.forward(prompt="hi")
    finally:
        stub.close()
    (a,) = llm_calls.calls_since(mark)
    # litellm reports an ollama_chat timeout as APIConnectionError("... Timeout ... after 0.5 seconds")
    assert "timed out after 0.5 seconds" in a["error"] and a["seconds"] < 30 and a["timeout_s"] == 0.5


def test_a_retry_that_succeeds_is_counted(monkeypatch, no_backoff, capsys):
    import dspy
    import httpx
    import openai

    results = [openai.APITimeoutError(request=httpx.Request("POST", "http://x")), "answer"]

    def fake_forward(self, prompt=None, messages=None, **kw):
        r = results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(dspy.LM, "forward", fake_forward)
    lm = LoggedLM("ollama_chat/m", api_base="http://unused", api_key="")
    mark = llm_calls.mark()
    assert lm.forward(prompt="hi") == "answer"
    a1, a2 = llm_calls.calls_since(mark)
    assert (a1["outcome"], a2["outcome"]) == ("APITimeoutError", "ok") and a1["call"] == a2["call"]
    assert "after a RETRY" in capsys.readouterr().out
