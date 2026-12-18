import json

import pytest

from app.services.ar_service import get_ar_days

PAID = {
    "patient_id": "PAT-1",
    "cpt_code": "99213",
    "payer": "Aetna_Test",
    "expected_amount": 100,
    "status": "paid",
    "submitted_at": "2026-01-01T00:00:00Z",
    "paid_at": "2026-01-11T00:00:00Z",
    "paid_amount": 90,
    "department": "cardiology",
}


def test_ar_days_is_json_serializable(client_with_token, db_session):
    client_with_token.post("/claims", json=PAID)
    result = get_ar_days(db_session)
    assert result["average_ar_days"] == 10.0
    json.dumps(result)


def test_created_claim_keeps_payment_and_department(client_with_token):
    body = client_with_token.post("/claims", json=PAID).json()
    assert body["department"] == "cardiology"
    assert body["paid_amount"] == 90
    assert body["paid_at"].startswith("2026-01-1")


@pytest.mark.parametrize(
    "changes",
    [
        {"paid_at": None},
        {"status": "pending"},
        {"paid_at": "2025-12-01T00:00:00Z"},
    ],
)
def test_inconsistent_payment_is_rejected(client_with_token, changes):
    response = client_with_token.post("/claims", json=PAID | changes)
    assert response.status_code == 422
