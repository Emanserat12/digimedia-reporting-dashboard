"""Sign-in for hosts that put no identity-aware proxy in front of the dashboard (MANIFESTO S15).

* Passwords are stored only as salted scrypt hashes (standard library, no dependency).
* A session is a signed cookie: HMAC-SHA256 over the account, the sign-in time and the last-use
  time. It is HttpOnly, SameSite=Strict, and ``Secure`` (with the ``__Host-`` prefix) in production.
  It ends after an idle period and after an absolute lifetime. Removing an account, changing its
  password or changing ``DASH_AUTH_SECRET`` ends the sessions it covered, because each request
  re-checks them.
* Failed sign-ins are throttled per account and per address.

Make a hash for a new account with ``python -m app.core.auth`` (run from ``backend/``).
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import logging
import re
import secrets
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from app.core.config import Settings

logger = logging.getLogger("app.auth")

# OWASP's scrypt guidance: N=2^15, r=8, p=3 (32 MiB). Verification refuses anything weaker.
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 3
_MIN_N = 2**14
_MAX_N = 2**18
_MIN_R = 8
_MAX_P = 16
_SALT_BYTES = 16
_KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._@-]{0,63}$")
_HASH_PREFIX = "scrypt"

REFRESH_AFTER_SECONDS = 300  # re-issue the cookie when the last use is older than this
_CONCURRENT_HASHES = 2  # each hash needs 32 MiB; a free 512 MB instance must not run many at once


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=_KEY_BYTES)


def hash_password(password: str) -> str:
    """``scrypt$N$r$p$salt$hash`` with a fresh random salt."""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"{_HASH_PREFIX}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


@dataclass(frozen=True)
class _ParsedHash:
    n: int
    r: int
    p: int
    salt: bytes
    digest: bytes


def _parse_hash(stored: str) -> _ParsedHash:
    """Raises ``ValueError`` for anything that is not a hash this module made at full strength."""
    try:
        prefix, n, r, p, salt, digest = stored.split("$")
        parsed = _ParsedHash(int(n), int(r), int(p), _unb64(salt), _unb64(digest))
    except (ValueError, TypeError) as exc:
        raise ValueError("not a scrypt hash made by app.core.auth") from exc
    if prefix != _HASH_PREFIX or len(parsed.digest) != _KEY_BYTES or len(parsed.salt) < 8:
        raise ValueError("not a scrypt hash made by app.core.auth")
    if not (_MIN_N <= parsed.n <= _MAX_N) or parsed.n & (parsed.n - 1):
        raise ValueError("the scrypt cost is outside the accepted range")
    if parsed.r < _MIN_R or not (1 <= parsed.p <= _MAX_P):
        raise ValueError("the scrypt cost is outside the accepted range")
    return parsed


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check. Any malformed stored value simply fails."""
    try:
        parsed = _parse_hash(stored)
        candidate = _scrypt(password, parsed.salt, parsed.n, parsed.r, parsed.p)
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(candidate, parsed.digest)


def normalise_users(raw: dict[str, str]) -> dict[str, str]:
    """Lower-case the account names and refuse anything that would not be safe or checkable."""
    users: dict[str, str] = {}
    for name, stored in raw.items():
        key = name.strip().lower()
        if not USERNAME_PATTERN.match(key):
            raise ValueError("DASH_AUTH_USERS: account names use letters, digits and . _ @ - (up to 64 characters).")
        if key in users:
            raise ValueError("DASH_AUTH_USERS lists the same account name twice (names are not case-sensitive).")
        try:
            _parse_hash(stored)
        except ValueError as exc:
            raise ValueError(
                "DASH_AUTH_USERS: every value must be a password hash made with 'python -m app.core.auth', "
                f"never a plain password ({exc})."
            ) from exc
        users[key] = stored
    return users


# --------------------------------------------------------------------------- sessions

@dataclass(frozen=True)
class Session:
    username: str
    signed_in_at: float
    last_seen: float


