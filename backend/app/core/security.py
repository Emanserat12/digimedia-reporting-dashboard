"""File verification and memory sanitization utilities (MANIFESTO §5, rules S1–S6).

Everything here operates on in-memory ``bytes``. Nothing is written to disk.
"""

from __future__ import annotations

import base64
import codecs
import hashlib
import hmac
import io
import json
import re
import threading
import time
import zipfile
from collections import deque
from collections.abc import Awaitable, Callable, MutableMapping
from enum import Enum
from pathlib import PurePosixPath
from typing import Any

from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.requests import Request

from app.core.config import Settings, get_settings

SNIFF_WINDOW = 4096
MAX_CELL_CHARS = 512
# Headroom for multipart boundaries and part headers on top of the file-size cap.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
UPLOAD_FIELD_NAME = "file"
_MAX_MULTIPART_PARTS = 4

_XLSX_SIGNATURE = b"PK\x03\x04"

# Binary formats that must never be treated as a text CSV.
_REJECTED_SIGNATURES: dict[bytes, str] = {
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": "OLE2 container (legacy .xls or encrypted workbook)",
    b"%PDF": "PDF document",
    b"MZ": "Windows executable",
    b"\x7fELF": "ELF executable",
    b"\x1f\x8b": "gzip archive",
    b"7z\xbc\xaf\x27\x1c": "7z archive",
    b"Rar!": "RAR archive",
    b"PK\x05\x06": "empty zip archive",
    b"PK\x07\x08": "spanned zip archive",
}

_REQUIRED_XLSX_PARTS = ("[Content_Types].xml", "xl/workbook.xml")
_FORBIDDEN_XLSX_PARTS = ("xl/vbaProject.bin",)

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class UploadKind(str, Enum):
    XLSX = "xlsx"
    CSV = "csv"


class UploadRejected(ValueError):
    """The payload failed a security check. The message is safe to return to the client."""


class UploadTooLarge(UploadRejected):
    """The request body or file exceeded the configured byte cap."""


def sniff_upload(payload: bytes, filename: str, settings: Settings | None = None) -> UploadKind:
    """Classify an upload from its leading bytes; the client-declared MIME type is never consulted."""
    settings = settings or get_settings()

    if not payload:
        raise UploadRejected("The uploaded file is empty.")
    if len(payload) > settings.max_upload_bytes:
        raise UploadTooLarge(f"The uploaded file exceeds the {settings.max_upload_bytes} byte limit.")

    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    head = payload[:SNIFF_WINDOW]

    if head.startswith(_XLSX_SIGNATURE):
        if extension != ".xlsx":
            raise UploadRejected("Zip-based content must use the .xlsx extension.")
        return UploadKind.XLSX

    for signature, label in _REJECTED_SIGNATURES.items():
        if head.startswith(signature):
            raise UploadRejected(f"Unsupported file type: {label}.")

    if b"\x00" in head:
        raise UploadRejected("Binary content detected; expected a UTF-8 text CSV.")
    try:
        # Incremental decode so a multi-byte character split at the window edge is not a false reject.
        codecs.getincrementaldecoder("utf-8-sig")().decode(head, final=False)
    except UnicodeDecodeError as exc:
        raise UploadRejected("CSV content is not valid UTF-8.") from exc

    if extension != ".csv":
        raise UploadRejected("Text content must use the .csv extension.")
    return UploadKind.CSV


def assert_safe_xlsx(payload: bytes, settings: Settings | None = None) -> None:
    """Zip-bomb, path-traversal and macro guard for an Office Open XML workbook."""
    settings = settings or get_settings()

    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise UploadRejected("The workbook is not a valid .xlsx archive.") from exc

    with archive:
        entries = archive.infolist()
        if len(entries) > settings.max_xlsx_entries:
            raise UploadRejected("The workbook contains too many internal parts.")

        names = {entry.filename for entry in entries}
        total_uncompressed = 0
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in entry.filename:
                raise UploadRejected("The workbook contains an unsafe internal path.")
            if entry.flag_bits & 0x1:
                raise UploadRejected("Encrypted workbook parts are not supported.")
            total_uncompressed += entry.file_size
            if entry.file_size > 0 and entry.file_size > entry.compress_size * settings.max_xlsx_compression_ratio:
                raise UploadRejected("The workbook compression ratio is unsafe.")

        if total_uncompressed > settings.max_xlsx_uncompressed_bytes:
            raise UploadRejected("The workbook expands beyond the permitted size.")
        if any(part not in names for part in _REQUIRED_XLSX_PARTS):
            raise UploadRejected("The archive is not an Excel workbook.")
        if any(part in names for part in _FORBIDDEN_XLSX_PARTS):
            raise UploadRejected("Macro-enabled workbooks are not accepted.")


