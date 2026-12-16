"""Command-line interface: ``m365-mailer validate | send | auth-check``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_settings
from .recipients import load_recipients
from .template import EmailTemplate, TemplateError

DEFAULT_RATE = 30  # Exchange Online allows 30 messages/minute per mailbox.


def _load_inputs(args) -> tuple[EmailTemplate, list]:
    template = EmailTemplate.from_file(args.template, subject=args.subject)
    result = load_recipients(args.recipients)
    print(f"Template:   {args.template} ({'HTML' if template.is_html else 'plain text'})")
    print(f"Subject:    {template.subject}")
    print(f"Recipients: {len(result.recipients)} valid, {len(result.problems)} skipped")
    for p in result.problems:
        print(f"  - row {p.row}: {p.reason}")

    # Catch placeholders the CSV can't fill before anything is sent.
    if result.recipients:
        available = set(result.recipients[0].context())
        unknown = sorted(template.placeholders() - available)
        if unknown:
            raise TemplateError(
                "Template uses placeholder(s) with no matching CSV column: "
                + ", ".join(unknown)
                + f". Available: {', '.join(sorted(available))}"
            )
    recipients = result.recipients
    if args.limit:
        recipients = recipients[: args.limit]
    return template, recipients


def cmd_validate(args) -> int:
    template, recipients = _load_inputs(args)
    for r in recipients:
        template.render(r.context())
    print(f"OK: all {len(recipients)} emails render.")
    return 0


def cmd_auth_check(args) -> int:
    from .auth import token_provider

    settings = load_settings(args.env_file, sender=args.sender)
    token_provider(settings)()
    print(f"OK: got an app token for client {settings.client_id} in tenant {settings.tenant_id}.")
    print(f"Mail will be sent as {settings.sender}.")
    return 0


def cmd_send(args) -> int:
    from .graph import Attachment, GraphMailer
    from .sender import run

    template, recipients = _load_inputs(args)
    attachments = [Attachment.from_path(p) for p in args.attach]

    if args.dry_run:
        import os

        from dotenv import load_dotenv

        load_dotenv(args.env_file)
        sender = args.sender or os.environ.get("M365_SENDER") or "(sender not set)"
        mailer = None
        print("\nDry run: nothing will be sent.")
    else:
        from .auth import token_provider

        settings = load_settings(args.env_file, sender=args.sender)
        sender = settings.sender
        mailer = GraphMailer(
            token_provider(settings), sender, save_to_sent_items=not args.no_save_sent
        )
        target = (
            f"test inbox {args.redirect_to}"
            if args.redirect_to
            else f"{len(recipients)} recipients"
        )
        print(f"\nSending as {sender} to {target} at up to {args.rate}/min.")
        needs_confirm = not args.yes and not args.redirect_to
        if needs_confirm and input("Type 'send' to continue: ").strip().lower() != "send":
            print("Cancelled.")
            return 1

    summary = run(
        recipients,
        template,
        sender=sender,
        mailer=mailer,
        dry_run=args.dry_run,
        preview_dir=Path(args.preview_dir) if args.preview_dir else None,
        log_path=Path(args.log),
        resume=args.resume,
        rate_per_minute=args.rate,
        reply_to=args.reply_to,
        attachments=attachments,
        redirect_to=args.redirect_to,
        max_failures=args.max_failures,
    )
    print(
        f"\nDone. sent={summary.sent} failed={summary.failed} "
        f"skipped(resume)={summary.skipped} previewed={summary.previewed}"
    )
    if summary.aborted:
        print(f"Run {summary.aborted}.")
    if not args.dry_run:
        print(f"Log: {args.log}")
    return 0 if summary.failed == 0 and not summary.aborted else 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="m365-mailer",
        description="Send personalized email from a CSV through Microsoft Graph.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def inputs(sp):
        sp.add_argument(
            "-t",
            "--template",
            required=True,
            help="Template file (.html for HTML, anything else for plain text)",
        )
        sp.add_argument(
            "-r",
            "--recipients",
            required=True,
            help="CSV with email, first_name, last_name columns",
        )
        sp.add_argument(
            "-s", "--subject", help="Subject line (overrides the template's subject: header)"
        )
        sp.add_argument("--limit", type=int, help="Only process the first N recipients")

    v = sub.add_parser(
        "validate", help="Check the CSV and template and render every email, without sending"
    )
    inputs(v)
    v.set_defaults(func=cmd_validate)

    s = sub.add_parser("send", help="Send the emails (use --dry-run to preview)")
    inputs(s)
    s.add_argument("--dry-run", action="store_true", help="Render only; send nothing")
    s.add_argument(
        "--preview-dir", help="With --dry-run, write each rendered email as an .html file here"
    )
    s.add_argument(
        "--redirect-to", metavar="EMAIL", help="Deliver every email to this test inbox instead"
    )
    s.add_argument("--sender", help="Mailbox to send from (overrides M365_SENDER)")
    s.add_argument("--reply-to", help="Reply-To address")
    s.add_argument(
        "--attach",
        action="append",
        default=[],
        metavar="FILE",
        help="Attach a file (repeatable, <3 MB each)",
    )
    s.add_argument(
        "--rate",
        type=float,
        default=DEFAULT_RATE,
        help=f"Max emails per minute (default {DEFAULT_RATE})",
    )
    s.add_argument(
        "--log", default="send-log.csv", help="CSV log of results (default send-log.csv)"
    )
    s.add_argument(
        "--resume", action="store_true", help="Skip recipients the log already marks as sent"
    )
    s.add_argument(
        "--max-failures", type=int, default=10, help="Stop after this many failures (0 = never)"
    )
    s.add_argument(
        "--no-save-sent", action="store_true", help="Don't keep copies in the sender's Sent Items"
    )
    s.add_argument("--env-file", help="Path to a .env file (default: ./.env)")
    s.add_argument("-y", "--yes", action="store_true", help="Skip the confirmation prompt")
    s.set_defaults(func=cmd_send)

    a = sub.add_parser("auth-check", help="Confirm the app registration can get a Graph token")
    a.add_argument("--sender", help="Mailbox to send from (overrides M365_SENDER)")
    a.add_argument("--env-file", help="Path to a .env file (default: ./.env)")
    a.set_defaults(func=cmd_auth_check)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, TemplateError, ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "\nInterrupted. Re-run with --resume to continue where you left off.", file=sys.stderr
        )
        return 130
    except Exception as exc:  # AuthError and anything unexpected
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
