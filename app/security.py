"""Passwords and login limits. Passwords are stored only as salted scrypt hashes."""

import hashlib
import hmac
import os
import time

_failures: dict[str, list[float]] = {}
WINDOW = 15 * 60
MAX_FAILURES = 8


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + ":" + _scrypt(password, salt).hex()


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)


# Used when the email is unknown, so both cases take the same time.
DUMMY = hash_password("not a real password")


def too_many_tries(email: str) -> bool:
    recent = [t for t in _failures.get(email, []) if t > time.time() - WINDOW]
    if recent:
        _failures[email] = recent
    else:
        _failures.pop(email, None)
    return len(recent) >= MAX_FAILURES


def record_failure(email: str):
    _failures.setdefault(email, []).append(time.time())


def clear_failures(email: str):
    _failures.pop(email, None)
