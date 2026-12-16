import pytest

from m365_mailer.auth import AuthError, token_provider
from m365_mailer.config import ConfigError, load_settings


def set_env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, v)


def test_loads_secret_settings(monkeypatch):
    set_env(
        monkeypatch,
        M365_TENANT_ID="t",
        M365_CLIENT_ID="c",
        M365_CLIENT_SECRET="s",
        M365_SENDER="me@x.com",
    )
    s = load_settings()
    assert s.authority == "https://login.microsoftonline.com/t"
    assert not s.uses_certificate


def test_sender_flag_overrides_env(monkeypatch):
    set_env(
        monkeypatch,
        M365_TENANT_ID="t",
        M365_CLIENT_ID="c",
        M365_CLIENT_SECRET="s",
        M365_SENDER="me@x.com",
    )
    assert load_settings(sender="other@x.com").sender == "other@x.com"


def test_reads_dotenv_file(tmp_path):
    env = tmp_path / "custom.env"
    env.write_text(
        "M365_TENANT_ID=t\nM365_CLIENT_ID=c\nM365_CLIENT_SECRET=s\nM365_SENDER=me@x.com\n"
    )
    assert load_settings(env).client_id == "c"


def test_missing_settings_listed(monkeypatch):
    set_env(monkeypatch, M365_TENANT_ID="t")
    with pytest.raises(ConfigError) as exc:
        load_settings()
    msg = str(exc.value)
    assert "M365_CLIENT_ID" in msg and "M365_SENDER" in msg and "M365_CLIENT_SECRET" in msg


def test_cert_needs_thumbprint(monkeypatch, tmp_path):
    pem = tmp_path / "c.pem"
    pem.write_text("x")
    set_env(
        monkeypatch,
        M365_TENANT_ID="t",
        M365_CLIENT_ID="c",
        M365_CERT_PATH=str(pem),
        M365_SENDER="me@x.com",
    )
    with pytest.raises(ConfigError, match="THUMBPRINT"):
        load_settings()


def test_secret_and_cert_conflict(monkeypatch, tmp_path):
    set_env(
        monkeypatch,
        M365_TENANT_ID="t",
        M365_CLIENT_ID="c",
        M365_CLIENT_SECRET="s",
        M365_CERT_PATH="x.pem",
        M365_SENDER="me@x.com",
    )
    with pytest.raises(ConfigError, match="not both"):
        load_settings()


class FakeApp:
    def __init__(self, result):
        self.result = result
        self.scopes = None

    def acquire_token_for_client(self, scopes):
        self.scopes = scopes
        return self.result


def test_token_provider_success_and_failure(monkeypatch):
    set_env(
        monkeypatch,
        M365_TENANT_ID="t",
        M365_CLIENT_ID="c",
        M365_CLIENT_SECRET="s",
        M365_SENDER="me@x.com",
    )
    settings = load_settings()
    app = FakeApp({"access_token": "abc"})
    assert token_provider(settings, app)() == "abc"
    assert app.scopes == ["https://graph.microsoft.com/.default"]

    bad = FakeApp(
        {
            "error": "invalid_client",
            "error_description": "AADSTS7000215: Invalid client secret provided.\nTrace ID: x",
        }
    )
    with pytest.raises(AuthError, match="invalid_client: AADSTS7000215"):
        token_provider(settings, bad)()
