from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db.models import Base

_factory = None


def init_db(url: str | None = None):
    """(Re)points the app at a database and creates missing tables."""
    global _factory
    engine = create_engine(url or get_settings().database_url)
    Base.metadata.create_all(engine)
    _factory = sessionmaker(engine, expire_on_commit=False)
    return engine


@contextmanager
def get_session():
    """Commits on success, rolls back on error."""
    if _factory is None:
        init_db()
    with _factory.begin() as session:
        yield session