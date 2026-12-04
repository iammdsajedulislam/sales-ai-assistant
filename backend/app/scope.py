"""Row-level data access rules.

Every analytics query goes through ``DataScope.apply`` so a user can never read
sales outside their permission, whether the request comes from the dashboard,
reports, or the AI chatbot.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import false
from sqlalchemy.orm import Session

from .models import Role, Sale, Salesperson, Target, User


@dataclass(frozen=True)
class DataScope:
    role: Role
    team_ids: frozenset[int] | None = None  # None = unrestricted
    salesperson_ids: frozenset[int] | None = None  # None = unrestricted
    description: str = ""

    @property
    def unrestricted(self) -> bool:
        return self.team_ids is None and self.salesperson_ids is None

    def apply(self, stmt, sale=Sale):
        if self.team_ids is not None:
            stmt = stmt.where(sale.team_id.in_(self.team_ids) if self.team_ids else false())
        if self.salesperson_ids is not None:
            stmt = stmt.where(
                sale.salesperson_id.in_(self.salesperson_ids) if self.salesperson_ids else false()
            )
        return stmt

    def apply_targets(self, stmt):
        if self.salesperson_ids is not None:
            stmt = stmt.where(
                Target.salesperson_id.in_(self.salesperson_ids) if self.salesperson_ids else false()
            )
        if self.team_ids is not None:
            # Managers see their team's target and their team members' targets.
            stmt = stmt.where(
                (Target.team_id.in_(self.team_ids))
                | (Target.salesperson_id.in_(
                    Salesperson.__table__.select()
                    .with_only_columns(Salesperson.id)
                    .where(Salesperson.team_id.in_(self.team_ids))
                    .scalar_subquery()
                ))
                if self.team_ids
                else false()
            )
        return stmt

    def can_see_team(self, team_id: int) -> bool:
        if self.salesperson_ids is not None:
            return False
        return self.team_ids is None or team_id in self.team_ids

    def can_see_salesperson(self, sp: Salesperson) -> bool:
        if self.salesperson_ids is not None:
            return sp.id in self.salesperson_ids
        if self.team_ids is not None:
            return sp.team_id in self.team_ids
        return True


def scope_for(user: User, db: Session | None = None) -> DataScope:
    if user.role == Role.admin:
        return DataScope(role=user.role, description="Full company data (admin).")
    if user.role == Role.manager:
        ids = frozenset([user.team_id]) if user.team_id else frozenset()
        team = user.team.name if user.team else "no team assigned"
        return DataScope(role=user.role, team_ids=ids, description=f"Team data only: {team}.")
    ids = frozenset([user.salesperson_id]) if user.salesperson_id else frozenset()
    name = user.salesperson.name if user.salesperson else "no salesperson profile linked"
    return DataScope(role=user.role, salesperson_ids=ids, description=f"Own sales only: {name}.")
