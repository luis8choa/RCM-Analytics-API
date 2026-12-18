from datetime import datetime, timedelta, timezone

import pytest

from app.models import Claim
from tests.conftest import TestingSessionLocal

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)  # a Wednesday


@pytest.fixture()
def seed_mixed():
    """BlueCross: 2 paid, 1 denied, 1 appealed, 4 pending -> 2/4 = 50%.
    Aetna: pending only -> no decision yet, must not appear.
    """
    rows = [("BlueCross_Test", s) for s in
            ["paid", "paid", "denied", "appealed", "pending", "pending",
             "pending", "pending"]]
    rows.append(("Aetna_Test", "pending"))
    db = TestingSessionLocal()
    for i, (payer, status) in enumerate(rows):
        db.add(Claim(
            patient_id=f"PAT-{i}", cpt_code="99213", payer=payer,
            department="cardiology", expected_amount=100.0, status=status,
            submitted_at=NOW - timedelta(hours=i),
        ))
    db.commit()
    db.close()


def test_denial_rate_excludes_pending_and_counts_appealed(
    client_with_token, seed_mixed
):
    data = client_with_token.get("/claims/denial-rate").json()
    assert [r["payer"] for r in data] == ["BlueCross_Test"]  # Aetna: pending only
    assert data[0] == {
        "payer": "BlueCross_Test", "total": 4, "denied": 2, "rate": 50.0,
    }


def test_trends_use_the_same_definition(client_with_token, seed_mixed):
    week = client_with_token.get("/claims/trends").json()[0]
    assert week["week"] == "2026-12-07"
    assert week["total_claims"] == 9  # volume includes pending
    assert week["denial_rate"] == 50.0


def test_trend_week_without_adjudicated_claims_is_null(client_with_token):
    db = TestingSessionLocal()
    db.add(Claim(
        patient_id="PAT-P", cpt_code="99213", payer="Aetna_Test",
        department="cardiology", expected_amount=100.0, status="pending",
        submitted_at=NOW,
    ))
    db.commit()
    db.close()
    week = client_with_token.get("/claims/trends").json()[0]
    assert week["total_claims"] == 1
    assert week["denial_rate"] is None


def test_alert_metric_uses_the_same_definition(db_session, seed_mixed):
    from app.services.alert_service import _get_current_metric

    assert _get_current_metric(db_session, "denial_rate") == 50.0
