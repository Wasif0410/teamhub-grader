"""Workspace models: tenants, their members and pending invitations."""

from datetime import date, datetime

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teamhub.core import clock, timeutil
from teamhub.core.db import Base, UTCDateTime
from teamhub.modules.accounts.models import User

OWNER = "owner"
ADMIN = "admin"
MEMBER = "member"
VIEWER = "viewer"
GUEST = "guest"

ROLES = (OWNER, ADMIN, MEMBER, VIEWER, GUEST)
ADMIN_ROLES = frozenset({OWNER, ADMIN})
# Roles that occupy a paid seat; viewers and guests are free.
SEAT_ROLES = frozenset({OWNER, ADMIN, MEMBER})
# Roles that can be granted through an invitation or a role change.
ASSIGNABLE_ROLES = (ADMIN, MEMBER, VIEWER, GUEST)


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    timezone: Mapped[str] = mapped_column(String(64), default=timeutil.DEFAULT_TIMEZONE)
    locale: Mapped[str] = mapped_column(String(10), default="en")
    working_days: Mapped[str] = mapped_column(String(32), default="mon,tue,wed,thu,fri")
    week_start: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now, onupdate=clock.now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def working_day_numbers(self) -> tuple[int, ...]:
        return timeutil.parse_working_days(self.working_days)

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def today(self) -> date:
        """Today's date in the workspace timezone."""
        return clock.today_in(self.timezone)

    def __repr__(self) -> str:
        return f"<Workspace id={self.id} name={self.name!r}>"


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now, onupdate=clock.now)

    workspace: Mapped[Workspace] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(foreign_keys=[user_id])

    @property
    def is_admin(self) -> bool:
        return self.role in ADMIN_ROLES

    @property
    def uses_seat(self) -> bool:
        return self.role in SEAT_ROLES

    def __repr__(self) -> str:
        return f"<Membership workspace={self.workspace_id} user={self.user_id} role={self.role}>"


class Invitation(Base):
    __tablename__ = "invitations"

    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    accepted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    workspace: Mapped[Workspace] = relationship()
    invited_by: Mapped[User | None] = relationship(foreign_keys=[invited_by_id])

    def status_at(self, now: datetime) -> str:
        if self.accepted_at is not None:
            return self.ACCEPTED
        if self.revoked_at is not None:
            return self.REVOKED
        if now >= self.expires_at:
            return self.EXPIRED
        return self.PENDING

    @property
    def status(self) -> str:
        return self.status_at(clock.now())