def sanitize_cell_text(value: str) -> str:
    """Strip control characters and bound length so a single cell cannot bloat memory."""
    return _CONTROL_CHARS.sub("", value).strip()[:MAX_CELL_CHARS]


# --------------------------------------------------------------------------- request body guards (S1)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class _BodyTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Rejects oversized request bodies with 413.

    ``Content-Length`` gives a fast reject, but chunked requests carry no such header and
    clients can lie, so the bytes actually received are counted as well.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]], max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared == -1:
            await _send_error(send, 400, "Invalid Content-Length header.")
            return
        if declared is not None and declared > self.max_body_bytes:
            await _send_error(send, 413, f"Request body exceeds the {self.max_body_bytes} byte limit.")
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not response_started:
                await _send_error(send, 413, f"Request body exceeds the {self.max_body_bytes} byte limit.")


def _declared_length(scope: Scope) -> int | None:
    """Content-Length as an int, ``None`` when absent, ``-1`` when malformed."""
    for name, value in scope.get("headers", ()):
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else -1
    return None


async def _send_error(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})


async def read_single_file_upload(request: Request, settings: Settings | None = None) -> tuple[str, bytes]:
    """Stream a multipart body into memory and return ``(filename, bytes)`` for its one file part.

    Starlette's own form parser spools files over 1 MB to a temporary file on disk, which
    rule S4 forbids, so the multipart stream is parsed here straight into ``io.BytesIO``.
    """
    settings = settings or get_settings()
    content_type, options = parse_options_header(request.headers.get("content-type"))
    boundary = options.get(b"boundary")
    if content_type.lower() != b"multipart/form-data" or not boundary:
        raise UploadRejected("Expected a multipart/form-data request.")

    collector = _SingleFileCollector(settings.max_upload_bytes)
    parser = MultipartParser(boundary, collector.callbacks())
    body_limit = settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES
    received = 0
    try:
        async for chunk in request.stream():
            received += len(chunk)
            if received > body_limit:
                raise UploadTooLarge(f"Request body exceeds the {body_limit} byte limit.")
            parser.write(chunk)
        parser.finalize()
    except MultipartParseError as exc:
        raise UploadRejected("The multipart body is malformed.") from exc
    return collector.result()


class _SingleFileCollector:
    """python-multipart callbacks that accept exactly one file part named ``file``."""

    def __init__(self, max_file_bytes: int) -> None:
        self._max_file_bytes = max_file_bytes
        self._parts = 0
        self._field = bytearray()
        self._value = bytearray()
        self._headers: dict[bytes, bytes] = {}
        self._filename: str | None = None
        self._buffer = io.BytesIO()
        self._size = 0

    def callbacks(self) -> dict[str, Callable[..., None]]:
        return {
            "on_part_begin": self._on_part_begin,
            "on_header_field": self._on_header_field,
            "on_header_value": self._on_header_value,
            "on_header_end": self._on_header_end,
            "on_headers_finished": self._on_headers_finished,
            "on_part_data": self._on_part_data,
        }

    def result(self) -> tuple[str, bytes]:
        if self._filename is None:
            raise UploadRejected(f"No file field named '{UPLOAD_FIELD_NAME}' was sent.")
        return self._filename, self._buffer.getvalue()

    def _on_part_begin(self) -> None:
        self._parts += 1
        if self._parts > _MAX_MULTIPART_PARTS:
            raise UploadRejected("Too many multipart parts.")
        self._headers = {}

    def _on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._field += data[start:end]

    def _on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._value += data[start:end]

    def _on_header_end(self) -> None:
        self._headers[bytes(self._field).lower()] = bytes(self._value)
        self._field.clear()
        self._value.clear()

    def _on_headers_finished(self) -> None:
        disposition, options = parse_options_header(self._headers.get(b"content-disposition"))
        name = options.get(b"name", b"").decode("utf-8", "replace")
        filename = options.get(b"filename")
        if disposition != b"form-data" or name != UPLOAD_FIELD_NAME or filename is None:
            raise UploadRejected(f"Send exactly one file field named '{UPLOAD_FIELD_NAME}'.")
        if self._filename is not None:
            raise UploadRejected("Only one file may be uploaded per request.")
        basename = PurePosixPath(filename.decode("utf-8", "replace").replace("\\", "/")).name
        self._filename = sanitize_cell_text(basename)

    def _on_part_data(self, data: bytes, start: int, end: int) -> None:
        self._size += end - start
        if self._size > self._max_file_bytes:
            raise UploadTooLarge(f"The uploaded file exceeds the {self._max_file_bytes} byte limit.")
        self._buffer.write(data[start:end])


