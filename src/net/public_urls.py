"""Public URL validation shared by mirrored and direct downloads."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from src.localization.messages import t


# RFC 2544 benchmark block commonly used by desktop TUN Fake-IP proxies
# (Clash / Mihomo / Sing-box / Surge). Never allowed for raw IP URLs, HTTP,
# or local hostnames — only for HTTPS public hostnames verified via TLS.
_TUN_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_LOCAL_DOMAIN_SUFFIXES = (
    ".local",
    ".localhost",
    ".localdomain",
    ".internal",
    ".lan",
    ".home.arpa",
)


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        return True
    except ValueError:
        return False


def is_non_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if *ip* or any embedded IPv4 transition address is non-global."""
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None and is_non_public_ip(ip.ipv4_mapped):
            return True
        if ip.sixtofour is not None and is_non_public_ip(ip.sixtofour):
            return True
        if ip.teredo is not None:
            server, client = ip.teredo
            if is_non_public_ip(server) or is_non_public_ip(client):
                return True
    return False


def _is_allowed_tun_fake_ip(scheme: str, hostname: str, ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if scheme.lower() != "https":
        return False
    if _is_ip_literal(hostname) or "." not in hostname:
        return False
    if any(hostname.endswith(suffix) for suffix in _LOCAL_DOMAIN_SUFFIXES):
        return False
    return isinstance(ip, ipaddress.IPv4Address) and ip in _TUN_FAKE_IP_NET


def validate_public_http_url(url: str, *, resolve: bool = True) -> str:
    normalized = str(url or "").strip()
    if not normalized:
        raise ValueError(t("net.mirrors.url_empty"))
    parsed = urlparse(normalized)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(t("net.mirrors.url_scheme"))
    if not parsed.hostname or not parsed.netloc:
        raise ValueError(t("net.mirrors.url_host_missing"))
    if parsed.username or parsed.password:
        raise ValueError(t("net.mirrors.url_credentials"))
    if parsed.fragment:
        raise ValueError(t("net.mirrors.url_fragment"))
    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"}:
        raise ValueError(t("net.mirrors.url_localhost"))
    if any(hostname.endswith(suffix) for suffix in _LOCAL_DOMAIN_SUFFIXES):
        raise ValueError(t("net.mirrors.url_localhost"))
    if _is_ip_literal(hostname):
        literal = ipaddress.ip_address(hostname.strip("[]"))
        if is_non_public_ip(literal):
            raise ValueError(t("net.mirrors.url_non_public", ip=literal))
    if resolve:
        try:
            addresses = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ValueError(t("net.mirrors.url_host_unresolved", hostname=hostname)) from exc
        for item in addresses:
            ip = ipaddress.ip_address(item[4][0])
            if is_non_public_ip(ip):
                if _is_allowed_tun_fake_ip(parsed.scheme, hostname, ip):
                    continue
                raise ValueError(t("net.mirrors.url_non_public", ip=ip))
    return normalized
