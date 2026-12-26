import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from canfar_auth_gateway.identity import ASSERTION, Policy


@pytest.fixture(scope="session")
def signer():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def policy(signer):
    return Policy(
        "owner",
        "test-session",
        "https://app.example.org",
        "https://issuer.example.org/auth",
        signer.public_key(),
    )


@pytest.fixture
def signed(policy, signer):
    def make(*, key=signer, omit=None, **claims):
        now = int(time.time())
        payload = dict(
            iss=policy.issuer, sub=policy.owner, aud=policy.audience, iat=now, exp=now + 120
        )
        payload.update(claims)
        if omit:
            del payload[omit]
        return {ASSERTION: jwt.encode(payload, key, algorithm="RS256")}

    return make
