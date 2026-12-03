import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from app.core.journal import LogJournal
from app.core.schema.environment import Environment
from app.ingest.xlsx import Xlsx
from app.itf.correspondence import Correspondence
from app.itf.errors import CardError
from app.itf.reference import AbsentError, Catalog, Template
from app.llm.assembly import Configured
from app.llm.errors import MisconfiguredError
from app.llm.ledger import Memory
from app.llm.model import Model


def match(catalog: Catalog, title: str, terms: tuple[str, ...], model: Model, out: TextIO) -> None:
    mapping = Correspondence(
        catalog.reference(title), model, LogJournal(logging.getLogger("itf")), title
    ).mapping(terms)
    out.write(
        json.dumps(
            {"value": mapping.value(), "state": mapping.state().text(), "note": mapping.note()},
            ensure_ascii=False,
        )
        + "\n"
    )


def main(arguments: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.itf",
        description="Сопоставление формулировок договора со справочником RDM из книги ИТФ; "
        "модель берётся из настроек LLM_*",
    )
    parser.add_argument("command", choices=("match",), help="match — сопоставить формулировки")
    parser.add_argument("book", type=Path, help="книга ИТФ новой формы (.xlsm) со справочниками")
    parser.add_argument("title", help="лист справочника, например «Категория груза»")
    parser.add_argument("terms", nargs="*", help="формулировки договора для одного поля")
    parser.add_argument("--env", default=".env", help="файл с переменными окружения")
    given = parser.parse_args(list(arguments) if arguments else sys.argv[1:])
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    environment = Environment(given.env)
    try:
        model = Configured(environment, LogJournal(logging.getLogger("itf")), Memory()).model()
    except MisconfiguredError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    try:
        match(
            Template(Xlsx(given.book), Path(environment.cards_dir) / "itf"),
            given.title,
            tuple(given.terms),
            model,
            sys.stdout,
        )
    except (AbsentError, CardError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
