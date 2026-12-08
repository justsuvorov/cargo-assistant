from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class Change(BaseModel):
    """Change of one point of the general policy that code or the model found in an amendment.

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
    """Answer of the model about one amendment of a pack: the number of the amendment in the
    request and every point of the policy that it changes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: StrictInt
    changes: tuple[Change, ...]


class Revisions(BaseModel):
    """Answer of the model about a pack of amendments: the changes of each amendment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    amendments: tuple[Changes, ...]

    @field_validator("amendments")
    @classmethod
    def distinct(cls, value: tuple[Changes, ...]) -> tuple[Changes, ...]:
        if len({changes.id for changes in value}) < len(value):
            raise ValueError("в ответе два результата для одного ДС")
        return value
