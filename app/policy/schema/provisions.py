from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Provision(BaseModel):
    """One rule of filling a declaration that the model found in the special conditions.

    The condition is the number of the text it was found in, the text is the fragment of that
    text it follows from; accepted values and the phrase of a hint are entries, word for word.
    The field names the field of the declaration whose values are accepted and is empty for the
    other kinds.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    condition: int = Field(ge=1)
    key: Literal[
        "accepted",
        "address_waived",
        "address_required",
        "transshipment_optional",
        "transshipment_hint",
        "transport_optional",
    ]
    field: Literal["", "cargo", "transport", "transshipment", "departure", "destination", "policy"]
    text: str
    entries: tuple[str, ...]


class Construal(BaseModel):
    """Answer of the model about the special conditions of one policy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provisions: tuple[Provision, ...]
