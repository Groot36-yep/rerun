"""Passwords, login sessions, and the home-network-only rule."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
import time
from collections import defaultdict, deque

from .store import DATA_DIR, atomic_write_json, read_json

SESSION_DAYS = 30

# Loopback, home networks, link-local, and Tailscale's 100.64.0.0/10.
HOME_NETWORKS = [
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
        "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10",
    )
]


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(dk)
        test = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
        return hmac.compare_digest(test, expected)
    except (ValueError, TypeError):
        return False


def parse_networks(values) -> list:
    nets = []
    for v in values or []:
        try:
            nets.append(ipaddress.ip_network(str(v).strip(), strict=False))
        except ValueError:
            continue
    return nets


def ip_allowed(host: str, extra=()) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == n.version and ip in n for n in [*HOME_NETWORKS, *extra])


# Names that only mean something at home. Anything else with a dot in it could be a public website's.
_HOME_NAMES = (".local", ".localhost", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".intranet",
               ".private", ".corp", ".ts.net", ".fritz.box")
_NAME = re.compile(r"(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*")


def host_name(header: str) -> str:
    """The name or address in a Host header, without its port."""
    h = (header or "").strip().lower()
    if h.startswith("["):
        return h[1:].partition("]")[0]
    return h.rpartition(":")[0] if h.count(":") == 1 else h


def is_name(text: str) -> bool:
    return bool(_NAME.fullmatch(text))


def host_ok(header: str, names=()) -> bool:
    """Whether a request was sent to an address that's really this computer's.

    A website can point its own name at a computer in your house ("DNS rebinding") and have your browser send
    it requests as if it were that website's own server: they come from your network, so the home-network
    rule lets them through. But they say the website's name. Addresses, names without a dot, home-style names
    (tv.local), this computer's own name and ones you've added in Settings are yours; nothing else is."""
    h = host_name(header).rstrip(".")
    if not h:
        return True  # no name at all (old players): a browser always sends one
    try:
        ipaddress.ip_address(h.partition("%")[0])
        return True
    except ValueError:
        pass
    if not is_name(h):
        return False
    if re.fullmatch(r"[0-9x.]+", h):
        return False  # an address written oddly (0x7f.1): never from anything honest
    return "." not in h or h.endswith(_HOME_NAMES) or h in names or h in own_names()


_OWN: set[str] | None = None


def own_names() -> set[str]:
    global _OWN
    if _OWN is None:
        try:
            _OWN = {socket.gethostname().lower()}
        except OSError:
            _OWN = set()
    return _OWN


class Sessions:
    """Login tokens. Only a hash of each token is written to disk."""

    def __init__(self):
        self.path = DATA_DIR / "sessions.json"
        self.items: dict[str, float] = read_json(self.path, {})

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        self.items[self._key(token)] = time.time() + SESSION_DAYS * 86400
        self._save()
        return token

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        exp = self.items.get(self._key(token))
        return bool(exp and exp > time.time())

    def revoke(self, token: str | None) -> None:
        if token and self.items.pop(self._key(token), None):
            self._save()

    def revoke_all(self) -> None:
        self.items = {}
        self._save()

    def _save(self) -> None:
        now = time.time()
        self.items = {k: v for k, v in self.items.items() if v > now}
        atomic_write_json(self.path, self.items, private=True)


class LoginLimiter:
    """At most 5 wrong passwords per address every 5 minutes."""

    def __init__(self, attempts: int = 5, window: int = 300):
        self.attempts, self.window = attempts, window
        self.failures: dict[str, deque] = defaultdict(deque)

    def wait_seconds(self, ip: str) -> int:
        q = self.failures[ip]
        now = time.time()
        while q and q[0] < now - self.window:
            q.popleft()
        return int(q[0] + self.window - now) + 1 if len(q) >= self.attempts else 0

    def fail(self, ip: str) -> None:
        self.failures[ip].append(time.time())

    def clear(self, ip: str) -> None:
        self.failures.pop(ip, None)
