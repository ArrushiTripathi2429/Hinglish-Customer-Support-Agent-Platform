import pytest

from evals.fixtures import use_eval_db


@pytest.fixture
def db(tmp_path):
    """Fresh database with orders ORD-5001..5008."""
    use_eval_db(tmp_path / "test.db")


@pytest.fixture(autouse=True)
def no_chat_limit(monkeypatch):
    monkeypatch.setenv("CHAT_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("CHAT_LIMIT_PER_DAY", "0")
