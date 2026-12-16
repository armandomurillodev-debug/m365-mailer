"""Load app-registration settings from the environment (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when required settings are missing or inconsistent."""


@dataclass(frozen=True)
class Settings:
    tenant_id: str
    client_id: str
    sender: str
    client_secret: str | None = None
    cert_path: Path | None = None
    cert_thumbprint: str | None = None

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}"

    @property
    def uses_certificate(self) -> bool:
        return self.cert_path is not None


def load_settings(env_file: str | os.PathLike | None = None, sender: str | None = None) -> Settings:
    """Read settings from environment variables, after loading ``env_file`` if it exists.

    Values already in the environment win over the file, so CI secrets are never
    overwritten by a stray local .env.
    """
    if env_file is not None:
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(override=False)

    def get(name: str) -> str | None:
        value = os.environ.get(name, "").strip()
        return value or None

    missing = [n for n in ("M365_TENANT_ID", "M365_CLIENT_ID") if not get(n)]
    sender = sender or get("M365_SENDER")
    if not sender:
        missing.append("M365_SENDER (or --sender)")
    secret = get("M365_CLIENT_SECRET")
    cert_path = get("M365_CERT_PATH")
    thumbprint = get("M365_CERT_THUMBPRINT")

    if not secret and not cert_path:
        missing.append("M365_CLIENT_SECRET or M365_CERT_PATH")
    if missing:
        raise ConfigError("Missing settings: " + ", ".join(missing) + ". See .env.example.")
    if secret and cert_path:
        raise ConfigError("Set either M365_CLIENT_SECRET or M365_CERT_PATH, not both.")
    if cert_path and not thumbprint:
        raise ConfigError("M365_CERT_THUMBPRINT is required when using M365_CERT_PATH.")
    if cert_path and not Path(cert_path).is_file():
        raise ConfigError(f"Certificate file not found: {cert_path}")

    return Settings(
        tenant_id=get("M365_TENANT_ID"),  # type: ignore[arg-type]
        client_id=get("M365_CLIENT_ID"),  # type: ignore[arg-type]
        sender=sender,
        client_secret=secret,
        cert_path=Path(cert_path) if cert_path else None,
        cert_thumbprint=thumbprint,
    )
