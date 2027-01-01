import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import settings

# JWT audiences scope a token to the surface it was issued for. A token minted
# for one surface fails audience validation on another, so an app session
# cannot be replayed against the internal API (or vice versa) even for an admin.
JWT_AUDIENCE_APP = "app"
JWT_AUDIENCE_INTERNAL = "internal"

# Initialize Argon2 password hasher with secure defaults
ph = PasswordHasher()

# Verified against when a login email has no usable password, so an unknown
# email costs the same Argon2 work as a wrong password and response timing
# doesn't reveal which emails have accounts.
DUMMY_PASSWORD_HASH = ph.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    """Hash a password using Argon2."""
    return ph.hash(password)


async def hash_password_async(password: str) -> str:
    """Hash a password off the asyncio event loop."""
    return await asyncio.to_thread(hash_password, password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash using Argon2."""
    try:
        ph.verify(hashed_password, plain_password)
        return True
    except VerifyMismatchError:
        return False


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """Verify a password off the asyncio event loop."""
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)


def generate_jwt_token(data: dict, audience: str) -> str:
    to_encode = data.copy()
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update(
        {
            "iat": now,
            "exp": expire,
            "aud": audience,
            "jti": str(uuid.uuid4()),
        }
    )
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
