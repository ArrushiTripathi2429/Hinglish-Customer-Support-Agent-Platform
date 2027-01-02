"""Caps chat messages so a public demo cannot use up the LLM quota.

The limit is shared by everyone and kept in memory, so it resets on restart.
Set a limit to 0 to turn it off.
"""

import os
import threading
import time
from collections import deque

from fastapi import HTTPException

_lock = threading.Lock()
_sent: deque[float] = deque()  # times of accepted messages in the last 24 hours


def chat_limit() -> None:
    per_minute = int(os.getenv("CHAT_LIMIT_PER_MINUTE", "10"))
    per_day = int(os.getenv("CHAT_LIMIT_PER_DAY", "40"))
    now = time.monotonic()
    with _lock:
        while _sent and now - _sent[0] >= 86400:
            _sent.popleft()
        if per_day and len(_sent) >= per_day:
            raise HTTPException(429, "daily demo limit reached")
        if per_minute and sum(now - t < 60 for t in _sent) >= per_minute:
            raise HTTPException(429, "too many messages, try again in a minute")
        _sent.append(now)
