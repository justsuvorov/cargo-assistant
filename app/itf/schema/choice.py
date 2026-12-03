from pydantic import BaseModel, ConfigDict


class Choice(BaseModel):
    """Answer of the model about one term of the contract: its number and the codes of the
    reference entries that the term covers, empty when no entry fits."""

    model_config = ConfigDict(extra="forbid")

    id: int
    codes: list[str]


class Choices(BaseModel):
    """Answer of the model about all terms of one field, one choice per term."""

    model_config = ConfigDict(extra="forbid")

    answers: list[Choice]
