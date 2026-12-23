"""Network guard: blocks every non-local outbound connection unless the user
explicitly approved a download (see consent.py).

Implementation: monkey-patches ``socket.getaddrinfo`` and ``socket.socket.connect``.
Loopback / private-LAN addresses are always allowed (local model servers).
Remote hosts are allowed only inside ``allow(...)`` context, which is opened
exclusively by the consent/download manager after user approval.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import threading
from contextlib import contextmanager

_lock = threading.RLock()
_allowed_suffixes: dict[str, int] = {}  # suffix -> refcount
_allowed_ips: set[str] = set()
_installed = False

_orig_getaddrinfo = socket.getaddrinfo
_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex


class NetworkBlockedError(ConnectionRefusedError):
    """Raised when code tries to reach the internet without user consent."""


def _is_local_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified


def _is_local_name(host: str) -> bool:
    h = host.lower().rstrip(".")
    return h in ("localhost", "localhost.localdomain", "ip6-localhost") or h.endswith(".localhost") or h.endswith(".local")


def _host_allowed(host: str) -> bool:
    h = host.lower().rstrip(".")
    with _lock:
        return any(h == s or h.endswith("." + s) for s in _allowed_suffixes)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if host is None:
        return _orig_getaddrinfo(host, *args, **kwargs)
    h = host.decode() if isinstance(host, bytes) else str(host)
    if _is_local_ip(h) or _is_local_name(h):
        return _orig_getaddrinfo(host, *args, **kwargs)
    if not _host_allowed(h):
        raise NetworkBlockedError(f"Network access to '{h}' blocked: no user consent (SubtitleGen netguard)")
    res = _orig_getaddrinfo(host, *args, **kwargs)
    with _lock:
        for r in res:
            try:
                _allowed_ips.add(r[4][0])
            except Exception:
                pass
    return res


def _check_addr(sock: socket.socket, address) -> None:
    if sock.family not in (socket.AF_INET, socket.AF_INET6):
        return  # unix sockets etc.
    host = address[0] if isinstance(address, tuple) else str(address)
    if _is_local_ip(host) or _is_local_name(host):
        return
    with _lock:
        if host in _allowed_ips and _allowed_suffixes:
            return
    raise NetworkBlockedError(f"Connection to {host} blocked: no user consent (SubtitleGen netguard)")


def _guarded_connect(self, address):
    _check_addr(self, address)
    return _orig_connect(self, address)


def _guarded_connect_ex(self, address):
    _check_addr(self, address)
    return _orig_connect_ex(self, address)


def install() -> None:
    """Activate the guard (idempotent). Also forces HF libraries offline."""
    global _installed
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    if os.environ.get("SUBGEN_ALLOW_NETWORK") == "1" or _installed:
        return
    socket.getaddrinfo = _guarded_getaddrinfo
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    _installed = True


def is_installed() -> bool:
    return _installed


@contextmanager
def allow(host_suffixes: list[str]):
    """Temporarily allow outbound access to the given host suffixes.
    MUST only be used by the consent manager after explicit user approval."""
    with _lock:
        for s in host_suffixes:
            _allowed_suffixes[s.lower()] = _allowed_suffixes.get(s.lower(), 0) + 1
    try:
        yield
    finally:
        with _lock:
            for s in host_suffixes:
                k = s.lower()
                _allowed_suffixes[k] -= 1
                if _allowed_suffixes[k] <= 0:
                    del _allowed_suffixes[k]
            if not _allowed_suffixes:
                _allowed_ips.clear()
