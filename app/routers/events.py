from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_, select

from ..auth import current_user
from ..config import settings
from ..db import get_db
from ..emailer import send_invite
from ..limits import can_do
from ..models import Contributor, Event, EventMember, EventUpdate, Payment, User, new_token, now
from ..services import contributor_rows, event_totals, goal_percent

router = APIRouter(prefix="/v1", tags=["events"])


# ---------- shapes ----------
class EventIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    type: Literal["wedding", "funeral", "fundraiser", "other"] = "fundraiser"
    for_whom: str = Field(default="", max_length=120)
    description: str = ""
    payment_instructions: str = ""
    target_amount: int = Field(default=0, ge=0)
    deadline: date | None = None


class ContributorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = None
    email: str | None = None
    pledged_amount: int = Field(default=0, ge=0)
    note: str = ""


class PaymentIn(BaseModel):
    amount: int = Field(gt=0)
    method: Literal["cash", "mobile_money", "bank", "other"] = "cash"
    paid_on: date | None = None
    note: str = ""


class ShareIn(BaseModel):
    mode: Literal["totals", "names", "amounts"] = "totals"
    reset: bool = False


class StatusIn(BaseModel):
    status: Literal["active", "closed"]


class UpdateIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = ""


class MemberIn(BaseModel):
    email: EmailStr


# ---------- helpers ----------
def get_event(db, event_id: int, user: User, owner_only: bool = False) -> Event:
    ev = db.get(Event, event_id)
    if ev and ev.owner_id == user.id:
        return ev
    if ev and not owner_only and db.scalar(
        select(EventMember.id).where(EventMember.event_id == ev.id, EventMember.email == user.email)
    ):
        return ev
    raise HTTPException(404, "Event not found")


def event_out(db, ev: Event) -> dict:
    owner = db.get(User, ev.owner_id)
    totals = event_totals(db, ev.id)
    return {
        "id": ev.id, "title": ev.title, "type": ev.type, "for_whom": ev.for_whom,
        "description": ev.description, "payment_instructions": ev.payment_instructions,
        "target_amount": ev.target_amount, "deadline": ev.deadline, "status": ev.status,
        "organizer": (owner.display_name or owner.email.split("@")[0]) if owner else "",
        "share_mode": ev.share_mode, "share_url": f"{settings.public_base_url}/s/{ev.share_token}",
        "goal_percent": goal_percent(totals["collected"], ev.target_amount),
        **totals,
    }


def contrib_out(c: Contributor, paid: int) -> dict:
    return {
        "id": c.id, "name": c.name, "phone": c.phone, "email": c.email, "note": c.note,
        "pledged_amount": c.pledged_amount, "paid": paid, "balance": max(c.pledged_amount - paid, 0),
    }


def my_event_ids(user: User):
    member_of = select(EventMember.event_id).where(EventMember.email == user.email)
    return select(Event.id).where(or_(Event.owner_id == user.id, Event.id.in_(member_of)))


# ---------- events ----------
@router.post("/events")
def create_event(body: EventIn, db=Depends(get_db), user: User = Depends(current_user)):
    can_do(db, user, "create_event")
    ev = Event(owner_id=user.id, **body.model_dump())
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return event_out(db, ev)


@router.get("/events")
def list_events(db=Depends(get_db), user: User = Depends(current_user)):
    evs = db.scalars(
        select(Event).where(Event.id.in_(my_event_ids(user))).order_by(Event.created_at.desc())
    ).all()
    return [event_out(db, e) for e in evs]


@router.get("/events/{event_id}")
def event_detail(event_id: int, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user)
    return {**event_out(db, ev), "contributors": [contrib_out(c, p) for c, p in contributor_rows(db, ev.id)]}


