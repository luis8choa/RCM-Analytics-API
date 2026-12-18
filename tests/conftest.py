import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth import hash_password
from app.database import Base, get_db
from app.main import app
from app.rate_limit import limiter
from app.models import Staff

# SQLite by default; CI points this at PostgreSQL. Tables are dropped after
# every test, so never point it at a database whose data you care about.
SQLALCHEMY_TEST_URL = os.getenv("TEST_DATABASE_URL", "sqlite:///./test.db")

engine_test = create_engine(
    SQLALCHEMY_TEST_URL,
    connect_args=(
        {"check_same_thread": False}
        if SQLALCHEMY_TEST_URL.startswith("sqlite")
        else {}
    ),
)
TestingSessionLocal = sessionmaker(
    bind=engine_test, autocommit=False, autoflush=False
)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    limiter.reset()
    yield


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine_test)
    yield
    Base.metadata.drop_all(bind=engine_test)


@pytest.fixture()
def db_session():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def make_client(db_session):
    """Factory: create a staff user with the given role and return a logged-in client."""

    def _make(role="biller", email=None, password="testpass123"):
        email = email or f"{role}@rcm.com"
        db_session.add(
            Staff(
                name=f"Test {role}",
                email=email,
                role=role,
                department="cardiology",
                hashed_password=hash_password(password),
            )
        )
        db_session.commit()

        client = TestClient(app)
        response = client.post(
            "/auth/token", data={"username": email, "password": password}
        )
        token = response.json()["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})
        return client

    return _make


@pytest.fixture()
def client_with_token(make_client):
    return make_client("biller", "test@rcm.com")


@pytest.fixture()
def admin_client(make_client):
    return make_client("admin", "admin@rcm.com")