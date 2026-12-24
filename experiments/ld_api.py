"""Kept so the pilot scripts still import `ld_api`; the client now lives in the package."""

from context_rot.ld_api import BASE, ENV, PROJECT, check, client  # noqa: F401