class AuthService:
    """Checks passwords and issues and reads session cookies for one deployment."""

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time) -> None:
        self._users = settings.auth_users
        self._secret = settings.auth_secret.get_secret_value().encode()
        self._max_age = settings.auth_session_max_hours * 3600
        self._idle = settings.auth_idle_minutes * 60
        self.secure = settings.secure_cookies
        self._clock = clock
        # An unknown account still pays for a hash, so timing does not reveal which accounts exist.
        self._decoy = hash_password(secrets.token_urlsafe(16))
        self._hashing = threading.BoundedSemaphore(_CONCURRENT_HASHES)

    @property
    def cookie_name(self) -> str:
        return "__Host-dash_session" if self.secure else "dash_session"

    @property
    def idle_seconds(self) -> int:
        return self._idle

    # -- passwords

    def check_credentials(self, username: str, password: str) -> str | None:
        """The canonical account name when the pair is right, else ``None``. Blocking: run in a thread."""
        key = username.strip().lower()
        stored = self._users.get(key)
        with self._hashing:
            ok = verify_password(password, stored if stored is not None else self._decoy)
        return key if ok and stored is not None else None

    def knows(self, username: str) -> bool:
        return username.strip().lower() in self._users

    # -- cookie tokens

    def _fingerprint(self, username: str) -> str:
        """Changes when the account's password hash does, so a new password ends old sessions."""
        return _b64(hmac.new(self._secret, b"pw:" + self._users[username].encode(), hashlib.sha256).digest()[:9])

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest())

    def issue(self, username: str, signed_in_at: float | None = None) -> str:
        now = self._clock()
        payload = {"u": username, "p": self._fingerprint(username), "i": signed_in_at or now, "s": now}
        body = _b64(json.dumps(payload, separators=(",", ":")).encode())
        return f"{body}.{self._sign(body)}"

    def read(self, token: str) -> Session | None:
        """The live session behind a cookie value, or ``None`` for anything forged, stale or revoked."""
        try:
            body, signature = token.split(".")
            if not hmac.compare_digest(self._sign(body), signature):
                return None
            payload = json.loads(_unb64(body))
            username, fingerprint = payload["u"], payload["p"]
            signed_in_at, last_seen = float(payload["i"]), float(payload["s"])
        except (ValueError, TypeError, KeyError, AttributeError):
            return None
        if username not in self._users or not hmac.compare_digest(self._fingerprint(username), str(fingerprint)):
            return None
        now = self._clock()
        if now - last_seen > self._idle or now - signed_in_at > self._max_age or last_seen > now + 60:
            return None
        return Session(username, signed_in_at, last_seen)

    def needs_refresh(self, session: Session) -> bool:
        return self._clock() - session.last_seen >= REFRESH_AFTER_SECONDS

    def set_cookie(self, token: str) -> str:
        return self._cookie(token, self._idle)

    def clear_cookie(self) -> str:
        return self._cookie("", 0)

    def _cookie(self, value: str, max_age: int) -> str:
        parts = [f"{self.cookie_name}={value}", "Path=/", f"Max-Age={max_age}", "HttpOnly", "SameSite=Strict"]
        if self.secure:
            parts.append("Secure")
        return "; ".join(parts)


# --------------------------------------------------------------------------- throttling

class SignInThrottle:
    """Caps wrong guesses. Every attempt is counted before the password is checked, so a burst of
    parallel guesses cannot slip past the limit; a correct sign-in gives its attempt back.

    One limit per account (stops guessing from many addresses) and a looser one per address
    (stops one source trying many accounts).
    """

    _PRUNE_THRESHOLD = 10_000

    def __init__(
        self,
        account_limit: int = 8,
        address_limit: int = 30,
        window_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limits = {"account": account_limit, "address": address_limit}
        self._window = window_seconds
        self._clock = clock
        self._attempts: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def attempt(self, username: str, address: str) -> float | None:
        """Record an attempt. ``None`` when allowed, else the seconds until a new one is accepted."""
        now = self._clock()
        keys = self._keys(username, address)
        with self._lock:
            if len(self._attempts) > self._PRUNE_THRESHOLD:
                self._prune(now)
            wait = 0.0
            for key in keys:
                hits = self._recent(key, now)
                if len(hits) >= self._limits[key[0]]:
                    wait = max(wait, self._window - (now - hits[0]))
            if wait > 0:
                return wait
            for key in keys:
                self._attempts[key].append(now)
            return None

    def forgive(self, username: str, address: str) -> None:
        """A correct sign-in does not count against the account or the address."""
        with self._lock:
            for key in self._keys(username, address):
                hits = self._attempts.get(key)
                if hits:
                    hits.pop()

    def _keys(self, username: str, address: str) -> list[tuple[str, str]]:
        # Bounded key sizes: a very long typed name cannot bloat memory.
        return [("account", username.strip().lower()[:128]), ("address", address[:64])]

    def _recent(self, key: tuple[str, str], now: float) -> deque[float]:
        hits = self._attempts.setdefault(key, deque())
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        return hits

    def _prune(self, now: float) -> None:
        stale = [key for key, hits in self._attempts.items() if not hits or hits[-1] <= now - self._window]
        for key in stale:
            del self._attempts[key]


# --------------------------------------------------------------------------- command line

def main() -> None:
    """Print the line to paste into DASH_AUTH_USERS for one account. The password is never echoed."""
    name = (sys.argv[1] if len(sys.argv) > 1 else input("Account name: ")).strip().lower()
    if not USERNAME_PATTERN.match(name):
        sys.exit("Account names use letters, digits and . _ @ - (up to 64 characters).")
    password = getpass.getpass("Password (not shown): ")
    if len(password) < MIN_PASSWORD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        sys.exit(f"Use a password of {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters (a long random one from a password manager).")
    if getpass.getpass("Repeat the password: ") != password:
        sys.exit("The passwords differ.")
    print()
    print("Add this entry to DASH_AUTH_USERS (a JSON object; separate several accounts with commas):")
    print(f"  {json.dumps({name: hash_password(password)})[1:-1]}")


if __name__ == "__main__":
    main()
