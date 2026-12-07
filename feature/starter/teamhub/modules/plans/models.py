"""Plan state per workspace."""

from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teamhub.core import clock
from teamhub.core.db import Base, UTCDateTime
from teamhub.modules.workspaces.models import Workspace

from .catalog import DEFAULT_PLAN


class WorkspacePlan(Base):
    """The base plan of a workspace plus its (single) trial.

    While a trial is running the workspace gets ``trial_plan``; afterwards it
    falls back to ``plan``. Nothing is deleted when that happens: creating
    more of a resource is blocked until usage is back under the limit.
    """

    __tablename__ = "workspace_plans"

    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    plan: Mapped[str] = mapped_column(String(20), default=DEFAULT_PLAN)
    trial_plan: Mapped[str | None] = mapped_column(String(20))
    trial_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    trial_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    trial_ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    workspace: Mapped[Workspace] = relationship()

    def trial_active_at(self, now: datetime) -> bool:
        return (
            self.trial_plan is not None
            and self.trial_ended_at is None
            and self.trial_ends_at is not None
            and now < self.trial_ends_at
        )
