"""Shared rate limiter (slowapi, in-memory storage).

Every route gets ``settings.rate_limit_default`` per client IP; login has a
stricter limit against password guessing.

Known limits:
- Storage is per process. With several workers each keeps its own counters,
  so the effective limit is multiplied; use a Redis URI for a shared store.
- The key is the client IP. Behind a reverse proxy that is the proxy's IP
  unless uvicorn is started with --proxy-headers (see render.yaml).
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.rate_limit_default],
)
