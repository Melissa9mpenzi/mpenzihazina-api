from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..auth import current_user
from ..db import get_db
from ..models import User

router = APIRouter(prefix="/v1", tags=["account"])


class ProfileIn(BaseModel):
    display_name: str = Field(default="", max_length=80)


def me_out(u: User) -> dict:
    return {"email": u.email, "display_name": u.display_name, "premium_until": u.premium_until}


@router.get("/me")
def get_me(user: User = Depends(current_user)):
    return me_out(user)


@router.patch("/me")
def update_me(body: ProfileIn, db=Depends(get_db), user: User = Depends(current_user)):
    user.display_name = body.display_name.strip()
    db.commit()
    return me_out(user)


@router.delete("/me")
def delete_me(db=Depends(get_db), user: User = Depends(current_user)):
    db.delete(user)  # events, contributors, payments, updates go with ON DELETE CASCADE
    db.commit()
    return {"ok": True}
