from fastapi.testclient import TestClient

from app.main import app
from app.models import Staff

NEW_USER = {
    "name": "Luis Ochoa",
    "email": "luis@rcm.com",
    "role": "biller",
    "department": "cardiology",
    "password": "testpassword123",
}


def _login(email, password):
    return TestClient(app).post(
        "/auth/token", data={"username": email, "password": password}
    )


# ── /auth/register is admin-only ──────────────────────
def test_register_requires_auth(db_session):
    response = TestClient(app).post("/auth/register", json=NEW_USER)
    assert response.status_code == 401
    assert db_session.query(Staff).count() == 0


def test_register_forbidden_for_non_admin(client_with_token, db_session):
    response = client_with_token.post("/auth/register", json=NEW_USER)
    assert response.status_code == 403
    assert db_session.query(Staff).filter_by(email=NEW_USER["email"]).count() == 0


def test_register_as_admin(admin_client):
    response = admin_client.post("/auth/register", json=NEW_USER)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "luis@rcm.com"
    assert data["role"] == "biller"
    assert "id" in data
    assert "hashed_password" not in data
    assert "password" not in data


def test_duplicate_email(admin_client):
    admin_client.post("/auth/register", json=NEW_USER)
    response = admin_client.post("/auth/register", json=NEW_USER)
    assert response.status_code == 400


def test_register_rejects_unknown_role(admin_client):
    response = admin_client.post(
        "/auth/register", json={**NEW_USER, "role": "superuser"}
    )
    assert response.status_code == 422


def test_register_rejects_short_password(admin_client):
    response = admin_client.post(
        "/auth/register", json={**NEW_USER, "password": "short"}
    )
    assert response.status_code == 422


def test_register_rejects_password_over_72_bytes(admin_client):
    response = admin_client.post(
        "/auth/register", json={**NEW_USER, "password": "a" * 73}
    )
    assert response.status_code == 422


# ── login ─────────────────────────────────────────────
def test_login_success(admin_client):
    admin_client.post("/auth/register", json=NEW_USER)
    response = _login(NEW_USER["email"], NEW_USER["password"])
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_wrong_password(admin_client):
    admin_client.post("/auth/register", json=NEW_USER)
    assert _login(NEW_USER["email"], "wrong").status_code == 401


def test_login_unknown_user():
    assert _login("nobody@rcm.com", "whatever123").status_code == 401


def test_login_user_without_password_is_401_not_500(db_session):
    """Seeded staff have hashed_password = NULL."""
    db_session.add(
        Staff(
            name="Seeded",
            email="seeded@rcm.com",
            role="biller",
            department="cardiology",
            hashed_password=None,
        )
    )
    db_session.commit()
    assert _login("seeded@rcm.com", "anything123").status_code == 401


def test_login_malformed_hash_is_401_not_500(db_session):
    db_session.add(
        Staff(
            name="Broken",
            email="broken@rcm.com",
            role="biller",
            department="cardiology",
            hashed_password="not-a-bcrypt-hash",
        )
    )
    db_session.commit()
    assert _login("broken@rcm.com", "anything123").status_code == 401


def test_login_password_over_72_bytes_is_401_not_500(admin_client):
    admin_client.post("/auth/register", json=NEW_USER)
    assert _login(NEW_USER["email"], "a" * 100).status_code == 401


# ── inactive users ────────────────────────────────────
def test_inactive_user_cannot_login(admin_client, db_session):
    admin_client.post("/auth/register", json=NEW_USER)
    db_session.query(Staff).filter_by(email=NEW_USER["email"]).update(
        {"is_active": False}
    )
    db_session.commit()
    assert _login(NEW_USER["email"], NEW_USER["password"]).status_code == 401


def test_token_stops_working_when_user_is_deactivated(make_client, db_session):
    client = make_client("biller", "soon-inactive@rcm.com")
    assert client.get("/claims").status_code == 200

    db_session.query(Staff).filter_by(email="soon-inactive@rcm.com").update(
        {"is_active": False}
    )
    db_session.commit()
    assert client.get("/claims").status_code == 401
