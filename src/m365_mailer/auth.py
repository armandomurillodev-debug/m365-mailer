"""Acquire app-only Microsoft Graph tokens with MSAL (OAuth 2.0 client credentials)."""

from __future__ import annotations

from collections.abc import Callable

import msal

from .config import Settings

GRAPH_SCOPE = ["https://graph.microsoft.com/.default"]


class AuthError(Exception):
    """Raised when Entra ID refuses to issue a token."""


def build_app(settings: Settings) -> msal.ConfidentialClientApplication:
    if settings.uses_certificate:
        credential: object = {
            "private_key": settings.cert_path.read_text(),  # type: ignore[union-attr]
            "thumbprint": settings.cert_thumbprint,
        }
    else:
        credential = settings.client_secret
    return msal.ConfidentialClientApplication(
        client_id=settings.client_id,
        authority=settings.authority,
        client_credential=credential,
    )


def token_provider(
    settings: Settings, app: msal.ConfidentialClientApplication | None = None
) -> Callable[[], str]:
    """Return a function that yields a valid access token.

    MSAL caches the token in memory and only goes back to Entra ID when it is close
    to expiry, so it is cheap to call this before every request.
    """
    app = app or build_app(settings)

    def get_token() -> str:
        result = app.acquire_token_for_client(scopes=GRAPH_SCOPE)
        if "access_token" not in result:
            code = result.get("error", "unknown_error")
            desc = (result.get("error_description") or "").splitlines()[0:1]
            raise AuthError(f"{code}: {desc[0] if desc else 'no description'}")
        return result["access_token"]

    return get_token
