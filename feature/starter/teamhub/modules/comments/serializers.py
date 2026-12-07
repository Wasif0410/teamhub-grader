"""JSON representations of comments."""

from typing import Any

from teamhub.core import timeutil
from teamhub.modules.accounts.serializers import user_summary

from . import service
from .models import Comment


def comment(c: Comment) -> dict[str, Any]:
    return {
        "id": c.id,
        "task_id": c.task_id,
        "author": user_summary(c.author) if c.author is not None else None,
        "body": c.body,
        "mentions": [user_summary(m.user) for m in c.mentions],
        "created_at": timeutil.isoformat(c.created_at),
        "updated_at": timeutil.isoformat(c.updated_at),
        "edited_at": timeutil.isoformat(c.edited_at),
        "editable_until": timeutil.isoformat(service.editable_until(c)),
    }
