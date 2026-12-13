"""Shared pytest fixtures for the API tests.

Every test gets its own empty in-memory SQLite database. That keeps the tests
fast, isolated from each other and independent of the PostgreSQL container.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from main import app


@pytest.fixture
def engine():
    """A fresh in-memory database with all tables created."""
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session(engine):
    """A session on the test database, for assertions straight on the tables."""
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def client(engine):
    """A TestClient whose get_session dependency points at the test database."""

    def get_test_session():
        with Session(engine) as db_session:
            yield db_session

    app.dependency_overrides[get_session] = get_test_session
    yield TestClient(app)
    app.dependency_overrides.clear()
