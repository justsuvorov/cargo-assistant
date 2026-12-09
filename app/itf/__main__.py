import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import TextIO

from app.core.journal import LogJournal
from app.core.schema.environment import Environment
from app.domain.errors import UnreadableError
from app.domain.status import Review
from app.ingest.xlsx import Xlsx
from app.itf.correspondence import Correspondence
from app.itf.errors import CardError
from app.itf.reference import AbsentError, Catalog, Template
from app.itf.terms import Revising, Terms
from app.llm.assembly import Configured
from app.llm.errors import MisconfiguredError
from app.llm.ledger import Memory
from app.llm.model import Model
from app.policy.directory import Directory

type Command = Callable[[argparse.Namespace, Environment], int]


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


def terms(folder: Path, day: date, model: Model, size: int, out: TextIO) -> None:
    read = Revising(Directory(folder).package(), model, day, size).terms()
    json.dump(
        {"points": [_point(read, point) for point in read.points()], "problems": read.problems()},
        out,
        ensure_ascii=False,
        indent=2,
    )
    out.write("\n")


def _point(read: Terms, point: str) -> dict[str, object]:
    try:
        clause = read.clause(point)
        superseded = read.superseded(point)
    except UnreadableError as error:
        return {"point": point, "state": Review().text(), "text": "", "reason": str(error)}
    return {
        "point": point,
        "state": "есть" if clause.text() else "нет",
        "source": clause.reference(),
        "text": clause.text(),
        "superseded": [wording.source for wording in superseded],
    }


def main(arguments: Sequence[str] = ()) -> int:
    given = _parser().parse_args(list(arguments) if arguments else sys.argv[1:])
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    commands: dict[str, Command] = {"match": _match, "terms": _terms}
    try:
        return commands[given.command](given, Environment(given.env))
    except MisconfiguredError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    except (AbsentError, CardError, UnreadableError) as error:
        sys.stderr.write(f"{error}\n")
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.itf",
        description="Автозаполнение ИТФ из книги и пакета полиса; модель берётся из настроек LLM_*",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env", default=".env", help="файл с переменными окружения")
    commands = parser.add_subparsers(dest="command", required=True)
    matching = commands.add_parser(
        "match", parents=[common], help="сопоставить формулировки со справочником RDM"
    )
    matching.add_argument("book", type=Path, help="книга ИТФ новой формы (.xlsm) со справочниками")
    matching.add_argument("title", help="лист справочника, например «Категория груза»")
    matching.add_argument("terms", nargs="*", help="формулировки договора для одного поля")
    reading = commands.add_parser(
        "terms", parents=[common], help="условия ГП и ДС, действующие на дату, по пунктам"
    )
    reading.add_argument("folder", type=Path, help="папка полиса: ГП в корне, ДС в папке «ДС»")
    reading.add_argument("--date", type=date.fromisoformat, required=True, help="ГГГГ-ММ-ДД")
    return parser


def _match(given: argparse.Namespace, environment: Environment) -> int:
    model = _model(environment)
    match(
        Template(Xlsx(given.book), Path(environment.cards_dir) / "itf"),
        given.title,
        tuple(given.terms),
        model,
        sys.stdout,
    )
    return 0


def _terms(given: argparse.Namespace, environment: Environment) -> int:
    terms(given.folder, given.date, _model(environment), environment.itf_pack_chars, sys.stdout)
    return 0


def _model(environment: Environment) -> Model:
    return Configured(environment, LogJournal(logging.getLogger("itf")), Memory()).model()


if __name__ == "__main__":
    sys.exit(main())
