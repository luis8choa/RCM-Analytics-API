from datetime import date, datetime, timezone, timedelta
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import Claim, Staff
from tests.conftest import TestingSessionLocal

import pytest


@pytest.fixture()
def seed_claims():
    db = TestingSessionLocal()
    now = datetime.now(timezone.utc)
    claims = [
        Claim(
            patient_id="PAT-001",
            cpt_code="99213",
            payer="BlueCross_Test",
            department="cardiology",
            expected_amount=500.0,
            status="denied",
            submitted_at=now - timedelta(days=10),
            denial_reason="Duplicate claim",
        ),
        Claim(
            patient_id="PAT-002",
            cpt_code="99214",
            payer="BlueCross_Test",
            department="cardiology",
            expected_amount=800.0,
            paid_amount=800.0,
            status="paid",
            submitted_at=now - timedelta(days=8),
            paid_at=now - timedelta(days=3),
        ),
        Claim(
            patient_id="PAT-003",
            cpt_code="93000",
            payer="Aetna_Test",
            department="radiology",
            expected_amount=300.0,
            status="denied",
            submitted_at=now - timedelta(days=5),
            denial_reason="Prior auth required",
        ),
    ]
    for c in claims:
        db.add(c)
    db.commit()
    db.close()


def test_list_claims_requires_auth():
    client = TestClient(app)
    response = client.get("/claims")
    assert response.status_code == 401


def test_list_claims(client_with_token, seed_claims):
    response = client_with_token.get("/claims")
    assert response.status_code == 200
    assert len(response.json()) == 3


def test_list_claims_filter_by_payer(client_with_token, seed_claims):
    response = client_with_token.get("/claims?payer=Aetna_Test")
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["payer"] == "Aetna_Test"


def test_get_claim_by_id(client_with_token, seed_claims):
    all_claims = client_with_token.get("/claims").json()
    claim_id = all_claims[0]["id"]
    response = client_with_token.get(f"/claims/{claim_id}")
    assert response.status_code == 200
    assert response.json()["id"] == claim_id


def test_get_claim_not_found(client_with_token):
    response = client_with_token.get("/claims/99999")
    assert response.status_code == 404


def test_denial_rate(client_with_token, seed_claims):
    response = client_with_token.get("/claims/denial-rate")
    assert response.status_code == 200
    data = response.json()
    bluecross = next(r for r in data if r["payer"] == "BlueCross_Test")
    assert bluecross["total"] == 2
    assert bluecross["denied"] == 1
    assert bluecross["rate"] == 50.0


def test_denial_rate_filter_by_payer(client_with_token, seed_claims):
    response = client_with_token.get("/claims/denial-rate?payer=Aetna_Test")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["rate"] == 100.0


def test_create_claim(client_with_token):
    payload = {
        "patient_id": "PAT-NEW",
        "cpt_code": "99215",
        "payer": "Cigna_Test",
        "expected_amount": 1200.0,
        "status": "pending",
        "submitted_at": "2024-06-01T10:00:00Z",
    }
    response = client_with_token.post("/claims", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["patient_id"] == "PAT-NEW"
    assert "id" in data

# ── create: validation ────────────────────────────────
VALID_CLAIM = {
    "patient_id": "PAT-NEW",
    "cpt_code": "99215",
    "payer": "Cigna_Test",
    "expected_amount": 1200.0,
    "status": "pending",
    "submitted_at": "2024-06-01T10:00:00Z",
}


def test_create_claim_requires_auth():
    response = TestClient(app).post("/claims", json=VALID_CLAIM)
    assert response.status_code == 401


@pytest.mark.parametrize(
    "override",
    [
        {"status": "banana"},
        {"status": ""},
        {"expected_amount": -5},
        {"expected_amount": 0},
        {"expected_amount": "NaN"},
        {"cpt_code": "1"},
        {"cpt_code": "ABCDE"},
        {"cpt_code": "992150"},
        {"patient_id": ""},
        {"payer": ""},
    ],
)
def test_create_claim_rejects_invalid_input(client_with_token, override):
    response = client_with_token.post("/claims", json={**VALID_CLAIM, **override})
    assert response.status_code == 422


@pytest.mark.parametrize("status", ["paid", "denied", "pending", "appealed"])
def test_create_claim_accepts_every_valid_status(client_with_token, status):
    payload = {**VALID_CLAIM, "status": status}
    if status == "paid":
        payload["paid_at"] = payload["submitted_at"]
    response = client_with_token.post("/claims", json=payload)
    assert response.status_code == 201


def test_create_claim_accepts_hcpcs_code(client_with_token):
    response = client_with_token.post(
        "/claims", json={**VALID_CLAIM, "cpt_code": "J1745"}
    )
    assert response.status_code == 201


# ── trends ────────────────────────────────────────────
@pytest.fixture()
def seed_trend_claims():
    """Two ISO weeks, with claims on the Sunday/Monday boundary.

    Week of Mon 2026-11-23: Tue denied, Thu paid, Sun 23:30 paid -> 3 claims, 33.33%
    Week of Mon 2026-11-30: Mon 00:30 paid, Tue denied           -> 2 claims, 50.0%
    """
    db = TestingSessionLocal()
    utc = timezone.utc
    rows = [
        (datetime(2026, 11, 24, 10, 0, tzinfo=utc), "denied"),
        (datetime(2026, 11, 26, 10, 0, tzinfo=utc), "paid"),
        (datetime(2026, 11, 29, 23, 30, tzinfo=utc), "paid"),
        (datetime(2026, 11, 30, 0, 30, tzinfo=utc), "paid"),
        (datetime(2026, 12, 1, 10, 0, tzinfo=utc), "denied"),
    ]
    for i, (submitted, status) in enumerate(rows):
        db.add(
            Claim(
                patient_id=f"PAT-T{i}",
                cpt_code="99213",
                payer="BlueCross_Test",
                department="cardiology",
                expected_amount=100.0,
                status=status,
                submitted_at=submitted,
            )
        )
    db.commit()
    db.close()


def test_trends_requires_auth():
    assert TestClient(app).get("/claims/trends").status_code == 401


def test_trends_empty(client_with_token):
    response = client_with_token.get("/claims/trends")
    assert response.status_code == 200
    assert response.json() == []


def test_trends_groups_by_iso_week(client_with_token, seed_trend_claims):
    response = client_with_token.get("/claims/trends")
    assert response.status_code == 200
    data = response.json()

    assert [p["week"] for p in data] == ["2026-11-30", "2026-11-23"]  # newest first
    assert all(date.fromisoformat(p["week"]).weekday() == 0 for p in data)  # Mondays
    assert data[0]["total_claims"] == 2
    assert data[0]["denial_rate"] == 50.0
    assert data[1]["total_claims"] == 3
    assert data[1]["denial_rate"] == 33.33


def test_trends_respects_weeks_limit(client_with_token, seed_trend_claims):
    response = client_with_token.get("/claims/trends?weeks=1")
    assert response.status_code == 200
    assert [p["week"] for p in response.json()] == ["2026-11-30"]


def test_trends_rejects_invalid_weeks(client_with_token):
    assert client_with_token.get("/claims/trends?weeks=0").status_code == 422
    assert client_with_token.get("/claims/trends?weeks=53").status_code == 422
