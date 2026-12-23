"""Minimal LaunchDarkly REST client. Token from Keychain (ld-api-token); never printed."""

from __future__ import annotations

import os
from typing import Any

import httpx
from dotenv import find_dotenv, load_dotenv

from context_rot import secrets

load_dotenv(find_dotenv(usecwd=True))
BASE = "https://app.launchdarkly.com/api/v2"
PROJECT = os.environ["LD_PROJECT_KEY"]
ENV = os.environ["LD_ENVIRONMENT_KEY"]


def client() -> httpx.Client:
    token = secrets.get(secrets.LD_API_TOKEN)
    return httpx.Client(
        base_url=BASE,
        headers={"Authorization": token, "LD-API-Version": "beta"},
        timeout=30,
    )


def check(resp: httpx.Response) -> Any:
    if resp.status_code >= 400:
        raise SystemExit(f"{resp.request.method} {resp.request.url.path} -> {resp.status_code}: {resp.text[:800]}")
    return resp.json() if resp.content else None
