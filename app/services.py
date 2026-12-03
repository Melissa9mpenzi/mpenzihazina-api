from sqlalchemy import func, select

from .models import Contributor, Payment


def contributor_rows(db, event_id):
    """[(Contributor, paid_amount), ...] sorted by name."""
    paid = (
        select(Payment.contributor_id, func.sum(Payment.amount).label("paid"))
        .where(Payment.event_id == event_id, Payment.deleted_at.is_(None))
        .group_by(Payment.contributor_id)
        .subquery()
    )
    q = (
        select(Contributor, func.coalesce(paid.c.paid, 0))
        .outerjoin(paid, paid.c.contributor_id == Contributor.id)
        .where(Contributor.event_id == event_id)
        .order_by(Contributor.name)
    )
    return [(c, int(p)) for c, p in db.execute(q).all()]


def event_totals(db, event_id):
    rows = contributor_rows(db, event_id)
    pledged = sum(c.pledged_amount for c, _ in rows)
    collected = sum(p for _, p in rows)
    outstanding = sum(max(c.pledged_amount - p, 0) for c, p in rows)
    return {
        "pledged": pledged,
        "collected": collected,
        "outstanding": outstanding,
        "contributors": len(rows),
        "percent": min(round(collected * 100 / pledged), 100) if pledged else 0,
    }


def goal_percent(collected, target):
    return min(round(collected * 100 / target), 100) if target else 0
