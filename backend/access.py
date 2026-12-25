"""Who may open the site: invited visitors with the access code, and the owner."""

import hmac

import settings

COOKIE = "pass"


def pass_for(code: str) -> str | None:
    """Return the cookie value for a correct code. Changing a code cancels its cookies."""
    for secret in (settings.admin_password(), settings.access_code()):
        if secret and hmac.compare_digest(code.encode(), secret.encode()):
            return _sign(secret)
    return None


def is_owner(cookie: str) -> bool:
    return _matches(cookie, settings.admin_password())


def may_visit(cookie: str) -> bool:
    """Without an access code, as on a laptop, the chat is open."""
    code = settings.access_code()
    return not code or _matches(cookie, code) or is_owner(cookie)


def _matches(cookie: str, secret: str) -> bool:
    return bool(secret) and hmac.compare_digest(cookie.encode(), _sign(secret).encode())


def _sign(secret: str) -> str:
    return hmac.new(secret.encode(), b"support-site-pass", "sha256").hexdigest()
