import shutil
from pathlib import Path

from m365_mailer.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_validate_examples(capsys):
    assert (
        main(
            [
                "validate",
                "-t",
                str(EXAMPLES / "welcome.html"),
                "-r",
                str(EXAMPLES / "recipients.csv"),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "4 valid, 2 skipped" in out and "OK: all 4 emails render" in out


def test_dry_run_examples(tmp_path, capsys):
    code = main(
        [
            "send",
            "--dry-run",
            "-t",
            str(EXAMPLES / "reminder.txt"),
            "-r",
            str(EXAMPLES / "recipients.csv"),
            "--preview-dir",
            str(tmp_path / "prev"),
            "--limit",
            "2",
        ]
    )
    assert code == 0
    assert len(list((tmp_path / "prev").glob("*.html"))) == 2
    assert "Reminder: Data Foundations starts January 12" in capsys.readouterr().out


def test_unknown_placeholder_caught_before_sending(tmp_path, capsys):
    t = tmp_path / "t.txt"
    t.write_text("---\nsubject: Hi\n---\nHello {{ nickname }}\n")
    code = main(["send", "--dry-run", "-t", str(t), "-r", str(EXAMPLES / "recipients.csv")])
    assert code == 1
    assert "nickname" in capsys.readouterr().err


def test_send_without_settings_fails_cleanly(capsys):
    code = main(
        ["send", "-t", str(EXAMPLES / "welcome.html"), "-r", str(EXAMPLES / "recipients.csv"), "-y"]
    )
    assert code == 1
    assert "Missing settings" in capsys.readouterr().err
