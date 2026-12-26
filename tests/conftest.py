import pytest

from evals.fixtures import use_eval_db


@pytest.fixture
def db(tmp_path):
    """Fresh database with orders ORD-5001..5008."""
    use_eval_db(tmp_path / "test.db")