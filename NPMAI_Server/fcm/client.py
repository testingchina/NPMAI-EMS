"""
Sends one push notification through FCM's HTTP v1 API. Auth (the OAuth2
access token) comes from fcm/auth.py; EVERYTHING ELSE about a send lives
here: building the message, deciding what each kind of failure means, and
retrying the failures worth retrying.

send() NEVER raises. Whatever happens (network error, Google outage, a bad
token) comes back as an FCMSendResult with an outcome the dispatcher can act
on - so one bad device can never abort the fan-out to the others.

---- What each outcome means for the dispatcher ----
  SENT             delivered to FCM.
  TOKEN_INVALID    this registration token is dead (app uninstalled, token
                   rotated, wrong Firebase project): deactivate it.
  RATE_LIMITED     FCM quota/429, still failing after our retries.
  TRANSIENT_ERROR  network error / 5xx / auth hiccup, still failing after retries.
  REJECTED         FCM refused the request itself (bad payload, FCM API not
                   enabled, service account lacks permission). Retrying will
                   not help; it needs a human to fix configuration.

---- Why retry here ----
The dispatcher marks a notification "dispatched" after one pass, whatever
happened, so a single network blip on an EMERGENCY alert would otherwise lose
it for good. A couple of quick retries (default 3 attempts, about 4 s in
total) cover brief blips without slowing the dispatcher noticeably.
"""
import asyncio
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Optional, Sequence

import httpx

from app.fcm.auth import FCMCredentials

logger = logging.getLogger(__name__)

_FCM_BASE_URL = "https://fcm.googleapis.com"
# Push bodies are glanced at on a lock screen, and FCM caps the whole payload
# at 4 KB. The full explanation is always available in the app's alert feed.
_MAX_BODY_CHARS = 400
_MAX_TITLE_CHARS = 100
_MAX_RETRY_AFTER_SECONDS = 10.0


class FCMSendOutcome(Enum):
    SENT = "sent"
    TOKEN_INVALID = "token_invalid"
    RATE_LIMITED = "rate_limited"
    TRANSIENT_ERROR = "transient_error"
    REJECTED = "rejected"


@dataclass(frozen=True)
class FCMSendResult:
    outcome: FCMSendOutcome
    detail: str = ""


def _truncate(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def build_message(fcm_token: str, title: str, body: str, data: Mapping[str, object],
                  high_priority: bool) -> dict:
    """The FCM v1 request body. high_priority = emergency: wake the device now."""
    message = {
        "token": fcm_token,
        "notification": {
            "title": _truncate(title, _MAX_TITLE_CHARS),
            "body": _truncate(body, _MAX_BODY_CHARS),
        },
        # FCM data values MUST be strings - an int (e.g. a database id) makes
        # the whole request fail with INVALID_ARGUMENT.
        "data": {str(k): str(v) for k, v in (data or {}).items()},
        "android": {"priority": "HIGH" if high_priority else "NORMAL"},
        "apns": {
            "headers": {
                "apns-push-type": "alert",
                "apns-priority": "10" if high_priority else "5",
            },
            "payload": {"aps": {"sound": "default"}},
        },
        "webpush": {"headers": {"Urgency": "high" if high_priority else "normal"}},
    }
    if high_priority:
        # iOS 15+: break through Focus modes without needing Apple's special
        # "critical alerts" entitlement.
        message["apns"]["payload"]["aps"]["interruption-level"] = "time-sensitive"
    return message


def _error_details(body: object) -> tuple:
    """-> (fcm_error_code, status_text, message, token_field_flagged)"""
    err = body.get("error", {}) if isinstance(body, dict) else {}
    fcm_code, token_flagged = "", False
    for d in err.get("details", []) or []:
        if not isinstance(d, dict):
            continue
        if d.get("errorCode"):
            fcm_code = d["errorCode"]
        for v in d.get("fieldViolations", []) or []:
            if "token" in str(v.get("field", "")).lower():
                token_flagged = True
    message = str(err.get("message", ""))
    if "registration token" in message.lower():
        token_flagged = True
    return fcm_code, str(err.get("status", "")), message, token_flagged


def classify_error(status_code: int, body: object) -> FCMSendResult:
    fcm_code, status_text, message, token_flagged = _error_details(body)
    detail = f"HTTP {status_code} {fcm_code or status_text}: {message}".strip()

    if fcm_code in ("UNREGISTERED", "SENDER_ID_MISMATCH") or status_code == 404:
        return FCMSendResult(FCMSendOutcome.TOKEN_INVALID, detail)
    if status_code == 429 or fcm_code == "QUOTA_EXCEEDED":
        return FCMSendResult(FCMSendOutcome.RATE_LIMITED, detail)
    if status_code >= 500 or fcm_code in ("UNAVAILABLE", "INTERNAL"):
        return FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR, detail)
    if status_code == 401:
        return FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR, "authentication failed - " + detail)
    if status_code == 400 and token_flagged:
        return FCMSendResult(FCMSendOutcome.TOKEN_INVALID, detail)
    return FCMSendResult(FCMSendOutcome.REJECTED, detail)


