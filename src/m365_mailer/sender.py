"""Run a mail-out: render each recipient's email, pace the sends, log every result."""

from __future__ import annotations

import csv
import html
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from .graph import Attachment, GraphError, build_message
from .recipients import Recipient
from .template import EmailTemplate, TemplateError

LOG_FIELDS = ["timestamp", "row", "email", "status", "retries", "detail"]
# Errors that will fail for every remaining recipient, so stop the run instead of retrying each.
FATAL_CODES = {
    "ErrorAccessDenied",
    "Authorization_RequestDenied",
    "InvalidAuthenticationToken",
    "MailboxNotEnabledForRESTAPI",
    "ErrorInvalidUser",
}


class Mailer(Protocol):
    def send(self, message: dict) -> int: ...


class RateLimiter:
    """Allow at most ``per_minute`` events per minute by spacing them evenly."""

    def __init__(
        self,
        per_minute: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.interval = 60.0 / per_minute if per_minute > 0 else 0.0
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0

    def wait(self) -> None:
        if not self.interval:
            return
        now = self._clock()
        if now < self._next:
            self._sleep(self._next - now)
            now = self._next
        self._next = now + self.interval


@dataclass
class RunSummary:
    sent: int = 0
    failed: int = 0
    skipped: int = 0
    previewed: int = 0
    aborted: str | None = None
    failures: list[tuple[str, str]] = field(default_factory=list)


def already_sent(log_path: Path) -> set[str]:
    """Emails recorded as sent in a previous run's log, for --resume."""
    if not log_path.is_file():
        return set()
    with log_path.open(newline="", encoding="utf-8") as fh:
        return {r["email"].lower() for r in csv.DictReader(fh) if r.get("status") == "sent"}


class SendLog:
    def __init__(self, path: Path | None):
        self.path = path
        self._fh = None
        self._writer = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            new = not path.exists() or path.stat().st_size == 0
            self._fh = path.open("a", newline="", encoding="utf-8")
            self._writer = csv.DictWriter(self._fh, fieldnames=LOG_FIELDS)
            if new:
                self._writer.writeheader()

    def write(self, r: Recipient, status: str, retries: int = 0, detail: str = "") -> None:
        if not self._writer:
            return
        self._writer.writerow(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "row": r.row,
                "email": r.email,
                "status": status,
                "retries": retries,
                "detail": detail,
            }
        )
        self._fh.flush()  # so a crash or Ctrl+C still leaves an accurate log for --resume

    def close(self) -> None:
        if self._fh:
            self._fh.close()


PREVIEW_HEADER_STYLE = (
    "font:14px sans-serif;color:#1f2328;background:#f3f3f3;"
    "padding:12px;border-bottom:1px solid #ccc"
)


def _slug(email: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", email)


def write_preview(
    out_dir: Path, r: Recipient, subject: str, body: str, content_type: str, sender: str
) -> Path:
    """Write a browser-viewable preview of one rendered email."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{r.row:05d}_{_slug(r.email)}.html"
    shown_body = body if content_type == "HTML" else f"<pre>{html.escape(body)}</pre>"
    path.write_text(
        "<!doctype html><meta charset='utf-8'>"
        f"<title>{html.escape(subject)}</title>"
        f"<div style='{PREVIEW_HEADER_STYLE}'>"
        f"<b>From:</b> {html.escape(sender)}<br>"
        f"<b>To:</b> {html.escape(r.full_name)} &lt;{html.escape(r.email)}&gt;<br>"
        f"<b>Subject:</b> {html.escape(subject)}</div>\n{shown_body}",
        encoding="utf-8",
    )
    return path


def run(
    recipients: Iterable[Recipient],
    template: EmailTemplate,
    *,
    sender: str,
    mailer: Mailer | None,
    dry_run: bool = False,
    preview_dir: Path | None = None,
    log_path: Path | None = None,
    resume: bool = False,
    rate_per_minute: float = 30.0,
    reply_to: str | None = None,
    attachments: list[Attachment] | None = None,
    redirect_to: str | None = None,
    max_failures: int = 10,
    limiter: RateLimiter | None = None,
    echo: Callable[[str], None] = print,
) -> RunSummary:
    """Send (or preview) one email per recipient.

    ``redirect_to`` renders each email for its real recipient but delivers it to a
    test inbox, which is the safest way to proof a template end to end.
    """
    summary = RunSummary()
    skip = already_sent(log_path) if (resume and log_path) else set()
    log = SendLog(None if dry_run else log_path)
    limiter = limiter or RateLimiter(rate_per_minute)

    try:
        for r in recipients:
            if r.email.lower() in skip:
                summary.skipped += 1
                continue
            try:
                email = template.render(r.context())
            except TemplateError as exc:
                summary.failed += 1
                summary.failures.append((r.email, str(exc)))
                log.write(r, "failed", detail=str(exc))
                echo(f"  x row {r.row} {r.email}: {exc}")
                continue

            if dry_run:
                summary.previewed += 1
                where = ""
                if preview_dir:
                    path = write_preview(
                        preview_dir, r, email.subject, email.body, email.content_type, sender
                    )
                    where = f" -> {path}"
                echo(f"  [dry run] {r.email}: {email.subject}{where}")
                continue

            to_email, to_name = (
                (redirect_to, f"{r.full_name} (test)") if redirect_to else (r.email, r.full_name)
            )
            message = build_message(
                to_email,
                to_name,
                email.subject,
                email.body,
                email.content_type,
                reply_to,
                attachments,
            )
            limiter.wait()
            try:
                retries = mailer.send(message)  # type: ignore[union-attr]
            except GraphError as exc:
                summary.failed += 1
                summary.failures.append((r.email, str(exc)))
                log.write(r, "failed", detail=str(exc))
                echo(f"  x {r.email}: {exc}")
                if exc.code in FATAL_CODES or exc.status in (401, 403):
                    summary.aborted = (
                        f"stopped: {exc.code} means no other email will succeed either"
                    )
                    break
                if max_failures and summary.failed >= max_failures:
                    summary.aborted = f"stopped after {summary.failed} failures"
                    break
                continue
            summary.sent += 1
            log.write(
                r,
                "sent",
                retries=retries,
                detail=f"redirected to {redirect_to}" if redirect_to else "",
            )
            echo(f"  ok {r.email}" + (f" (after {retries} retries)" if retries else ""))
    finally:
        log.close()
    return summary
