"""Background jobs for the plans module."""

import logging
from datetime import timedelta
from typing import Any

from teamhub.core import jobs

from . import service

log = logging.getLogger(__name__)

EXPIRE_TRIALS = "plans.expire_trials"


def expire_trials(payload: dict[str, Any]) -> None:
    expired = service.expire_trials()
    if expired:
        log.info("ended trials for workspaces %s", expired)


def register_jobs() -> None:
    jobs.register_periodic(EXPIRE_TRIALS, timedelta(hours=1), expire_trials)
