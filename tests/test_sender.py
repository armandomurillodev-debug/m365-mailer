import csv

from m365_mailer.graph import GraphError
from m365_mailer.recipients import Recipient
from m365_mailer.sender import RateLimiter, run
from m365_mailer.template import EmailTemplate

TEMPLATE = EmailTemplate("Hi {{ first_name }}", "<p>Hello {{ full_name }}</p>", is_html=True)


class FakeMailer:
    def __init__(self, fail=None):
        self.sent = []
        self.fail = fail or {}

    def send(self, message):
        to = message["toRecipients"][0]["emailAddress"]["address"]
        if to in self.fail:
            raise self.fail[to]
        self.sent.append(message)
        return 0


def people(n=3):
    return [Recipient(f"p{i}@example.com", f"P{i}", "Test", i + 2) for i in range(n)]


def no_wait():
    return RateLimiter(0)


def read_log(path):
    with path.open() as fh:
        return list(csv.DictReader(fh))


def test_sends_everyone_and_logs(tmp_path):
    mailer, log = FakeMailer(), tmp_path / "log.csv"
    s = run(
        people(),
        TEMPLATE,
        sender="s@x.com",
        mailer=mailer,
        log_path=log,
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert s.sent == 3 and s.failed == 0
    assert mailer.sent[0]["subject"] == "Hi P0"
    assert [r["status"] for r in read_log(log)] == ["sent"] * 3


def test_dry_run_sends_nothing_and_writes_previews(tmp_path):
    mailer = FakeMailer()
    s = run(
        people(2),
        TEMPLATE,
        sender="s@x.com",
        mailer=mailer,
        dry_run=True,
        preview_dir=tmp_path / "prev",
        log_path=tmp_path / "log.csv",
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert s.previewed == 2 and mailer.sent == []
    files = sorted((tmp_path / "prev").glob("*.html"))
    assert len(files) == 2 and "Hello P0 Test" in files[0].read_text()
    assert not (tmp_path / "log.csv").exists()


def test_resume_skips_already_sent(tmp_path):
    log = tmp_path / "log.csv"
    run(
        people(2),
        TEMPLATE,
        sender="s",
        mailer=FakeMailer(),
        log_path=log,
        limiter=no_wait(),
        echo=lambda _: None,
    )
    mailer = FakeMailer()
    s = run(
        people(3),
        TEMPLATE,
        sender="s",
        mailer=mailer,
        log_path=log,
        resume=True,
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert s.skipped == 2 and s.sent == 1
    assert mailer.sent[0]["toRecipients"][0]["emailAddress"]["address"] == "p2@example.com"


def test_failure_is_logged_and_run_continues(tmp_path):
    log = tmp_path / "log.csv"
    mailer = FakeMailer(fail={"p1@example.com": GraphError(400, "ErrorInvalidRecipients", "bad")})
    s = run(
        people(),
        TEMPLATE,
        sender="s",
        mailer=mailer,
        log_path=log,
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert (s.sent, s.failed, s.aborted) == (2, 1, None)
    assert [r["status"] for r in read_log(log)] == ["sent", "failed", "sent"]


def test_access_denied_stops_the_run(tmp_path):
    mailer = FakeMailer(
        fail={"p0@example.com": GraphError(403, "ErrorAccessDenied", "Access is denied.")}
    )
    s = run(
        people(),
        TEMPLATE,
        sender="s",
        mailer=mailer,
        log_path=tmp_path / "l.csv",
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert s.sent == 0 and s.aborted and "ErrorAccessDenied" in s.aborted


def test_max_failures(tmp_path):
    err = GraphError(400, "ErrorInvalidRecipients", "bad")
    mailer = FakeMailer(fail={f"p{i}@example.com": err for i in range(5)})
    s = run(
        people(5),
        TEMPLATE,
        sender="s",
        mailer=mailer,
        log_path=tmp_path / "l.csv",
        max_failures=2,
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert s.failed == 2 and s.aborted


def test_redirect_to_test_inbox(tmp_path):
    mailer = FakeMailer()
    run(
        people(2),
        TEMPLATE,
        sender="s",
        mailer=mailer,
        redirect_to="me@test.com",
        log_path=tmp_path / "l.csv",
        limiter=no_wait(),
        echo=lambda _: None,
    )
    assert {m["toRecipients"][0]["emailAddress"]["address"] for m in mailer.sent} == {"me@test.com"}
    assert mailer.sent[0]["subject"] == "Hi P0"  # still personalized for the real recipient


def test_rate_limiter_spaces_sends():
    now = [100.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    rl = RateLimiter(30, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        rl.wait()
    assert slept == [2.0, 2.0]