@router.patch("/events/{event_id}")
def update_event(event_id: int, body: EventIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    for k, v in body.model_dump().items():
        setattr(ev, k, v)
    db.commit()
    return event_out(db, ev)


@router.post("/events/{event_id}/status")
def set_status(event_id: int, body: StatusIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    ev.status = body.status
    db.commit()
    return event_out(db, ev)


@router.delete("/events/{event_id}")
def delete_event(event_id: int, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    db.delete(ev)
    db.commit()
    return {"ok": True}


# ---------- contributors ----------
@router.post("/events/{event_id}/contributors")
def add_contributor(event_id: int, body: ContributorIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user)
    can_do(db, user, "add_contributor", event=ev)
    c = Contributor(event_id=ev.id, **body.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return contrib_out(c, 0)


@router.patch("/contributors/{cid}")
def edit_contributor(cid: int, body: ContributorIn, db=Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Contributor, cid)
    if not c:
        raise HTTPException(404, "Contributor not found")
    get_event(db, c.event_id, user)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    db.commit()
    paid = dict((x.id, p) for x, p in contributor_rows(db, c.event_id)).get(c.id, 0)
    return contrib_out(c, paid)


@router.delete("/contributors/{cid}")
def delete_contributor(cid: int, db=Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Contributor, cid)
    if not c:
        raise HTTPException(404, "Contributor not found")
    get_event(db, c.event_id, user)
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.get("/contributors/{cid}/payments")
def list_payments(cid: int, db=Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Contributor, cid)
    if not c:
        raise HTTPException(404, "Contributor not found")
    get_event(db, c.event_id, user)
    rows = db.scalars(
        select(Payment).where(Payment.contributor_id == cid, Payment.deleted_at.is_(None)).order_by(Payment.id.desc())
    ).all()
    return [
        {"id": p.id, "amount": p.amount, "method": p.method, "paid_on": p.paid_on,
         "note": p.note, "recorded_by": p.recorded_by}
        for p in rows
    ]


# ---------- payments ----------
@router.post("/contributors/{cid}/payments")
def add_payment(cid: int, body: PaymentIn, db=Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Contributor, cid)
    if not c:
        raise HTTPException(404, "Contributor not found")
    ev = get_event(db, c.event_id, user)
    db.add(Payment(
        contributor_id=c.id, event_id=ev.id, amount=body.amount, method=body.method,
        paid_on=body.paid_on or date.today(), note=body.note, recorded_by=user.email,
    ))
    db.commit()
    return {"ok": True, **event_totals(db, ev.id)}


@router.delete("/payments/{pid}")
def delete_payment(pid: int, db=Depends(get_db), user: User = Depends(current_user)):
    p = db.get(Payment, pid)
    if not p or p.deleted_at:
        raise HTTPException(404, "Payment not found")
    get_event(db, p.event_id, user)
    p.deleted_at = now()  # soft delete keeps the audit trail
    db.commit()
    return {"ok": True}


# ---------- sharing ----------
@router.post("/events/{event_id}/share")
def update_share(event_id: int, body: ShareIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    ev.share_mode = body.mode
    if body.reset:
        ev.share_token = new_token()  # old link stops working immediately
    db.commit()
    return {"url": f"{settings.public_base_url}/s/{ev.share_token}", "mode": ev.share_mode}


# ---------- updates ----------
@router.post("/events/{event_id}/updates")
def post_update(event_id: int, body: UpdateIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user)
    u = EventUpdate(event_id=ev.id, title=body.title, body=body.body, created_by=user.email)
    db.add(u)
    db.commit()
    return {"ok": True, "id": u.id}


@router.get("/events/{event_id}/updates")
def list_updates(event_id: int, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user)
    rows = db.scalars(select(EventUpdate).where(EventUpdate.event_id == ev.id).order_by(EventUpdate.id.desc())).all()
    return [{"id": u.id, "title": u.title, "body": u.body, "created_at": u.created_at} for u in rows]


@router.delete("/updates/{uid}")
def delete_update(uid: int, db=Depends(get_db), user: User = Depends(current_user)):
    u = db.get(EventUpdate, uid)
    if not u:
        raise HTTPException(404, "Update not found")
    get_event(db, u.event_id, user)
    db.delete(u)
    db.commit()
    return {"ok": True}


# ---------- committee ----------
@router.post("/events/{event_id}/members")
def invite_member(event_id: int, body: MemberIn, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    email = body.email.lower().strip()
    if email == user.email:
        raise HTTPException(400, "You already own this event.")
    exists = db.scalar(select(EventMember.id).where(EventMember.event_id == ev.id, EventMember.email == email))
    if not exists:
        db.add(EventMember(event_id=ev.id, email=email, role="editor"))
        db.commit()
    try:
        send_invite(email, ev.title, user.display_name or user.email)
    except Exception:
        pass  # the invite works even if the email fails; they just won't be told
    return {"ok": True}


@router.get("/events/{event_id}/members")
def list_members(event_id: int, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user)
    owner = db.get(User, ev.owner_id)
    members = db.scalars(select(EventMember).where(EventMember.event_id == ev.id)).all()
    return [{"id": 0, "email": owner.email, "role": "owner"}] + [
        {"id": m.id, "email": m.email, "role": m.role} for m in members
    ]


@router.delete("/events/{event_id}/members/{mid}")
def remove_member(event_id: int, mid: int, db=Depends(get_db), user: User = Depends(current_user)):
    ev = get_event(db, event_id, user, owner_only=True)
    m = db.get(EventMember, mid)
    if not m or m.event_id != ev.id:
        raise HTTPException(404, "Member not found")
    db.delete(m)
    db.commit()
    return {"ok": True}


# ---------- activity ----------
@router.get("/activity")
def activity(limit: int = 30, db=Depends(get_db), user: User = Depends(current_user)):
    q = (
        select(Payment, Contributor.name, Event.title)
        .join(Contributor, Contributor.id == Payment.contributor_id)
        .join(Event, Event.id == Payment.event_id)
        .where(Payment.event_id.in_(my_event_ids(user)), Payment.deleted_at.is_(None))
        .order_by(Payment.created_at.desc())
        .limit(max(1, min(limit, 100)))
    )
    return [
        {"payment_id": p.id, "event_id": p.event_id, "event": title, "contributor_id": p.contributor_id,
         "name": name, "amount": p.amount, "method": p.method, "at": p.created_at}
        for p, name, title in db.execute(q).all()
    ]
