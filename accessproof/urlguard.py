from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


def check_public_url(url: str, allowed_hosts: set[str] | None = None) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("Only http:// and https:// addresses can be tested")
    host = parts.hostname.lower()
    if allowed_hosts and host in allowed_hosts:
        return
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"Could not find the website {host}") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ValueError("This public demo can only test public websites")
