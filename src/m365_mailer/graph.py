"""Minimal Microsoft Graph client for sending mail, with retry on throttling."""

from __future__ import annotations

import base64
import mimetypes
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import requests

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
RETRY_STATUSES = {429, 500, 502, 503, 504}
# Graph's sendMail accepts inline attachments up to ~3 MB each; larger needs an upload session.
MAX_INLINE_ATTACHMENT = 3 * 1024 * 1024


class GraphError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"HTTP {status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Attachment:
    name: str
    content_type: str
    content_b64: str

    @classmethod
    def from_path(cls, path: str | Path) -> Attachment:
        path = Path(path)
        data = path.read_bytes()
        if len(data) > MAX_INLINE_ATTACHMENT:
            raise ValueError(
                f"{path.name} is {len(data) // 1024} KB; attachments must be under 3 MB."
            )
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return cls(path.name, ctype, base64.b64encode(data).decode("ascii"))

    def to_graph(self) -> dict:
        return {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": self.name,
            "contentType": self.content_type,
            "contentBytes": self.content_b64,
        }


def build_message(
    to_email: str,
    to_name: str,
    subject: str,
    body: str,
    content_type: str = "HTML",
    reply_to: str | None = None,
    attachments: list[Attachment] | None = None,
) -> dict:
    """Build the JSON body for ``POST /users/{id}/sendMail``."""
    message: dict = {
        "subject": subject,
        "body": {"contentType": content_type, "content": body},
        "toRecipients": [{"emailAddress": {"address": to_email, "name": to_name or to_email}}],
    }
    if reply_to:
        message["replyTo"] = [{"emailAddress": {"address": reply_to}}]
    if attachments:
        message["attachments"] = [a.to_graph() for a in attachments]
    return message


class GraphMailer:
    """Sends one message per call, retrying throttled and transient failures."""

    def __init__(
        self,
        get_token: Callable[[], str],
        sender: str,
        *,
        session: requests.Session | None = None,
        max_retries: int = 5,
        backoff_base: float = 2.0,
        backoff_cap: float = 60.0,
        timeout: float = 30.0,
        save_to_sent_items: bool = True,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.get_token = get_token
        self.sender = sender
        self.session = session or requests.Session()
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.timeout = timeout
        self.save_to_sent_items = save_to_sent_items
        self._sleep = sleep

    @property
    def url(self) -> str:
        return f"{GRAPH_BASE}/users/{quote(self.sender)}/sendMail"

    def send(self, message: dict) -> int:
        """Send ``message``. Returns the number of retries it took. Raises GraphError on failure."""
        payload = {"message": message, "saveToSentItems": self.save_to_sent_items}
        attempt = 0
        while True:
            headers = {
                "Authorization": f"Bearer {self.get_token()}",
                "Content-Type": "application/json",
            }
            try:
                resp = self.session.post(
                    self.url, json=payload, headers=headers, timeout=self.timeout
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt >= self.max_retries:
                    raise GraphError(0, "NetworkError", str(exc)) from exc
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            if resp.status_code == 202:
                return attempt
            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                self._sleep(self._retry_delay(resp, attempt))
                attempt += 1
                continue
            raise _to_error(resp)

    def _backoff(self, attempt: int) -> float:
        # Exponential backoff with full jitter.
        return random.uniform(0, min(self.backoff_cap, self.backoff_base * (2**attempt)))

    def _retry_delay(self, resp: requests.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return min(self.backoff_cap, max(0.0, float(retry_after)))
            except ValueError:
                pass
        return self._backoff(attempt)


def _to_error(resp: requests.Response) -> GraphError:
    try:
        err = resp.json().get("error", {})
        return GraphError(
            resp.status_code, err.get("code", "Unknown"), err.get("message", resp.text[:200])
        )
    except ValueError:
        return GraphError(resp.status_code, "Unknown", resp.text[:200])