class FCMClient:
    def __init__(
        self,
        credentials: FCMCredentials,
        *,
        base_url: str = _FCM_BASE_URL,
        http_client: Optional[httpx.AsyncClient] = None,
        max_attempts: int = 3,
        retry_delays: Sequence[float] = (1.0, 3.0),
        timeout_seconds: float = 10.0,
    ) -> None:
        self._credentials = credentials
        self._base_url = base_url.rstrip("/")
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._max_attempts = max(1, max_attempts)
        self._retry_delays = tuple(retry_delays)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send(self, fcm_token: str, title: str, body: str,
                   data: Mapping[str, object], high_priority: bool) -> FCMSendResult:
        result = FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR, "not attempted")
        for attempt in range(1, self._max_attempts + 1):
            try:
                result, retry_after = await self._send_once(fcm_token, title, body, data, high_priority)
            except Exception as exc:  # send() must never raise
                logger.exception("Unexpected error sending FCM message")
                return FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR, f"unexpected error: {exc}")

            if result.outcome not in (FCMSendOutcome.TRANSIENT_ERROR, FCMSendOutcome.RATE_LIMITED):
                return result
            if attempt < self._max_attempts:
                delay = retry_after
                if delay is None:
                    idx = min(attempt - 1, len(self._retry_delays) - 1)
                    delay = self._retry_delays[idx] if self._retry_delays else 0.0
                await asyncio.sleep(min(delay, _MAX_RETRY_AFTER_SECONDS))
        return result

    async def _send_once(self, fcm_token, title, body, data, high_priority):
        project_id = self._credentials.project_id
        if not project_id:
            return FCMSendResult(FCMSendOutcome.REJECTED,
                                 "service account JSON has no project_id"), None
        try:
            # google-auth's token refresh is blocking network I/O: keep it
            # off the event loop.
            access_token = await asyncio.to_thread(self._credentials.get_access_token)
        except Exception as exc:
            return FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR,
                                 f"could not get FCM access token: {exc}"), None

        url = f"{self._base_url}/v1/projects/{project_id}/messages:send"
        payload = {"message": build_message(fcm_token, title, body, data, high_priority)}
        try:
            response = await self._http.post(
                url, json=payload, headers={"Authorization": f"Bearer {access_token}"}
            )
        except httpx.HTTPError as exc:
            return FCMSendResult(FCMSendOutcome.TRANSIENT_ERROR,
                                 f"network error: {type(exc).__name__}: {exc}"), None

        if response.status_code == 200:
            return FCMSendResult(FCMSendOutcome.SENT), None

        try:
            body_json = response.json()
        except ValueError:
            body_json = {}
        retry_after = None
        try:
            retry_after = float(response.headers.get("Retry-After", ""))
        except ValueError:
            pass
        return classify_error(response.status_code, body_json), retry_after
