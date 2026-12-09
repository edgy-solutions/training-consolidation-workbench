"""Every LLM call attempt is timed, printed and kept in a call log.

litellm retries a failed completion inside its client wrapper and logs nothing for the attempt that
failed, so a timed-out call and its retry looked like one slow call. Here litellm is told not to
retry, and this LM retries instead, with the same count and backoff, printing every attempt.
"""
import threading
import time
from collections import deque
from datetime import datetime, timezone

import dspy
import openai

# litellm retried on these (its exceptions subclass openai's); keep the same set.
RETRYABLE = (openai.APIError,)

_lock = threading.Lock()
_log: deque = deque(maxlen=1000)
_next_call = 0
_sleep = time.sleep  # the backoff wait; tests replace it
_seq = 0


def calls_since(mark: int = 0) -> list[dict]:
    """Attempts recorded after `mark` (a value from `mark()`), oldest first."""
    with _lock:
        return [a for a in _log if a["seq"] > mark]


def mark() -> int:
    with _lock:
        return _seq


def _record(**attempt):
    global _seq
    with _lock:
        _seq += 1
        _log.append({"seq": _seq, **attempt})


class LoggedLM(dspy.LM):
    """dspy.LM whose retries are its own: logged, counted, and bounded by an explicit timeout."""

    def __init__(self, model, *, retries: int = 3, timeout_s: float = 600, **kwargs):
        super().__init__(model, num_retries=0, timeout=timeout_s, **kwargs)
        self.retries = retries
        self.timeout_s = timeout_s

    def forward(self, prompt=None, messages=None, **kwargs):
        global _next_call
        with _lock:
            _next_call += 1
            call = _next_call
        attempt = 0
        while True:
            attempt += 1
            started = datetime.now(timezone.utc)
            t0 = time.monotonic()
            try:
                result = super().forward(prompt=prompt, messages=messages, **kwargs)
            except Exception as e:
                secs = round(time.monotonic() - t0, 1)
                left = self.retries - (attempt - 1) if isinstance(e, RETRYABLE) else 0
                _record(call=call, attempt=attempt, started_utc=started.isoformat(timespec="seconds"),
                        seconds=secs, outcome=type(e).__name__, error=str(e)[:300],
                        timeout_s=self.timeout_s, cache_hit=False)
                if left <= 0:
                    print(f"[LLM] call {call} attempt {attempt} failed after {secs}s "
                          f"({type(e).__name__}); not retried", flush=True)
                    raise
                wait = min(2 ** (attempt - 1), 10)
                print(f"[LLM] call {call} attempt {attempt} failed after {secs}s ({type(e).__name__}); "
                      f"RETRY in {wait}s, {left} left (timeout {self.timeout_s:g}s)", flush=True)
                _sleep(wait)
                continue
            secs = round(time.monotonic() - t0, 1)
            hit = bool(getattr(result, "cache_hit", False))
            _record(call=call, attempt=attempt, started_utc=started.isoformat(timespec="seconds"),
                    seconds=secs, outcome="ok", error="", timeout_s=self.timeout_s, cache_hit=hit)
            print(f"[LLM] call {call} attempt {attempt} ok in {secs}s"
                  f"{' (cache hit)' if hit else ''}{' after a RETRY' if attempt > 1 else ''}", flush=True)
            return result
