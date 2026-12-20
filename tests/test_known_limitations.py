from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Claim, Staff, StaffActivity
from tests.conftest import TestingSessionLocal

NOW = datetime.now(timezone.utc)


# ── rate limiting ─────────────────────────────────────
def test_login_is_rate_limited(db_session):
    client = TestClient(app)
    codes = [
        client.post(
            "/auth/token", data={"username": "nobody@rcm.com", "password": "wrongpass1"}
        ).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [401] * 10
    assert codes[10:] == [429, 429]


def test_health_is_never_rate_limited():
    client = TestClient(app)
    assert all(client.get("/health").status_code == 200 for _ in range(150))


def test_other_routes_share_the_default_limit():
    client = TestClient(app)
    codes = [client.get("/").status_code for _ in range(125)]
    assert codes.count(429) == 5


# ── staff analytics ───────────────────────────────────
@pytest.fixture()
def seed_staff():
    """Ana: 5 actions on 3 claims (A twice, B three times). Bruno: 1 open claim.

    Open claims of Ana: A (Cigna), B (Aetna), C (Aetna) -> top payer Aetna.
    """
    db = TestingSessionLocal()
    ana = Staff(name="Ana", email="ana@x.com", role="biller", department="d")
    bruno = Staff(name="Bruno", email="bruno@x.com", role="coder", department="d")
    db.add_all([ana, bruno])
    claims = {
        key: Claim(
            patient_id=f"P-{key}", cpt_code="99213", payer=payer, department="d",
            expected_amount=amount, status="pending",
            submitted_at=NOW - timedelta(days=9),
        )
        for key, payer, amount in [
            ("A", "Cigna_Test", 100.0), ("B", "Aetna_Test", 200.0),
            ("C", "Aetna_Test", 300.0),
        ]
    }
    db.add_all(claims.values())
    db.commit()
    start = NOW - timedelta(days=9)
    for key in ["A", "A", "B", "B", "B"]:
        db.add(StaffActivity(
            staff_id=ana.id, claim_id=claims[key].id, action="reviewed",
            timestamp=start,
        ))
    db.add(StaffActivity(
        staff_id=ana.id, claim_id=claims["C"].id, action="reviewed", timestamp=start,
    ))
    db.add(StaffActivity(
        staff_id=bruno.id, claim_id=claims["A"].id, action="reviewed", timestamp=start,
    ))
    db.commit()
    db.close()


def test_productivity_counts_claims_once_not_actions(client_with_token, seed_staff):
    data = {r["name"]: r for r in client_with_token.get("/staff/productivity").json()}
    assert data["Ana"]["claims_processed"] == 3  # 6 actions, 3 distinct claims
    assert data["Ana"]["total_amount"] == 600.0  # each claim added once
    assert data["Bruno"]["claims_processed"] == 1
    assert data["Ana"]["team_average"] == 2.0


def test_daily_average_uses_the_actual_period(client_with_token, seed_staff):
    params = {
        "from_date": (NOW - timedelta(days=10)).isoformat(),
        "to_date": NOW.isoformat(),
    }
    data = {
        r["name"]: r
        for r in client_with_token.get("/staff/productivity", params=params).json()
    }
    assert data["Ana"]["daily_average"] == 0.3  # 3 claims / 10 days, not / 30


def test_daily_average_without_dates_spans_first_activity_to_now(
    client_with_token, seed_staff
):
    data = {r["name"]: r for r in client_with_token.get("/staff/productivity").json()}
    assert data["Ana"]["daily_average"] == 0.3  # first activity was 9 days ago -> 10 days


def test_workload_counts_claims_and_picks_most_frequent_payer(
    client_with_token, seed_staff
):
    data = {r["name"]: r for r in client_with_token.get("/staff/workload").json()}
    assert data["Ana"]["pending_claims"] == 3
    assert data["Ana"]["top_payer"] == "Aetna_Test"  # 2 Aetna vs 1 Cigna
    assert data["Bruno"]["top_payer"] == "Cigna_Test"
