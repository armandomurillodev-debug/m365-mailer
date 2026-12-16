import pytest

from m365_mailer.recipients import Recipient


@pytest.fixture
def ada():
    return Recipient("ada@example.com", "Ada", "Lovelace", 2, {"program": "Data Foundations"})


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    # Keep a developer's real .env or shell vars out of the tests.
    for name in (
        "M365_TENANT_ID",
        "M365_CLIENT_ID",
        "M365_CLIENT_SECRET",
        "M365_CERT_PATH",
        "M365_CERT_THUMBPRINT",
        "M365_SENDER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
