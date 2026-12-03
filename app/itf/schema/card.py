from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from app.itf.errors import CardError


class Example(BaseModel):
    """Term of another contract with the codes that specialists mapped it to, no codes when
    the term is too broad and they ask the client."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term: str
    codes: tuple[str, ...]


class Guide(BaseModel):
    """Card of an ITF field: the sheet of its RDM reference, the rule of mapping the terms of a
    contract to it, the examples of specialists and the sources they come from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sheet: str
    rule: str
    examples: tuple[Example, ...] = ()
    evidence: tuple[str, ...]


def guide(path: Path) -> Guide:
    try:
        written = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise CardError(
            f"Карточка ИТФ {path.name} не читается как YAML: {str(error).splitlines()[0]}"
        ) from error
    try:
        return Guide.model_validate(written)
    except ValidationError as error:
        problem = error.errors()[0]
        raise CardError(
            f"Карточка ИТФ {path.name} не соответствует схеме: "
            f"{'.'.join(str(part) for part in problem['loc']) or 'карточка'} — {problem['msg']}"
        ) from error
