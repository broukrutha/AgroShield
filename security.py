"""Shared security helpers: input validation, rate limiting, safe uploads."""
import hmac
import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque

PHONE_RE = re.compile(r"^\d{10}$")
PIN_RE = re.compile(r"^\d{4,6}$")
AADHAAR_RE = re.compile(r"^\d{12}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def constant_time_eq(a, b):
    """Compare two strings without leaking where they differ."""
    return hmac.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))


def clean_text(value, max_len=100):
    """Strip whitespace/control characters and cap the length."""
    value = re.sub(r"[\x00-\x1f\x7f]", "", str(value or "")).strip()
    return value[:max_len]


def parse_float(value, lo, hi):
    """Parse a finite float in [lo, hi]; raise ValueError otherwise."""
    number = float(str(value).strip())
    if number != number or number in (float("inf"), float("-inf")) or not lo <= number <= hi:
        raise ValueError("out of range")
    return number


def escape_like(term):
    """Escape SQL LIKE wildcards in user input (use with escape='\\')."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class RateLimiter:
    """In-process sliding-window limiter. Good enough for a single server process;
    use a shared store (Redis) if you run several workers."""

    def __init__(self):
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key, window, now):
        q = self._hits[key]
        while q and now - q[0] > window:
            q.popleft()
        return q

    def allow(self, key, limit, window):
        """Record a hit; return False if *limit* hits already happened in *window* seconds."""
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, window, now)
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def is_blocked(self, key, limit, window):
        now = time.monotonic()
        with self._lock:
            return len(self._prune(key, window, now)) >= limit

    def record(self, key, window=3600):
        now = time.monotonic()
        with self._lock:
            self._prune(key, window, now).append(now)

    def clear(self, key):
        with self._lock:
            self._hits.pop(key, None)


limiter = RateLimiter()

# --- uploads ---------------------------------------------------------------
IMAGE_SIGNATURES = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
}


class UploadError(ValueError):
    pass


def save_image_upload(file_storage, dest_dir, prefix="img"):
    """Validate (extension + magic bytes) and store an uploaded image under a random name.

    Returns the stored filename. Raises UploadError for anything that is not a real
    PNG/JPEG/WebP, so user-supplied names and extensions never reach the filesystem."""
    name = file_storage.filename or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in IMAGE_SIGNATURES:
        raise UploadError("Only PNG, JPG or WebP images are allowed.")
    head = file_storage.stream.read(12)
    file_storage.stream.seek(0)
    if not any(head.startswith(sig) for sig in IMAGE_SIGNATURES[ext]):
        raise UploadError("The file is not a valid image.")
    if ext == "webp" and head[8:12] != b"WEBP":
        raise UploadError("The file is not a valid image.")
    os.makedirs(dest_dir, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9]", "", prefix)[:20] or "img"
    filename = f"{safe_prefix}_{uuid.uuid4().hex}.{'jpg' if ext == 'jpeg' else ext}"
    file_storage.save(os.path.join(dest_dir, filename))
    return filename


def remove_private_file(directory, filename):
    """Best-effort delete of a stored upload (data minimisation on record deletion)."""
    if not filename or os.path.basename(filename) != filename:
        return
    try:
        os.unlink(os.path.join(directory, filename))
    except OSError:
        pass
