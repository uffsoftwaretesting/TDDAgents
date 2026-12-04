from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable

Resolver = Callable[[str], list[tuple[str, int]]]

SSRF_ERROR_CODE = "ERR_HTTP_HOOK_BLOCKED_ADDRESS"


class SsrfBlockedError(OSError):
    def __init__(self, hostname: str, address: str) -> None:
        super().__init__(
            f"HTTP hook blocked: {hostname} resolves to {address} (private/link-local address). "
            "Loopback (127.0.0.1, ::1) is allowed for local dev."
        )
        self.code = SSRF_ERROR_CODE
        self.hostname = hostname
        self.address = address


def is_ip(address: str) -> int:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return 0
    return parsed.version


def is_blocked_address(address: str) -> bool:
    version = is_ip(address)
    if version == 4:
        return _is_blocked_v4(address)
    if version == 6:
        return _is_blocked_v6(address)
    return False


def _is_blocked_v4(address: str) -> bool:
    parts = address.split(".")
    a, b = int(parts[0]), int(parts[1])
    if a == 127:
        return False
    if a == 0 or a == 10:
        return True
    if a == 169 and b == 254:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 100 and 64 <= b <= 127:
        return True
    return a == 192 and b == 168


def _is_blocked_v6(address: str) -> bool:
    lower = address.lower()
    if lower == "::1":
        return False
    if lower == "::":
        return True
    mapped = extract_mapped_ipv4(lower)
    if mapped is not None:
        return _is_blocked_v4(mapped)
    if lower.startswith(("fc", "fd")):
        return True
    first = lower.split(":")[0]
    return len(first) == 4 and "fe80" <= first <= "febf"


def expand_ipv6_groups(addr: str) -> list[int] | None:
    tail_hextets: list[int] = []
    if "." in addr:
        last_colon = addr.rfind(":")
        v4 = addr[last_colon + 1:]
        addr = addr[:last_colon]
        try:
            octets = [int(o) for o in v4.split(".")]
        except ValueError:
            return None
        if len(octets) != 4 or any(o < 0 or o > 255 for o in octets):
            return None
        tail_hextets = [(octets[0] << 8) | octets[1], (octets[2] << 8) | octets[3]]

    dbl = addr.find("::")
    if dbl == -1:
        head = addr.split(":")
        tail: list[str] = []
    else:
        head_str, tail_str = addr[:dbl], addr[dbl + 2:]
        head = head_str.split(":") if head_str else []
        tail = tail_str.split(":") if tail_str else []

    fill = 8 - len(tail_hextets) - len(head) - len(tail)
    if fill < 0:
        return None
    try:
        nums = [int(h, 16) for h in [*head, *(["0"] * fill), *tail]]
    except ValueError:
        return None
    if any(n < 0 or n > 0xFFFF for n in nums):
        return None
    nums.extend(tail_hextets)
    return nums if len(nums) == 8 else None


def extract_mapped_ipv4(addr: str) -> str | None:
    groups = expand_ipv6_groups(addr)
    if groups is None:
        return None
    if groups[:5] == [0, 0, 0, 0, 0] and groups[5] == 0xFFFF:
        hi, lo = groups[6], groups[7]
        return f"{hi >> 8}.{hi & 0xFF}.{lo >> 8}.{lo & 0xFF}"
    return None


def default_resolver(hostname: str) -> list[tuple[str, int]]:
    seen: list[tuple[str, int]] = []
    for family, _, _, _, sockaddr in socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP):
        entry = (str(sockaddr[0]), 6 if family == socket.AF_INET6 else 4)
        if entry not in seen:
            seen.append(entry)
    return seen


def ssrf_guarded_lookup(hostname: str, resolver: Resolver | None = None) -> list[tuple[str, int]]:
    version = is_ip(hostname)
    if version != 0:
        if is_blocked_address(hostname):
            raise SsrfBlockedError(hostname, hostname)
        return [(hostname, 6 if version == 6 else 4)]
    addresses = (resolver or default_resolver)(hostname)
    for address, _family in addresses:
        if is_blocked_address(address):
            raise SsrfBlockedError(hostname, address)
    if not addresses:
        raise OSError(f"ENOTFOUND {hostname}")
    return [(address, 6 if family == 6 else 4) for address, family in addresses]


__all__ = [
    "SSRF_ERROR_CODE",
    "Resolver",
    "SsrfBlockedError",
    "default_resolver",
    "expand_ipv6_groups",
    "extract_mapped_ipv4",
    "is_blocked_address",
    "is_ip",
    "ssrf_guarded_lookup",
]
