"""URLs as they may be shown and saved."""
from __future__ import annotations

import re

_USERINFO = re.compile(r"^((?:[a-z][a-z0-9+.-]*:)?[/\\]{2})[^/\\]*@", re.IGNORECASE)


def without_secrets(url: str) -> str:
    """`url` without a username, password, query or fragment."""
    return _USERINFO.sub(r"\1", re.split(r"[?#]", url, maxsplit=1)[0])
