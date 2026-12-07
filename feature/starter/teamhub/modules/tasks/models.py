"""Task models: tasks, workspace labels and task watchers."""

from datetime import date, datetime

from sqlalchemy import Column, Date, Float, ForeignKey, Index, String, Table, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teamhub.core import clock
from teamhub.core.db import Base, UTCDateTime
from teamhub.modules.accounts.models import User
from teamhub.modules.projects.models import Project

TODO = "todo"
IN_PROGRESS = "in_progress"
IN_REVIEW = "in_review"
DONE = "done"
STATUSES = (TODO, IN_PROGRESS, IN_REVIEW, DONE)
OPEN_STATUSES = (TODO, IN_PROGRESS, IN_REVIEW)

PRIORITIES = ("none", "low", "medium", "high", "urgent")
# Sorting by priority uses this rank: urgent is the highest.
PRIORITY_RANK = {name: rank for rank, name in enumerate(PRIORITIES)}

task_labels = Table(
    "task_labels",
    Base.metadata,
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("label_id", ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Label(Base):
    __tablename__ = "labels"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(7))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)

    def __repr__(self) -> str:
        return f"<Label id={self.id} name={self.name!r}>"


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("project_id", "number"),
        Index("ix_tasks_project_id_status_position", "project_id", "status", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default=TODO)
    priority: Mapped[str] = mapped_column(String(10), default="none")
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    estimate: Mapped[int | None]
    position: Mapped[float] = mapped_column(Float, default=0.0)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now, onupdate=clock.now)

    project: Mapped[Project] = relationship()
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    labels: Mapped[list[Label]] = relationship(secondary=task_labels, order_by=Label.name)
    watchers: Mapped[list["TaskWatcher"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def key(self) -> str:
        """Human-readable key such as ``WEB-42``."""
        return f"{self.project.key}-{self.number}"

    @property
    def is_done(self) -> bool:
        return self.status == DONE

    @property
    def priority_rank(self) -> int:
        return PRIORITY_RANK.get(self.priority, 0)

    @property
    def due_sort_date(self) -> date:
        """``due_date`` for sorting, with undated tasks last."""
        return self.due_date or date.max

    @property
    def label_ids(self) -> list[int]:
        return sorted(label.id for label in self.labels)

    @property
    def watcher_ids(self) -> list[int]:
        return sorted(w.user_id for w in self.watchers)

    def is_overdue(self, today: date) -> bool:
        return self.due_date is not None and not self.is_done and self.due_date < today

    def __repr__(self) -> str:
        return f"<Task id={self.id} number={self.number}>"


class TaskWatcher(Base):
    __tablename__ = "task_watchers"

    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)

    task: Mapped[Task] = relationship(back_populates="watchers")
    user: Mapped[User] = relationship()
