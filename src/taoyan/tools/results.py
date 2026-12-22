"""Typed, length-limited results. Text that came from outside is marked untrusted."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from taoyan.scope.models import Reason

MAX_TEXT = 256
_INPUT_BOUND = 4096
_STRIPPED = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})

Status = Literal["ok", "unavailable", "refused", "failed"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class UntrustedText(_Strict):
    value: str = Field(max_length=MAX_TEXT)
    untrusted: Literal[True] = True


def plain(raw: str, limit: int = MAX_TEXT) -> str:
    """`raw` without control, invisible or direction-changing characters, cut to `limit`."""
    return "".join(c for c in raw[:_INPUT_BOUND] if unicodedata.category(c) not in _STRIPPED)[:limit]


def clean(raw: str) -> UntrustedText:
    return UntrustedText(value=plain(raw))


class DnsData(_Strict):
    kind: Literal["dns"] = "dns"
    host: dict[str, list[UntrustedText]]
    zone_name: str | None               # None for a name on a shared platform
    zone: dict[str, list[UntrustedText]]


Data = DnsData


class CheckResult(_Strict):
    number: int
    check: str
    status: Status
    detail: str
    data: Data | None = None
    reason: Reason | None = None        # why it was refused


@dataclass(frozen=True)
class ToolOutcome:
    """What a tool gives back. `candidates` are (source, hostname) and are never contacted."""
    status: Status
    detail: str
    data: Data | None = None
    known_paths: frozenset[str] = frozenset()
    candidates: tuple[tuple[str, str], ...] = ()


class SummaryPoint(_Strict):
    text: str = Field(description="One observation, in one or two plain sentences.")
    results: list[int] = Field(description="Numbers of the results that support it.")


class Summary(_Strict):
    points: list[SummaryPoint] = Field(description="At most 10 observations, most important first.")
