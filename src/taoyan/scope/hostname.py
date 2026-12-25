"""Exact hostnames only: parsing, and the registered domain above one."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import idna
import tldextract

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_MAX_LENGTH = 253
# The bundled list only: no download, no cache. Private suffixes such as vercel.app count.
_SUFFIXES = tldextract.TLDExtract(suffix_list_urls=(), include_psl_private_domains=True, cache_dir=None)


class HostnameError(ValueError):
    """Not a hostname that can be registered. The text is safe to print."""


@dataclass(frozen=True)
class RegisteredDomain:
    name: str
    shared_platform: bool       # the suffix belongs to a hosting company, such as vercel.app


def _ascii(raw: str) -> str | None:
    """Lower-case ASCII form of a well-formed name with at least two labels, else None."""
    if not raw or len(raw) > _MAX_LENGTH:
        return None
    try:
        name = raw.lower() if raw.isascii() else idna.encode(raw, uts46=True).decode("ascii")
    except (idna.IDNAError, UnicodeError):
        return None
    labels = name.split(".")
    if len(name) > _MAX_LENGTH or len(labels) < 2 or not all(_LABEL.fullmatch(x) for x in labels):
        return None
    return name


def _hostname_in_url(raw: str) -> str | None:
    if "://" not in raw:
        return None
    try:
        return _ascii(urlsplit(raw).hostname or "")
    except ValueError:
        return None


def parse_hostname(raw: object) -> str:
    """One exact public hostname in lower-case ASCII."""
    if type(raw) is not str:
        raise HostnameError("the hostname must be text")
    name = _ascii(raw)
    if name is None:
        inside = _hostname_in_url(raw)
        if inside is not None:
            raise HostnameError(f"that is a URL; use {inside} instead")
        raise HostnameError("not a hostname: write it like my-site.example.com, without a scheme, port or path")
    found = _SUFFIXES(name)
    if not found.suffix:
        raise HostnameError("the name does not end in a public domain ending such as .com; "
                            "for a machine of your own, use its IP")
    if not found.domain:
        raise HostnameError("that is a shared domain ending, which no single owner controls")
    return name


def registered_domain(hostname: str) -> RegisteredDomain:
    found = _SUFFIXES(hostname)
    if not found.domain or not found.suffix:
        raise HostnameError("the name has no registered domain")
    return RegisteredDomain(f"{found.domain}.{found.suffix}", bool(found.is_private))
