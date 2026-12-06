from fastapi.testclient import TestClient

import seed
from app.main import app
from app.models import Staff


def test_create_admin_skips_without_credentials(db_session, monkeypatch):
    monkeypatch.setattr(seed.settings, "seed_admin_email", None)
    monkeypatch.setattr(seed.settings, "seed_admin_password", None)
    assert seed.create_admin(db_session) is None
    assert db_session.query(Staff).count() == 0


def test_create_admin_creates_working_admin(db_session, monkeypatch):
    monkeypatch.setattr(seed.settings, "seed_admin_email", "boss@rcm.com")
    monkeypatch.setattr(seed.settings, "seed_admin_password", "a-long-secret-1")

    admin = seed.create_admin(db_session)
    assert admin.role == "admin"
    assert admin.hashed_password != "a-long-secret-1"

    client = TestClient(app)
    token = client.post(
        "/auth/token",
        data={"username": "boss@rcm.com", "password": "a-long-secret-1"},
    ).json()["access_token"]
    response = client.post(
        "/auth/register",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "New Biller",
            "email": "biller@rcm.com",
            "role": "biller",
            "department": "cardiology",
            "password": "another-secret-1",
        },
    )
    assert response.status_code == 201


def test_create_admin_is_idempotent(db_session, monkeypatch):
    monkeypatch.setattr(seed.settings, "seed_admin_email", "boss@rcm.com")
    monkeypatch.setattr(seed.settings, "seed_admin_password", "a-long-secret-1")
    first = seed.create_admin(db_session)
    second = seed.create_admin(db_session)
    assert first.id == second.id
    assert db_session.query(Staff).filter_by(email="boss@rcm.com").count() == 1
