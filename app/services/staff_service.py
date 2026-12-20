import math
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models import Claim, Staff, StaffActivity


def _utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; treat them (and naive input) as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _period_days(
    db: Session, from_date: datetime | None, to_date: datetime | None
) -> int:
    """Calendar days covered by the report, at least 1.

    Uses the requested window; an open start falls back to the first recorded
    activity and an open end to now.
    """
    start = from_date
    if start is None:
        start = db.query(func.min(StaffActivity.timestamp)).scalar()
    if start is None:
        return 1
    end = to_date or datetime.now(timezone.utc)
    seconds = (_utc(end) - _utc(start)).total_seconds()
    return max(1, math.ceil(seconds / 86400))


def get_staff_productivity(
    db: Session,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> list[dict]:
    """Claims touched per active staff member in the period.

    A claim counts once per person however many actions they logged on it
    (submitted, corrected, ...), and its amount is added once.
    daily_average is claims per calendar day over the period.
    """
    touched = db.query(
        StaffActivity.staff_id.label("staff_id"),
        StaffActivity.claim_id.label("claim_id"),
    )
    if from_date:
        touched = touched.filter(StaffActivity.timestamp >= from_date)
    if to_date:
        touched = touched.filter(StaffActivity.timestamp <= to_date)
    touched = touched.distinct().subquery()

    results = db.query(
        Staff.id.label("staff_id"),
        Staff.name.label("name"),
        Staff.role.label("role"),
        func.count(touched.c.claim_id).label("claims_processed"),
        func.sum(Claim.expected_amount).label("total_amount"),
    ).join(
        touched, Staff.id == touched.c.staff_id
    ).join(
        Claim, touched.c.claim_id == Claim.id
    ).filter(
        Staff.is_active == True
    ).group_by(
        Staff.id, Staff.name, Staff.role
    ).all()

    if not results:
        return []

    total_claims = sum(r.claims_processed for r in results)
    num_staff = len(results)
    team_average = round(total_claims / num_staff, 2) if num_staff > 0 else 0.0
    days = _period_days(db, from_date, to_date)

    return [
        {
            "staff_id": row.staff_id,
            "name": row.name,
            "role": row.role,
            "claims_processed": row.claims_processed,
            "total_amount": round(row.total_amount or 0.0, 2),
            "daily_average": round(row.claims_processed / days, 2),
            "team_average": team_average,
            "performance": (
                "above_average" if row.claims_processed > team_average
                else "below_average" if row.claims_processed < team_average
                else "average"
            ),
        }
        for row in results
    ]


def get_staff_error_rate(
    db: Session,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> list[dict]:
    query = db.query(
        Staff.id.label("staff_id"),
        Staff.name.label("name"),
        func.count(StaffActivity.id).label("total_actions"),
        func.sum(
            case((StaffActivity.error_flag == True, 1), else_=0)
        ).label("errors"),
    ).join(
        StaffActivity, Staff.id == StaffActivity.staff_id
    ).filter(
        Staff.is_active == True
    )

    if from_date:
        query = query.filter(StaffActivity.timestamp >= from_date)
    if to_date:
        query = query.filter(StaffActivity.timestamp <= to_date)

    results = query.group_by(
        Staff.id, Staff.name
    ).order_by(
        func.sum(
            case((StaffActivity.error_flag == True, 1), else_=0)
        ).desc()
    ).all()

    return [
        {
            "staff_id": row.staff_id,
            "name": row.name,
            "total_actions": row.total_actions,
            "errors": row.errors or 0,
            "error_rate": round(
                (row.errors or 0) / row.total_actions * 100, 2
            ) if row.total_actions > 0 else 0.0,
        }
        for row in results
    ]


def get_staff_workload(db: Session) -> list[dict]:
    """Open (pending or appealed) claims per active staff member.

    Each claim counts once per person; top_payer is the payer with the most of
    those claims (ties go to the alphabetically first payer).
    """
    per_payer = db.query(
        Staff.id.label("staff_id"),
        Staff.name.label("name"),
        Claim.payer.label("payer"),
        func.count(func.distinct(Claim.id)).label("n"),
    ).join(
        StaffActivity, Staff.id == StaffActivity.staff_id
    ).join(
        Claim, StaffActivity.claim_id == Claim.id
    ).filter(
        Staff.is_active == True,
        Claim.status.in_(["pending", "appealed"]),
    ).group_by(
        Staff.id, Staff.name, Claim.payer
    ).all()

    names: dict[int, str] = {}
    payers: dict[int, Counter] = {}
    for row in per_payer:
        names[row.staff_id] = row.name
        payers.setdefault(row.staff_id, Counter())[row.payer] = row.n

    workload = [
        {
            "staff_id": staff_id,
            "name": names[staff_id],
            "pending_claims": sum(counter.values()),
            # most_common is stable, so sort first to make ties deterministic
            "top_payer": max(sorted(counter), key=counter.__getitem__),
        }
        for staff_id, counter in payers.items()
    ]
    return sorted(workload, key=lambda w: (-w["pending_claims"], w["name"]))