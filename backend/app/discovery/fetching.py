"""Polite JSON HTTP fetching shared by network-backed discovery adapters.

Implements configurable timeouts, endpoint rotation, bounded retries with
exponential backoff, a minimum request interval, response size limits and
strict content-type validation. HTML/XML error pages are never parsed as JSON.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.discovery.base import AdapterFetchError

RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
JSON_CONTENT_TYPES = ("application/json", "application/osm3s+json")


class _RetryableFailure(Exception):
    pass


class _FatalFailure(Exception):
    pass


@dataclass(frozen=True)
class JsonFetchResult:
    data: Any
    endpoint: str
    attempts: int
    warnings: list[str]


def _is_json_content_type(value: str | None) -> bool:
    if not value:
        return False
    media_type = value.split(";", 1)[0].strip().lower()
    return media_type in JSON_CONTENT_TYPES or media_type.endswith("+json")


def _status_message(status_code: int, reason: str | None) -> str:
    reason_text = f" {reason}" if reason else ""
    return f"HTTP {status_code}{reason_text}".strip()


class PoliteJsonClient:
    """Sequential JSON client with endpoint rotation and polite pacing.

    Supports GET (optional query parameters) and form-encoded POST (used by
    the Overpass API interpreter).
    """

    def __init__(
        self,
        *,
        endpoints: list[str],
        timeout_seconds: float,
        max_retries: int,
        backoff_seconds: float,
        min_interval_seconds: float,
        max_response_bytes: int,
        user_agent: str,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.endpoints = [endpoint for endpoint in endpoints if endpoint]
        self.timeout_seconds = max(0.1, float(timeout_seconds))
        self.max_retries = max(0, int(max_retries))
        self.backoff_seconds = max(0.0, float(backoff_seconds))
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self.max_response_bytes = max(1, int(max_response_bytes))
        self.user_agent = user_agent
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request_at: float | None = None

    @property
    def total_attempts(self) -> int:
        return self.max_retries + 1

    def _throttle(self) -> None:
        if self.min_interval_seconds <= 0:
            return
        now = self._monotonic()
        if self._last_request_at is not None:
            elapsed = now - self._last_request_at
            remaining = self.min_interval_seconds - elapsed
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at = self._monotonic()

    def _read_attempt(
        self,
        client: httpx.Client,
        endpoint: str,
        *,
        params: dict[str, str] | None,
        form_data: dict[str, str] | None,
    ) -> Any:
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        try:
            if form_data is not None:
                response = client.post(
                    endpoint,
                    data=form_data,
                    headers={
                        **headers,
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                )
            else:
                response = client.get(endpoint, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise _RetryableFailure(
                f"request timed out after {self.timeout_seconds:g}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise _RetryableFailure(f"network error ({type(exc).__name__})") from exc

        if response.status_code >= 400:
            message = _status_message(response.status_code, response.reason_phrase)
            if response.status_code in RETRYABLE_STATUS_CODES or response.status_code >= 500:
                raise _RetryableFailure(message)
            raise _FatalFailure(message)

        content_type = response.headers.get("content-type")
        if not _is_json_content_type(content_type):
            shown = (content_type or "missing").split(";", 1)[0].strip() or "missing"
            raise _RetryableFailure(
                f"unexpected content type '{shown}' (expected JSON); the response was not parsed"
            )

        declared_length = response.headers.get("content-length")
        if declared_length:
            try:
                declared = int(declared_length)
            except ValueError:
                declared = 0
            if declared > self.max_response_bytes:
                raise _FatalFailure(
                    f"response is too large ({declared} bytes, limit {self.max_response_bytes})"
                )

        content = response.content
        if len(content) > self.max_response_bytes:
            raise _FatalFailure(
                f"response is too large ({len(content)} bytes, limit {self.max_response_bytes})"
            )

        try:
            text = content.decode(response.encoding or "utf-8")
        except (UnicodeDecodeError, LookupError):
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise _RetryableFailure("response body is not valid UTF-8 JSON") from exc
        try:
            return json.loads(text.lstrip("\ufeff"))
        except ValueError as exc:
            raise _RetryableFailure("response body is not valid JSON") from exc

    def _fetch(
        self,
        *,
        params: dict[str, str] | None = None,
        form_data: dict[str, str] | None = None,
    ) -> JsonFetchResult:
        if not self.endpoints:
            raise AdapterFetchError(
                "No endpoint is configured for this source",
                code="source_not_configured",
                attempts=0,
            )

        errors: list[str] = []
        last_error = "unknown error"
        with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as client:
            for attempt in range(1, self.total_attempts + 1):
                endpoint = self.endpoints[(attempt - 1) % len(self.endpoints)]
                if attempt > 1:
                    delay = self.backoff_seconds * (2 ** (attempt - 2))
                    if delay > 0:
                        self._sleep(delay)
                self._throttle()
                try:
                    data = self._read_attempt(
                        client, endpoint, params=params, form_data=form_data
                    )
                except _FatalFailure as exc:
                    errors.append(f"attempt {attempt}: {exc}")
                    message = f"Source request failed: {exc}"
                    raise AdapterFetchError(
                        message,
                        code="source_http_error",
                        attempts=attempt,
                        errors=errors,
                    ) from exc
                except _RetryableFailure as exc:
                    last_error = str(exc)
                    errors.append(f"attempt {attempt}: {last_error}")
                    continue

                warnings: list[str] = []
                if attempt > 1:
                    warnings.append(
                        f"Source answered on attempt {attempt} via {endpoint} after a failed request"
                    )
                return JsonFetchResult(
                    data=data,
                    endpoint=endpoint,
                    attempts=attempt,
                    warnings=warnings,
                )

        summary = "; ".join(errors[-3:]) if errors else last_error
        raise AdapterFetchError(
            f"Source request failed after {self.total_attempts} attempt(s): {summary}",
            code="source_request_failed",
            attempts=self.total_attempts,
            errors=errors,
        )

    def get_json(self, *, params: dict[str, str] | None = None) -> JsonFetchResult:
        """GET a JSON document with retries, rotation and pacing."""
        return self._fetch(params=params)

    def post_form_json(self, data: dict[str, str]) -> JsonFetchResult:
        """POST a form-encoded request (Overpass ``data=<query>``) expecting JSON."""
        return self._fetch(form_data=data)
