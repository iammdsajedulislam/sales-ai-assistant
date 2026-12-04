"""User, team, salesperson, target and settings management."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, get_scope, require_admin
from ..models import Role, Sale, Salesperson, Target, Team, User
from ..scope import DataScope
from ..security import hash_password, validate_password_strength
from ..services.importer import upsert_target
from ..services.settings_store import DEFAULTS, all_settings, set_setting
from .auth import user_out

router = APIRouter(prefix="/api", tags=["admin"])


# ----------------------------------------------------------------------- users
class UserIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    full_name: str = Field(min_length=1, max_length=160)
    role: Role
    password: str | None = None
    team_id: int | None = None
    salesperson_id: int | None = None
    is_active: bool = True


def _validate_links(db: Session, body: UserIn) -> None:
    if body.role == Role.manager and not body.team_id:
        raise HTTPException(400, "A manager must be assigned to a team.")
    if body.role == Role.salesperson and not body.salesperson_id:
        raise HTTPException(400, "A salesperson login must be linked to a salesperson profile.")
    if body.team_id and db.get(Team, body.team_id) is None:
        raise HTTPException(400, "Team not found.")
    if body.salesperson_id and db.get(Salesperson, body.salesperson_id) is None:
        raise HTTPException(400, "Salesperson not found.")


@router.get("/users")
def list_users(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [user_out(u) for u in db.scalars(select(User).order_by(User.role, User.full_name))]


@router.post("/users")
def create_user(body: UserIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    _validate_links(db, body)
    if not body.password or (err := validate_password_strength(body.password)):
        raise HTTPException(400, err if body.password else "Password is required.")
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(400, "A user with this email already exists.")
    u = User(email=body.email.strip().lower(), full_name=body.full_name.strip(), role=body.role,
             hashed_password=hash_password(body.password), is_active=body.is_active,
             team_id=body.team_id if body.role == Role.manager else None,
             salesperson_id=body.salesperson_id if body.role == Role.salesperson else None)
    db.add(u)
    db.commit()
    return user_out(u)


@router.put("/users/{uid}")
def update_user(uid: int, body: UserIn, me: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "User not found")
    _validate_links(db, body)
    if u.id == me.id and (body.role != Role.admin or not body.is_active):
        raise HTTPException(400, "You cannot remove your own admin access.")
    u.email, u.full_name, u.role, u.is_active = body.email.strip().lower(), body.full_name.strip(), body.role, body.is_active
    u.team_id = body.team_id if body.role == Role.manager else None
    u.salesperson_id = body.salesperson_id if body.role == Role.salesperson else None
    if body.password:
        if err := validate_password_strength(body.password):
            raise HTTPException(400, err)
        u.hashed_password = hash_password(body.password)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "A user with this email already exists.")
    return user_out(u)


@router.delete("/users/{uid}")
def delete_user(uid: int, me: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "User not found")
    if u.id == me.id:
        raise HTTPException(400, "You cannot delete your own account.")
    u.is_active = False  # soft delete keeps audit history (uploads, chats)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------- teams
class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    region: str | None = None


@router.get("/teams")
def list_teams(user: User = Depends(get_current_user), scope: DataScope = Depends(get_scope),
               db: Session = Depends(get_db)):
    out = []
    for t in db.scalars(select(Team).order_by(Team.name)):
        if scope.can_see_team(t.id) or user.role == Role.admin:
            out.append({"id": t.id, "name": t.name, "region": t.region,
                        "members": sum(1 for s in t.salespeople if s.is_active)})
    return out


@router.post("/teams")
def create_team(body: TeamIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    t = Team(name=body.name.strip(), region=body.region)
    db.add(t)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "A team with this name already exists.")
    return {"id": t.id, "name": t.name, "region": t.region, "members": 0}


@router.put("/teams/{tid}")
def update_team(tid: int, body: TeamIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    t = db.get(Team, tid)
    if t is None:
        raise HTTPException(404, "Team not found")
    t.name, t.region = body.name.strip(), body.region
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "A team with this name already exists.")
    return {"id": t.id, "name": t.name, "region": t.region}


# ----------------------------------------------------------------- salespeople
class SalespersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str | None = None
    team_id: int | None = None
    is_active: bool = True


def sp_out(s: Salesperson) -> dict:
    return {"id": s.id, "name": s.name, "email": s.email, "team_id": s.team_id,
            "team": s.team.name if s.team else None, "is_active": s.is_active}


@router.get("/salespeople")
def list_salespeople(scope: DataScope = Depends(get_scope), db: Session = Depends(get_db)):
    return [sp_out(s) for s in db.scalars(select(Salesperson).order_by(Salesperson.name))
            if scope.can_see_salesperson(s)]


@router.post("/salespeople")
def create_salesperson(body: SalespersonIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = Salesperson(name=body.name.strip(), email=body.email, team_id=body.team_id, is_active=body.is_active)
    db.add(s)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "A salesperson with this name already exists.")
    return sp_out(s)


@router.put("/salespeople/{sid}")
def update_salesperson(sid: int, body: SalespersonIn, _: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    s = db.get(Salesperson, sid)
    if s is None:
        raise HTTPException(404, "Salesperson not found")
    s.name, s.email, s.team_id, s.is_active = body.name.strip(), body.email, body.team_id, body.is_active
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "A salesperson with this name already exists.")
    return sp_out(s)


# --------------------------------------------------------------------- targets
class TargetIn(BaseModel):
    month: str = Field(description="YYYY-MM")
    amount: float = Field(ge=0)
    salesperson_id: int | None = None
    team_id: int | None = None


def _month(s: str) -> date:
    try:
        y, m = s[:7].split("-")
        return date(int(y), int(m), 1)
    except ValueError:
        raise HTTPException(400, "month must be YYYY-MM")


@router.get("/targets")
def list_targets(month: str | None = None, scope: DataScope = Depends(get_scope), db: Session = Depends(get_db)):
    stmt = scope.apply_targets(select(Target))
    if month:
        stmt = stmt.where(Target.month == _month(month))
    stmt = stmt.order_by(Target.month.desc())
    out = []
    for t in db.scalars(stmt.limit(2000)):
        sp = db.get(Salesperson, t.salesperson_id) if t.salesperson_id else None
        team = db.get(Team, t.team_id) if t.team_id else None
        out.append({"id": t.id, "month": t.month.strftime("%Y-%m"), "amount": float(t.amount),
                    "salesperson_id": t.salesperson_id, "salesperson": sp.name if sp else None,
                    "team_id": t.team_id, "team": team.name if team else (sp.team.name if sp and sp.team else None),
                    "level": "salesperson" if sp else "team"})
    return out


@router.put("/targets")
def set_target(body: TargetIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    if bool(body.salesperson_id) == bool(body.team_id):
        raise HTTPException(400, "Set exactly one of salesperson_id or team_id.")
    if body.salesperson_id and db.get(Salesperson, body.salesperson_id) is None:
        raise HTTPException(400, "Salesperson not found.")
    if body.team_id and db.get(Team, body.team_id) is None:
        raise HTTPException(400, "Team not found.")
    t = upsert_target(db, _month(body.month), Decimal(str(body.amount)), body.salesperson_id, body.team_id)
    db.commit()
    return {"id": t.id, "ok": True}


@router.delete("/targets/{tid}")
def delete_target(tid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    t = db.get(Target, tid)
    if t is None:
        raise HTTPException(404, "Target not found")
    db.delete(t)
    db.commit()
    return {"ok": True}


# -------------------------------------------------------------------- settings
class SettingsIn(BaseModel):
    company_name: str | None = None
    currency: str | None = Field(None, max_length=8)
    fiscal_year_start_month: str | None = None


@router.get("/settings")
def get_settings(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..ai.service import ai_engine
    from ..config import settings
    return {**all_settings(db), "ai_engine": ai_engine(), "claude_model": settings.claude_model,
            "sales_rows": db.scalar(select(func.count(Sale.id)))}


@router.put("/settings")
def put_settings(body: SettingsIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    for k, v in body.model_dump(exclude_none=True).items():
        if k in DEFAULTS:
            set_setting(db, k, str(v).strip())
    db.commit()
    return all_settings(db)