# --------------------------------------------------------------------------- Browser isolation (S13)

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_OTHER_SITE = frozenset({b"cross-site", b"same-site"})


class BrowserIsolationMiddleware:
    """Two guards for API traffic that comes from browsers.

    Browsers label every request with ``Sec-Fetch-Site``. A state-changing request that another
    site started, including a sibling subdomain such as a company website on the same domain, is
    refused unless its ``Origin`` is an allowed CORS origin. With a login in front of the
    dashboard the browser would otherwise attach the visitor's saved credentials to it
    (cross-site request forgery). Callers that send no such header (scripts, tests) are unaffected.

    Every API response also carries ``Cache-Control: no-store``, so client figures are never kept
    in a browser or proxy cache.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]], allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(origin.encode("latin-1") for origin in allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        api = scope["path"].startswith("/api/")

        async def send_no_store(message: dict) -> None:
            if api and message["type"] == "http.response.start":
                headers = [(name, value) for name, value in message.get("headers", ()) if name.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"no-store")]}
            await send(message)

        if scope["method"] not in _SAFE_METHODS:
            headers = dict(scope.get("headers", ()))
            if headers.get(b"sec-fetch-site") in _OTHER_SITE and headers.get(b"origin") not in self.allowed_origins:
                await _send_error(send_no_store, 403, "Requests started by other websites are not accepted.")
                return
        await self.app(scope, receive, send_no_store)


# --------------------------------------------------------------------------- Security headers (S14)

_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        b"font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
        b"frame-ancestors 'none'",
    ),
    (b"referrer-policy", b"no-referrer"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"x-robots-tag", b"noindex, nofollow"),
)
_SECURITY_HEADER_NAMES = frozenset(name for name, _ in _SECURITY_HEADERS)


class SecurityHeadersMiddleware:
    """The browser security headers a web server in front would otherwise add.

    On Cloud Run nothing sits between Google's front end and this app, so the app sets them on
    every response, its own error responses included. Fingerprinted dashboard assets are cached for
    good and the page is always revalidated; API responses get ``no-store`` from
    ``BrowserIsolationMiddleware``.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        cache = None if path.startswith("/api/") else b"public, max-age=31536000, immutable" if path.startswith("/assets/") else b"no-cache"

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                drop = _SECURITY_HEADER_NAMES | ({b"cache-control"} if cache else frozenset())
                headers = [(name, value) for name, value in message.get("headers", ()) if name.lower() not in drop]
                headers.extend(_SECURITY_HEADERS)
                if cache:
                    headers.append((b"cache-control", cache))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


# --------------------------------------------------------------------------- Netlify signed proxy (S8)

NETLIFY_SIGNATURE_HEADER = b"x-nf-sign"
NETLIFY_CLIENT_IP_HEADER = "x-nf-client-connection-ip"
IAP_USER_HEADER = "x-goog-authenticated-user-email"
_UNSIGNED_PATHS = frozenset({"/api/health", "/api/health/"})  # hosts differ on the trailing slash
_CLOCK_SKEW_SECONDS = 30


