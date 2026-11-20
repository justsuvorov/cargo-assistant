from typing import Final, final

from app.domain.card import Card
from app.domain.declaration import Declaration
from app.domain.place import Spot
from app.domain.policy import Policy
from app.domain.verdict import Ruling, Verdict
from app.reconcile.reconciliation import Findings, Found, Reconciliation
from app.rules.cards import Headers


@final
class Headed:
    """Reconciliation that answers the fields of the header of a declaration once.

    A declaration of the table form with several shipment rows states the insurer, the policy and
    the beneficiary for all of them; which fields are such is said by the cards, as the header. When such a field has the same value and the same verdict in
    every row, the verdicts are folded into one that takes the number of the declaration, without
    the row suffix, and stands where the first row would have it. When the rows differ in the
    value or in the verdict, every row keeps its own verdict, so that no disagreement is lost.
    """

    __slots__ = ("_headers", "_inner")

    def __init__(self, inner: Reconciliation, headers: Headers) -> None:
        self._inner: Final = inner
        self._headers: Final = headers

    def cards(self, form: str) -> tuple[Card, ...]:
        return self._inner.cards(form)

    def findings(self, declaration: Declaration, policy: Policy) -> Findings:
        found = self._inner.findings(declaration, policy)
        rows = tuple(each.number() for each in declaration.shipments())
        folded = {
            key: self._one(declaration, key, found.verdicts())
            for key in self._headers.header(declaration.form())
            if len(rows) > 1 and self._same(declaration, key, found.verdicts(), len(rows))
        }
        verdicts = found.verdicts()
        firsts = {
            key: next(index for index, each in enumerate(verdicts) if each.place().field() == key)
            for key in folded
        }
        return Found(
            tuple(
                folded.get(each.place().field(), each)
                for index, each in enumerate(verdicts)
                if firsts.get(each.place().field(), index) == index
            ),
            found.expected() - (len(rows) - 1) * len(folded),
        )

    def _same(
        self, declaration: Declaration, key: str, verdicts: tuple[Verdict, ...], rows: int
    ) -> bool:
        mine = tuple(each for each in verdicts if each.place().field() == key)
        values = {
            (
                each.field(key).text(),
                each.field(key).dates(),
                each.field(key).entries(),
                repr(each.field(key).amounts()),
            )
            for each in declaration.shipments()
        }
        answers = {
            (
                each.status().key(),
                each.reason().code(),
                each.reason().source(),
                each.remark().comment(),
                each.remark().reference(),
            )
            for each in mine
        }
        return len(mine) == rows and len(values) == 1 and len(answers) == 1

    def _one(self, declaration: Declaration, key: str, verdicts: tuple[Verdict, ...]) -> Verdict:
        first = next(each for each in verdicts if each.place().field() == key)
        return Ruling(
            Spot(declaration.number(), key), first.status(), first.reason(), first.remark()
        )
