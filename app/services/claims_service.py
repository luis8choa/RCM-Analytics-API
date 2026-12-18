from datetime import date, datetime

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models import Claim

# Denial rate = (denied + appealed) / (paid + denied + appealed).
# Pending claims have no payer decision yet, so they stay out of the
# denominator. An appealed claim was denied first, so it counts as denied.
# Caveat: a claim whose appeal later succeeds is stored as "paid" and is
# counted as paid; this is a net denial rate, not an initial denial rate.
DENIED_STATUSES = ("denied", "appealed")
ADJUDICATED_STATUSES = ("paid", "denied", "appealed")


def _to_date(value: date | datetime | str) -> date:
    """date_trunc gives a datetime on PostgreSQL, strftime a string on SQLite."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value)
    return value


def get_claims(
    db: Session,
    skip: int = 0,
    limit: int = 100,
    payer: str | None = None,
    status: str | None = None,
) -> list[Claim]:
    query = db.query(Claim)
    if payer:
        query = query.filter(Claim.payer == payer)
    if status:
        query = query.filter(Claim.status == status)
    return query.offset(skip).limit(limit).all()


def get_claim_by_id(db: Session, claim_id: int) -> Claim | None:
    return db.query(Claim).filter(Claim.id == claim_id).first()


def create_claim(db: Session, claim_data: dict) -> Claim:
    claim = Claim(**claim_data)
    db.add(claim)
    db.commit()
    db.refresh(claim)
    return claim


def get_denial_rate(
    db: Session,
    payer: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> list[dict]:
    """Denial rate per payer over adjudicated claims (pending excluded)."""
    query = db.query(
        Claim.payer,
        func.count(Claim.id).label("total"),
        func.sum(
            case((Claim.status.in_(DENIED_STATUSES), 1), else_=0)
        ).label("denied"),
    ).filter(Claim.status.in_(ADJUDICATED_STATUSES))
    if payer:
        query = query.filter(Claim.payer == payer)
    if from_date:
        query = query.filter(Claim.submitted_at >= from_date)
    if to_date:
        query = query.filter(Claim.submitted_at <= to_date)

    results = query.group_by(Claim.payer).all()

    return [
        {
            "payer": row.payer,
            "total": row.total,
            "denied": row.denied or 0,
            "rate": round((row.denied or 0) / row.total * 100, 2),
        }
        for row in results
        if row.total > 0
    ]


def get_claims_trends(
    db: Session,
    weeks: int = 8,
) -> list[dict]:
    """Weekly volume and denial rate.

    total_claims counts every claim submitted that week. denial_rate uses the
    same definition as get_denial_rate (pending excluded) and is None for a
    week with no adjudicated claims, because 0% would claim "no denials".
    """
    dialect = db.bind.dialect.name

    # Both branches return the Monday that starts the ISO week, bucketed in UTC.
    # On PostgreSQL date_trunc('week', timestamptz) would otherwise use the
    # session time zone, so weekly counts would change with server settings.
    if dialect == "postgresql":
        week_expr = func.date_trunc(
            "week", func.timezone("UTC", Claim.submitted_at)
        )
    else:
        # 'weekday 0' moves to the next Sunday (or stays on it); -6 days = Monday.
        week_expr = func.strftime(
            "%Y-%m-%d", Claim.submitted_at, "weekday 0", "-6 days"
        )

    results = db.query(
        week_expr.label("week"),
        func.count(Claim.id).label("total_claims"),
        func.sum(
            case((Claim.status.in_(ADJUDICATED_STATUSES), 1), else_=0)
        ).label("adjudicated"),
        func.sum(
            case((Claim.status.in_(DENIED_STATUSES), 1), else_=0)
        ).label("denied"),
    ).group_by(
        week_expr
    ).order_by(
        week_expr.desc()
    ).limit(weeks).all()

    return [
        {
            "week": _to_date(row.week),
            "total_claims": row.total_claims,
            "denial_rate": (
                round((row.denied or 0) / row.adjudicated * 100, 2)
                if row.adjudicated
                else None
            ),
        }
        for row in results
    ]