def _b64url(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def verify_netlify_signature(token: str, secret: str, now: float | None = None) -> bool:
    """Verify Netlify's ``x-nf-sign`` header: an HS256 JWS issued by "netlify" and not expired.

    Implemented with the standard library so the check adds no dependency. Any malformed,
    wrongly signed, wrong-algorithm or expired token is rejected.
    """
    now = time.time() if now is None else now
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
        header = json.loads(_b64url(header_b64))
        if header.get("alg") != "HS256":
            return False
        expected = hmac.new(secret.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64url(signature_b64)):
            return False
        payload = json.loads(_b64url(payload_b64))
        expires = payload.get("exp")
    except (ValueError, TypeError, AttributeError):  # AttributeError: a header or payload that is not a JSON object
        return False
    return payload.get("iss") == "netlify" and isinstance(expires, (int, float)) and expires + _CLOCK_SKEW_SECONDS >= now


class NetlifySignatureMiddleware:
    """Only requests that came through the Netlify site's signed proxy reach the API.

    The backend's own URL is public on its host; without this, anyone who learned it could use
    the API directly. Verified requests are marked in ``scope["state"]`` so the client-IP header
    Netlify adds is trusted only when Netlify demonstrably sent the request.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]], secret: str) -> None:
        self.app = app
        self.secret = secret

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.secret or scope["path"] in _UNSIGNED_PATHS:
            await self.app(scope, receive, send)
            return
        token = next((value.decode("latin-1") for name, value in scope.get("headers", ()) if name == NETLIFY_SIGNATURE_HEADER), "")
        if not verify_netlify_signature(token, self.secret):
            await _send_error(send, 401, "This API only accepts requests from the dashboard site.")
            return
        scope.setdefault("state", {})["netlify_verified"] = True
        await self.app(scope, receive, send)


# --------------------------------------------------------------------------- Sign-in gate (S15)

# Reachable without a session: the health probe, and the calls that make a session.
_OPEN_API_PATHS = frozenset(
    {"/api/health", "/api/health/", "/api/v1/auth/session", "/api/v1/auth/login", "/api/v1/auth/logout"}
)


class AuthMiddleware:
    """With sign-in on, every ``/api/`` call except the open ones needs a live session cookie.

    The dashboard's own files stay public: they are code and contain nothing about any client; the
    page asks ``/api/v1/auth/session`` and shows the sign-in screen. A session is re-issued while
    it is in use so the idle timeout slides, and the account is marked on the request so
    per-person limits and report slots follow the person, not the network address.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        auth = getattr(scope["app"].state, "auth", None) if scope["type"] == "http" else None
        path = scope.get("path", "")
        if auth is None or not path.startswith("/api/") or path in _OPEN_API_PATHS:
            await self.app(scope, receive, send)
            return

        session = auth.read(Request(scope).cookies.get(auth.cookie_name, ""))
        if session is None:
            await _send_error(send, 401, "Sign in to continue.")
            return
        scope.setdefault("state", {})["auth_user"] = session.username

        if not auth.needs_refresh(session):
            await self.app(scope, receive, send)
            return

        refreshed = auth.set_cookie(auth.issue(session.username, session.signed_in_at)).encode("latin-1")

        async def send_with_cookie(message: dict) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", ()), (b"set-cookie", refreshed)]}
            await send(message)

        await self.app(scope, receive, send_with_cookie)


def client_key(request: Request) -> str:
    """Who is calling, for rate limits and per-client storage.

    A signed-in account (sign-in on, MANIFESTO S15) always wins: limits and report slots follow the
    person. Behind Netlify the connecting address is Netlify's, shared by every visitor, so the
    visitor's own address comes from Netlify's header, trusted only on a signature-verified
    request. Behind Google's Identity-Aware Proxy (``trust_iap_headers``) it is the signed-in user
    IAP names; the key only buckets limits and storage, IAP itself decides who gets in.
    """
    account = getattr(request.state, "auth_user", None)
    if account:
        return f"user:{account}"
    settings = getattr(request.app.state, "settings", None)
    if settings is not None and settings.trust_iap_headers:
        user = request.headers.get(IAP_USER_HEADER, "").strip()
        if user:
            return f"iap:{user}"
    if getattr(request.state, "netlify_verified", False):
        forwarded = request.headers.get(NETLIFY_CLIENT_IP_HEADER, "").strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


# --------------------------------------------------------------------------- rate limiting (S7)

class SlidingWindowRateLimiter:
    """Per-key sliding-window limiter. The client-side debounce is a courtesy; this is the control."""

    _PRUNE_THRESHOLD = 10_000

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> float | None:
        """Record a request. Returns ``None`` when allowed, else the seconds until a slot frees up."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > self._PRUNE_THRESHOLD:
                self._prune(now)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return self._window - (now - hits[0])
            hits.append(now)
            return None

    def _prune(self, now: float) -> None:
        stale = [key for key, hits in self._hits.items() if not hits or hits[-1] <= now - self._window]
        for key in stale:
            del self._hits[key]
