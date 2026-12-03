from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from ..config import settings
from ..db import get_db
from ..models import Contributor, Event, EventUpdate, Payment, User
from ..services import contributor_rows, event_totals, goal_percent

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def ago(dt):
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    s = int((datetime.now(timezone.utc) - dt).total_seconds())
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


templates.env.filters["ugx"] = lambda n: f"UGX {int(n):,}"
templates.env.filters["ago"] = ago


def ctx(**extra):
    return {"base": settings.public_base_url, "support": settings.support_email, **extra}


@router.get("/", response_class=HTMLResponse)
def landing(request: Request):
    return templates.TemplateResponse(request, "landing.html", ctx())


@router.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return templates.TemplateResponse(request, "privacy.html", ctx())


@router.get("/s/{token}", response_class=HTMLResponse)
def public_summary(token: str, request: Request, db=Depends(get_db)):
    ev = db.scalar(select(Event).where(Event.share_token == token))
    if not ev:
        return templates.TemplateResponse(request, "inactive.html", ctx(), status_code=404)

    totals = event_totals(db, ev.id)
    progress = goal_percent(totals["collected"], ev.target_amount)
    show_all = request.query_params.get("all") == "1"

    # Names and amounts are only loaded when the privacy mode allows them.
    rows, recent = [], []
    if ev.share_mode in ("names", "amounts"):
        rows = contributor_rows(db, ev.id)
        recent = db.execute(
            select(Payment, Contributor.name)
            .join(Contributor, Contributor.id == Payment.contributor_id)
            .where(Payment.event_id == ev.id, Payment.deleted_at.is_(None))
            .order_by(Payment.created_at.desc())
            .limit(50 if show_all else 8)
        ).all()

    updates = db.scalars(
        select(EventUpdate).where(EventUpdate.event_id == ev.id).order_by(EventUpdate.id.desc()).limit(10)
    ).all()
    owner = db.get(User, ev.owner_id)
    organizer = (owner.display_name or owner.email.split("@")[0]) if owner else ""

    return templates.TemplateResponse(request, "summary.html", ctx(
        ev=ev, t=totals, rows=rows, recent=recent, updates=updates, show_all=show_all,
        organizer=organizer, url=f"{settings.public_base_url}/s/{token}",
        goal_percent=progress,
    ))
