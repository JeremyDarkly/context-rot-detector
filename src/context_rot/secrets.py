"""Secrets from the macOS Keychain, read at most once per process.

Every read can raise a Keychain dialog, so callers go through `get()`, which
caches. Values are never logged or printed.
"""

from __future__ import annotations

import os
from functools import cache

import keyring

CONFLUENCE_TOKEN = "confluence-rot-token"
LD_SDK_KEY = "ld-sdk-key"
LD_API_TOKEN = "ld-api-token"
TYPESAFE_API_KEY = "typesafe-api-key"


class MissingSecret(RuntimeError):
    pass


@cache
def get(service: str) -> str:
    value = keyring.get_password(service, os.environ["USER"])
    if not value:
        raise MissingSecret(f"No Keychain item {service!r} for account {os.environ['USER']!r}")
    return value
