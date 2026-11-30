# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Whether this request is an administrator viewing as someone (fix 57).

Set for the request by require_user (app.services.access) when its token is a
View-as one: the Console then shows what that person sees, and writes
nothing on their behalf -- no request that changes anything is taken (the
read-only middleware in main.py), and no "advice shown" note is made for
them (app.models.advice), since they saw nothing.
"""
from contextvars import ContextVar

viewing_as: ContextVar = ContextVar("viewing_as", default=None)    # the admin's name, or None
