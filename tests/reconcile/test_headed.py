import random
import string

from hamcrest import assert_that, equal_to

from app.domain.declaration import Declaration
from app.domain.place import Spot
from app.domain.policy import Policy, Vacant
from app.domain.reason import Cause
from app.domain.remark import Note
from app.domain.status import Match
from app.domain.verdict import Ruling, Verdict
from app.reconcile.headed import Headed
from app.reconcile.reconciliation import Carded
from tests.rules.fakes import Paper


class Fixed:
    """Card that gives the same comment to every row, or a comment of the row when told so."""

    def __init__(self, field: str, *, by_row: bool) -> None:
        self._field = field
        self._by_row = by_row

    def field(self) -> str:
        return self._field

    def covers(self, form: str) -> bool:
        return bool(form)

    def title(self, form: str) -> str:
        return form

    def subject(self) -> str:
        return self._field

    def verdicts(self, declaration: Declaration, _policy: Policy) -> tuple[Verdict, ...]:
        return tuple(
            Ruling(
                Spot(each.number(), self._field),
                Match(),
                Cause(self._field, "rule"),
                Note(each.number() if self._by_row else "", ""),
            )
            for each in declaration.shipments()
        )


class Deck:
    """Deck of an insurer card and a cargo card."""

    def __init__(self, *, by_row: bool = False) -> None:
        self._by_row = by_row

    def cards(self, _form: str) -> tuple[Fixed, ...]:
        return (Fixed("insurer", by_row=self._by_row), Fixed("cargo", by_row=True))


    def header(self, _form: str) -> frozenset[str]:
        return frozenset({"insurer"})


def word() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=6))


def _places(verdicts: tuple[Verdict, ...]) -> list[tuple[str, str]]:
    return [(each.place().shipment(), each.place().field()) for each in verdicts]


def _row(insurer: str, cargo: str) -> dict[str, tuple[str, ...]]:
    return {"insurer": (insurer,), "cargo": (cargo,)}


def test_folds_the_header_field_of_equal_rows_into_one_verdict_of_the_declaration() -> None:
    number, name = word(), word()
    found = Headed(Carded(Deck()), Deck()).findings(
        Paper(number, "psg", (_row(name, "a"), _row(name, "b"), _row(name, "c"))), Vacant("0000")
    )
    assert_that(
        (_places(found.verdicts()), found.expected()),
        equal_to(
            (
                [
                    (number, "insurer"),
                    (f"{number}/1", "cargo"),
                    (f"{number}/2", "cargo"),
                    (f"{number}/3", "cargo"),
                ],
                4,
            )
        ),
        "Headed does not fold the equal header field into one row of the declaration",
    )


def test_keeps_a_row_per_shipment_when_the_header_values_differ() -> None:
    number = word()
    found = Headed(Carded(Deck()), Deck()).findings(
        Paper(number, "psg", (_row(word(), "a"), _row(word(), "a"))), Vacant("0000")
    )
    assert_that(
        (_places(found.verdicts()), found.expected()),
        equal_to(
            (
                [
                    (f"{number}/1", "insurer"),
                    (f"{number}/1", "cargo"),
                    (f"{number}/2", "insurer"),
                    (f"{number}/2", "cargo"),
                ],
                4,
            )
        ),
        "Headed does not keep a disagreement between the rows in a header field",
    )


def test_keeps_a_row_per_shipment_when_equal_values_get_different_verdicts() -> None:
    number, name = word(), word()
    found = Headed(Carded(Deck(by_row=True)), Deck()).findings(
        Paper(number, "psg", (_row(name, "a"), _row(name, "a"))), Vacant("0000")
    )
    assert_that(
        len(found.verdicts()),
        equal_to(4),
        "Headed does not keep rows whose verdicts differ although the values are equal",
    )


def test_leaves_a_single_row_declaration_as_it_is() -> None:
    number = word()
    found = Headed(Carded(Deck()), Deck()).findings(
        Paper(number, "psg", (_row(word(), "a"),)), Vacant("0000")
    )
    assert_that(
        _places(found.verdicts()),
        equal_to([(number, "insurer"), (number, "cargo")]),
        "Headed does not leave a declaration with one row as it is",
    )


def test_does_not_fold_a_field_that_is_not_of_the_header() -> None:
    number, name = word(), word()
    found = Headed(Carded(Deck()), Deck()).findings(
        Paper(number, "psg", (_row(name, "a"), _row(name, "a"))), Vacant("0000")
    )
    assert_that(
        [each for each in _places(found.verdicts()) if each[1] == "cargo"],
        equal_to([(f"{number}/1", "cargo"), (f"{number}/2", "cargo")]),
        "Headed does not keep the verdicts of a position field",
    )
