"""Validate per-session identity assertions from a trusted authentication service."""

import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

ASSERTION = "X-Canfar-Session-Assertion"
MAX_LIFETIME = 900


class Denied(Exception):
    """Safe to handle without logging the request or assertion."""


class WrongOwner(Denied):
    """Identity is valid but has no access to this session."""


def https_url(value: str, *, origin: bool = False) -> str:
    url = urlsplit(value)
    # Accessing .port also rejects malformed or out-of-range ports.
    if url.port == 0 or "?" in value or "#" in value:
        raise ValueError("Invalid URL")
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or (origin and url.path)
        or any(c.isspace() for c in value)
        or "\\" in value
    ):
        raise ValueError("Expected a trusted HTTPS URL")
    return value


@dataclass(frozen=True)
class Policy:
    owner: str
    session: str
    origin: str
    issuer: str
    key: RSAPublicKey

    @classmethod
    def from_env(cls, env):
        return cls(
            env["skaha_username"],
            env["skaha_sessionid"],
            https_url(env["GATEWAY_ORIGIN"], origin=True),
            https_url(env["GATEWAY_ISSUER"]),
            load_pem_public_key(Path(env["GATEWAY_PUBLIC_KEY"]).read_bytes()),
        )

    def __post_init__(self):
        if not self.owner.strip() or not re.fullmatch(r"[a-zA-Z0-9_-]+", self.session):
            raise ValueError("Missing owner or invalid Skaha session ID")
        if not isinstance(self.key, RSAPublicKey) or self.key.key_size < 2048:
            raise ValueError("Expected an RSA public key of 2048 bits or more")

    @property
    def audience(self):
        return f"{self.origin}/session/contrib/{self.session}/"

    def authorize(self, headers) -> int:
        """Return the expiry time. The subject must be the canonical POSIX login."""
        values = headers.getall(ASSERTION, [])
        if len(values) != 1 or len(values[0]) > 8192:
            raise Denied
        try:
            claims = jwt.decode(
                values[0],
                self.key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["sub", "iss", "aud", "iat", "exp"], "strict_aud": True},
            )
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError, RecursionError):
            raise Denied from None
        start, end = claims["iat"], claims["exp"]
        if type(start) is not int or type(end) is not int:
            raise Denied
        if not start <= time.time() < end or end - start > MAX_LIFETIME:
            raise Denied
        if claims["sub"] != self.owner:
            raise WrongOwner
        return end
