import pytest
from fastapi import HTTPException

from app.api import rate_limit


@pytest.mark.parametrize("name", ["CHAT_LIMIT_PER_MINUTE", "CHAT_LIMIT_PER_DAY"])
def test_blocks_after_limit(monkeypatch, name):
    rate_limit._sent.clear()
    monkeypatch.setenv(name, "2")
    rate_limit.chat_limit()
    rate_limit.chat_limit()
    with pytest.raises(HTTPException) as error:
        rate_limit.chat_limit()
    assert error.value.status_code == 429
    rate_limit._sent.clear()
