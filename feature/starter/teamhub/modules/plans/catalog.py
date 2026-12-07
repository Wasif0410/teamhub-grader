"""The plan catalog. Prices and billing live outside Teamhub; only limits matter here."""

from dataclasses import dataclass

MB = 1024 * 1024
GB = 1024 * MB

RESOURCES = ("projects", "members", "guests", "storage")


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    max_projects: int | None
    max_members: int | None
    storage_bytes: int | None
    # Free guests allowed per occupied seat; ``None`` means guests are unlimited.
    guests_per_seat: int | None = None
    rank: int = 0

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "limits": {
                "projects": self.max_projects,
                "members": self.max_members,
                "storage_bytes": self.storage_bytes,
                "guests_per_seat": self.guests_per_seat,
            },
        }


FREE = Plan("free", "Free", max_projects=3, max_members=5, storage_bytes=100 * MB, guests_per_seat=3, rank=0)
TEAM = Plan("team", "Team", max_projects=50, max_members=50, storage_bytes=10 * GB, rank=1)
BUSINESS = Plan("business", "Business", max_projects=None, max_members=500, storage_bytes=100 * GB, rank=2)

PLANS: dict[str, Plan] = {plan.code: plan for plan in (FREE, TEAM, BUSINESS)}
DEFAULT_PLAN = FREE.code


def format_bytes(size: int | None) -> str:
    if size is None:
        return "unlimited"
    for unit, factor in (("GB", GB), ("MB", MB), ("KB", 1024)):
        if size >= factor:
            value = size / factor
            return f"{value:.0f} {unit}" if value == int(value) else f"{value:.1f} {unit}"
    return f"{size} B"
