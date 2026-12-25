"""What the recon agent keeps track of during a run."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, Field

from taoyan.tools.results import Summary


class NextStep(BaseModel):
    """The next step of the recon."""
    action: Literal["page", "osint_recon", "subdomain_enum", "finish"] = Field(
        description="One action from the list of possible steps.")
    path: str | None = Field(default=None, description="Only for the action page: one path from the list.")


class ReconState(TypedDict, total=False):
    step: NextStep              # what to do next
    corrected: bool             # the model was already told once that its choice was not on the list
    fallback: str               # why the fixed order took over
    model_down: bool            # the model cannot be asked again in this run
    stopped: str                # why the run ended early
    limit: str | None           # the limit that was reached, if any
    summary: Summary | None
    summary_problem: str


@dataclass(frozen=True)
class ReconOutcome:
    summary: Summary | None
    note: str | None
    complete: bool              # False if the run was stopped before its end
