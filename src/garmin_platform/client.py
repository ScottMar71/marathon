"""Garmin Personal API access. Tokens and keys are never printed."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from garmin_platform.config import Settings, require_key_file
from garmin_platform.windows import SearchFailure


class ActivityFetchError(Exception):
    """A detail, workout, or file request failed."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}")


class PersonalApi:
    """Thin paced wrapper around Garmin's official client."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pacer = _Pacer(settings.request_interval_seconds)
        self._api_key: str | None = None
        self._authenticator: Any = None
        self._client: Any = None
        self._token: Any = None

    def __enter__(self) -> PersonalApi:
        from garmin_personal_api import (
            GarminPersonalApiClient,
            PersonalApiAuthenticator,
            resolve_api_key,
        )

        require_key_file(self._settings.key_file)
        self._api_key = resolve_api_key(key_file=str(self._settings.key_file))
        self._authenticator = PersonalApiAuthenticator().__enter__()
        self._token = self._authenticator.obtain_token(self._api_key)
        self._client = GarminPersonalApiClient(self._token.access_token).__enter__()
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._client is not None:
            self._client.__exit__(*exc_info)
        if self._authenticator is not None:
            self._authenticator.__exit__(*exc_info)
        self._api_key = None

    def __repr__(self) -> str:
        return "PersonalApi()"

    def token_expires_at(self) -> datetime:
        if self._token is None:
            raise RuntimeError("The Garmin client is not open")
        return datetime.fromtimestamp(self._token.expires_at, UTC)

    def profile(self) -> dict[str, Any]:
        payload = self._call(lambda: self._client.get_user_profile_settings())
        return payload if isinstance(payload, dict) else {}

    def search_page(self, start, end, offset: int, limit: int) -> list[dict[str, Any]]:
        def request() -> Any:
            return self._client.search_activities(
                start=offset,
                limit=limit,
                start_date=start,
                end_date=end,
            )

        try:
            payload = self._call(request, bisect_on_500=True)
        except SearchFailure:
            raise
        return _activity_list(payload)

    def activity(self, activity_id: int) -> dict[str, Any]:
        payload = self._call(lambda: self._client.get_activity(activity_id))
        if not isinstance(payload, dict):
            raise ActivityFetchError(204)
        return payload

    def workouts(self, activity_id: int) -> Any:
        return self._call(lambda: self._client.get_activity_workouts(activity_id))

    def download(self, activity_id: int) -> bytes:
        blob = self._call(lambda: self._client.download_activity(activity_id))
        if not isinstance(blob, bytes) or not blob:
            raise ActivityFetchError(204)
        return blob

    def _refresh(self) -> None:
        if self._authenticator is None or self._api_key is None or self._client is None:
            raise RuntimeError("The Garmin client is not open")
        self._token = self._authenticator.obtain_token(self._api_key, force_refresh=True)
        self._client.update_bearer_token(self._token.access_token)

    def _call(self, request, *, bisect_on_500: bool = False):
        from garmin_personal_api import HttpError

        refreshed = False
        attempt = 0
        while True:
            self._pacer.wait()
            try:
                return request()
            except HttpError as exc:
                if exc.status_code == 401 and not refreshed:
                    self._refresh()
                    refreshed = True
                    continue
                if bisect_on_500 and exc.status_code == 500:
                    raise SearchFailure(500) from None
                if exc.status_code in {429, 502, 503, 504} and attempt < 3:
                    time.sleep(self._settings.request_interval_seconds * (2**attempt))
                    attempt += 1
                    continue
                if exc.status_code >= 500:
                    raise SearchFailure(exc.status_code) from None
                raise ActivityFetchError(exc.status_code) from None


class _Pacer:
    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._next = 0.0

    def wait(self) -> None:
        if self.interval <= 0:
            return
        now = time.monotonic()
        if now < self._next:
            time.sleep(self._next - now)
        self._next = time.monotonic() + self.interval


def _activity_list(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("activities", "activityList", "summarizedActivities"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    raise SearchFailure(0, "unexpected search payload")
