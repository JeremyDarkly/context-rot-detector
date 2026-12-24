"""Minimal LaunchDarkly REST client. Token from Keychain (ld-api-token); never printed."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from dotenv import find_dotenv, load_dotenv

from . import secrets

load_dotenv(find_dotenv(usecwd=True))
BASE = "https://app.launchdarkly.com/api/v2"
PROJECT = os.environ["LD_PROJECT_KEY"]
ENV = os.environ["LD_ENVIRONMENT_KEY"]


class _RetryOn429(httpx.HTTPTransport):
    """Back off and retry when LaunchDarkly rate-limits a request."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        for attempt in range(5):
            resp = super().handle_request(request)
            if resp.status_code != 429 or attempt == 4:
                return resp
            resp.close()
            reset = resp.headers.get("X-Ratelimit-Reset")  # epoch milliseconds
            wait = max(0.5, int(reset) / 1000 - time.time()) if reset and reset.isdigit() else 2**attempt
            time.sleep(min(wait, 30))
        return resp


def client() -> httpx.Client:
    token = secrets.get(secrets.LD_API_TOKEN)
    return httpx.Client(
        base_url=BASE,
        headers={"Authorization": token, "LD-API-Version": "beta"},
        timeout=30,
        transport=_RetryOn429(),
    )


def check(resp: httpx.Response) -> Any:
    if resp.status_code >= 400:
        raise SystemExit(f"{resp.request.method} {resp.request.url.path} -> {resp.status_code}: {resp.text[:800]}")
    return resp.json() if resp.content else None
