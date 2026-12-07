from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Change(BaseModel):
    """Change of one point of the general policy that the model found in an amendment.

    The point is the number of the point of the policy, not of the amendment itself. A new
    wording or a new point carries its whole new text verbatim, an exclusion carries the
    sentence of the amendment that excludes the point, and a change of some words inside the
    point carries the sentence that makes it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    point: str = Field(pattern=r"^\d+(\.\d+)*\.?$")
    action: Literal["wording", "exclusion", "partial"]
    text: str

    @field_validator("point")
    @classmethod
    def bare(cls, value: str) -> str:
        return value.rstrip(".")


class Changes(BaseModel):
    """Answer of the model about one amendment: every point of the policy that it changes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    changes: tuple[Change, ...]
