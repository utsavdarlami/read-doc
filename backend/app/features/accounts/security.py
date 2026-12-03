"""Accounts: password hashing, the secrets behind sign-in sessions and access tokens, and slowing down guessing.

Passwords are hashed with scrypt (the standard library's, so no extra dependency). Session cookies and access tokens
are random secrets; only their SHA-256 is stored, so a copy of the database can't be used to sign in.
"""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque

PASSWORD_MIN = 10  # characters
PASSWORD_MAX = 200

# scrypt with N=2**15, r=8: about 32 MB and 0.1 s per check, the usual interactive-login setting.
_N, _R, _P = 2**15, 8, 1
_MAXMEM = 64 * 1024 * 1024
_DKLEN = 32

SESSION_PREFIX = "drs_"  # a sign-in cookie's value
TOKEN_PREFIX = "drt_"  # an access token, for agents (the MCP server) and scripts


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=_MAXMEM, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    """Whether `password` matches the stored hash. With no hash (no such user) it still does the work of a check, so
    the time taken doesn't tell which names exist."""
    if stored is None:
        hash_password(password)
        return False
    _, n, r, p, salt, key = stored.split("$")
    got = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), maxmem=_MAXMEM, dklen=len(key) // 2
    )
    return hmac.compare_digest(got.hex(), key)


def new_secret(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def digest(secret: str) -> str:
    """What is stored of a session or token secret."""
    return hashlib.sha256(secret.encode()).hexdigest()


class Throttle:
    """Refuses a key (a name, an address, or both) after `limit` failures within `window` seconds, until the oldest of them ages out.
    In memory: the backend runs as one process, and a restart forgetting the count is harmless."""

    def __init__(self, limit: int = 10, window: float = 15 * 60):
        self.limit, self.window = limit, window
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        """Its failures within the window. A key without any is forgotten, so made-up names don't pile up."""
        times = self._failures.get(key) or deque()
        while times and times[0] <= now - self.window:
            times.popleft()
        if not times:
            self._failures.pop(key, None)
        return times

    def retry_after(self, key: str) -> int:
        """Seconds until `key` may try again; 0 if it may now."""
        now = time.monotonic()
        with self._lock:
            times = self._recent(key, now)
            if len(times) < self.limit:
                return 0
            return int(times[0] + self.window - now) + 1

    def failed(self, key: str) -> None:
        with self._lock:
            times = self._recent(key, time.monotonic())
            times.append(time.monotonic())
            self._failures[key] = times

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
