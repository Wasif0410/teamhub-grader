"""Source of truth for the 30 planted bugs (clean -> buggy string replacements).

Each entry: (id, slug, difficulty, file, old, new). ``old`` must occur exactly
once in ``file``. ``make_patches.py`` turns these into patches/bug_NN.patch.
Because replacements are string-based they can be re-generated against a
later version of the app even if line numbers have moved.
"""

BUGS = [
    (1, 'limit_zero_accepted', 'easy', 'teamhub/core/pagination.py', '    if limit < 1:\n', '    if limit < 0:\n'),
    (2, 'cursor_skips_row', 'medium', 'teamhub/core/pagination.py', '        last = items[-1]\n', '        last = rows[-1]\n'),
    (3, 'bearer_scheme_case', 'easy', 'teamhub/core/security.py', '    if scheme.lower() != "bearer" or not value.strip():\n', '    if scheme != "Bearer" or not value.strip():\n'),
    (4, 'session_api_delete_without_header', 'hard', 'teamhub/core/security.py', '    if is_api and request.method not in SAFE_METHODS and not request.headers.get("X-Requested-With"):\n', '    if is_api and request.method in ("POST", "PUT", "PATCH") and not request.headers.get("X-Requested-With"):\n'),
    (5, 'open_redirect_triple_slash', 'medium', 'teamhub/core/security.py', '    return not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//")\n', '    return not parts.scheme and not parts.netloc and target.startswith("/")\n'),
    (6, 'email_without_domain_dot', 'easy', 'teamhub/core/validation.py', 'EMAIL_RE = re.compile(r"^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")\n', 'EMAIL_RE = re.compile(r"^[^@\\s]+@[^@\\s]+$")\n'),
    (7, 'login_email_not_trimmed', 'easy', 'teamhub/modules/accounts/service.py',
     ['from teamhub.core.validation import Validator, normalize_email\n',
      '    return session.scalar(select(User).where(User.email == normalize_email(email)))\n'],
     ['from teamhub.core.validation import Validator\n',
      '    return session.scalar(select(User).where(User.email == email.lower()))\n']),
    (8, 'max_length_off_by_one', 'easy', 'teamhub/core/validation.py', '        elif max_length is not None and len(value) > max_length:\n', '        elif max_length is not None and len(value) >= max_length:\n'),
    (9, 'text_not_nfc', 'medium', 'teamhub/core/validation.py', '    return unicodedata.normalize("NFC", value).strip()\n', '    return unicodedata.normalize("NFD", value).strip()\n'),
    (10, 'method_not_allowed_code', 'easy', 'teamhub/core/errors.py', '    405: "method_not_allowed",\n', ''),
    (11, 'today_in_ignores_timezone', 'medium', 'teamhub/core/clock.py', '    return timeutil.local_date(now(), tz_name)\n', '    return now().date()\n'),
    (12, 'end_of_day_dst', 'hard', 'teamhub/core/timeutil.py', '    return start_of_day(day + timedelta(days=1), tz_name)\n', '    return start_of_day(day, tz_name) + timedelta(days=1)\n'),
    (13, 'working_days_between_interval', 'hard', 'teamhub/core/timeutil.py', '    for _ in range(extra):\n        current += timedelta(days=1)\n        if current.weekday() in allowed:\n            count += 1\n', '    for _ in range(extra):\n        if current.weekday() in allowed:\n            count += 1\n        current += timedelta(days=1)\n'),
    (14, 'add_working_days_from_weekend', 'hard', 'teamhub/core/timeutil.py', '    remaining = abs(count)\n    current = day\n', '    remaining = abs(count)\n    current = next_working_day(day, allowed)\n'),
    (15, 'backoff_exponent', 'medium', 'teamhub/core/jobs.py', '    return timedelta(seconds=min(base * 2 ** max(attempts - 1, 0), ceiling))\n', '    return timedelta(seconds=min(base * 2**attempts, ceiling))\n'),
    (16, 'job_extra_attempt', 'medium', 'teamhub/core/jobs.py', '        if job.attempts >= job.max_attempts:\n', '        if job.attempts > job.max_attempts:\n'),
    (17, 'daily_job_utc_time', 'hard', 'teamhub/core/jobs.py', '        due = _daily_due(row, periodic.daily_at, local_now)\n', '        due = _daily_due(row, periodic.daily_at, now)\n'),
    (18, 'default_locale_config_key', 'medium', 'teamhub/core/i18n.py', '        configured = current_app.config.get("DEFAULT_LOCALE", DEFAULT_LOCALE)\n', '        configured = current_app.config.get("LOCALE", DEFAULT_LOCALE)\n'),
    (19, 'handle_not_nfkc', 'medium', 'teamhub/modules/accounts/service.py', '    value = unicodedata.normalize("NFKC", value).strip().lstrip("@")\n', '    value = unicodedata.normalize("NFC", value).strip().lstrip("@")\n'),
    (20, 'revoked_token_accepted', 'easy', 'teamhub/modules/accounts/service.py', '    if token is None or token.revoked_at is not None:\n        return None\n    user = token.user\n', '    if token is None:\n        return None\n    user = token.user\n'),
    (21, 'password_min_length_off_by_one', 'easy', 'teamhub/modules/accounts/service.py', '    if len(value) < _min_password_length():\n', '    if len(value) <= _min_password_length():\n'),
    (22, 'short_name_handle_from_email', 'medium', 'teamhub/modules/accounts/service.py', '    base = _HANDLE_STRIP_RE.sub("", base.split(".")[0])\n    if len(base) < HANDLE_MIN_LENGTH:\n', '    base = _HANDLE_STRIP_RE.sub("", base.split(".")[0])\n    if len(base) <= HANDLE_MIN_LENGTH:\n'),
    (23, 'guest_sees_members', 'easy', 'teamhub/modules/workspaces/policies.py', '    return role is not None and role != GUEST\n', '    return role is not None or role != GUEST\n'),
    (24, 'revoke_invitation_of_other_workspace', 'medium', 'teamhub/modules/workspaces/service.py', '    if invitation is None or invitation.workspace_id != workspace.id:\n        raise NotFound("Invitation not found.")\n', '    if invitation is None:\n        raise NotFound("Invitation not found.")\n'),
    (25, 'daily_job_dedup_by_utc_date', 'hard', 'teamhub/core/jobs.py', '    return row is None or row.last_local_date != local_now.date().isoformat()\n', '    return row is None or row.last_scheduled_at.date() != local_now.date()\n'),
    (26, 'revoked_invitation_still_pending', 'medium', 'teamhub/modules/workspaces/service.py', '        Invitation.accepted_at.is_(None),\n        Invitation.revoked_at.is_(None),\n', '        Invitation.accepted_at.is_(None),\n'),
    (27, 'creator_keeps_access_after_leaving', 'hard', 'teamhub/modules/workspaces/service.py', '    if workspace is None or not is_member(user, workspace):\n', '    if workspace is None or (workspace.created_by_id != user.id and not is_member(user, workspace)):\n'),
    (28, 'weekday_names_not_trimmed', 'medium', 'teamhub/core/timeutil.py', '        key = value.strip().lower()[:3]\n', '        key = value.lower()[:3]\n'),
    (29, 'parse_datetime_keeps_offset', 'medium', 'teamhub/core/timeutil.py', '    return ensure_aware(parsed).astimezone(UTC)\n', '    return ensure_aware(parsed)\n'),
    (30, 'own_handle_conflicts', 'easy', 'teamhub/modules/accounts/service.py', '        if handle != user.handle and handle_taken(handle, exclude_user_id=user.id):\n', '        if handle_taken(handle):\n'),
]
