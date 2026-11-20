from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Final, Protocol, final

from app.domain.errors import IncomparableError
from app.domain.field import Field
from app.domain.money import Money
from app.domain.policy import Policy
from app.domain.shipment import Shipment
from app.domain.status import Match, Review, Status
from app.rules.outcome import Finding, Outcome
from app.rules.presence import Stated
from app.rules.probe import Probe
from app.rules.rate import Percent

_PHRASES = r"[;\n]|,\s|\.\s"
_SHORT = 3
_ORDER = {"premium_match": 0, "premium_differs": 1, "premium_currency": 2}


class Quotes(Protocol):
    """Sums of a text that its reader takes for a premium."""

    def amounts(self, text: str) -> tuple[Money, ...]: ...


class Comparison(Protocol):
    """Judgement of the sums that a text calls a premium against the calculated ones."""

    def outcome(
        self, premiums: Sequence[Money], expected: Sequence[Money], values: Mapping[str, str]
    ) -> Outcome: ...


@final
class Within:
    """Comparison that matches if any premium is within the slack of any calculated sum.

    Otherwise a differing premium gets the status of the card for a difference, and premiums
    in another currency than the calculated sums are neither converted nor compared and get
    the status of the card for a foreign currency.
    """

    __slots__ = ("_slack", "_statuses")

    def __init__(self, statuses: Mapping[str, Status], slack: Decimal) -> None:
        self._statuses: Final = {"premium_match": Match(), **statuses}
        self._slack: Final = slack

    def outcome(
        self, premiums: Sequence[Money], expected: Sequence[Money], values: Mapping[str, str]
    ) -> Outcome:
        pairs = tuple(
            (self._name(premium, calculated), premium, calculated)
            for premium in premiums
            for calculated in expected
        )
        name, premium, calculated = min(pairs, key=lambda pair: _ORDER[pair[0]])
        return Finding(
            self._statuses[name],
            name,
            {**values, "amount": premium.text(), "limit": calculated.text()},
        )

    def _name(self, premium: Money, calculated: Money) -> str:
        try:
            near = premium.near(calculated, self._slack)
        except IncomparableError:
            return "premium_currency"
        return "premium_match" if near else "premium_differs"


@final
class Premium:
    """Probe that checks an insurance premium stated in a free text against the insured sum
    of the shipment times a rate of the policy clause.

    The policy is asked for the clause only when the text states a premium, so other details
    without one never depend on the profile. A text with no premium, or a profile without the
    clause, goes to the inner probe; an unreadable rate or insured sum needs a person.
    """

    __slots__ = ("_comparison", "_key", "_probe", "_quotes")

    def __init__(self, key: str, quotes: Quotes, comparison: Comparison, probe: Probe) -> None:
        self._key: Final = key
        self._quotes: Final = quotes
        self._comparison: Final = comparison
        self._probe: Final = probe

    def outcome(self, field: Field, shipment: Shipment, policy: Policy) -> Outcome:
        premiums = self._quotes.amounts(field.text())
        if not premiums:
            return self._probe.outcome(field, shipment, policy)
        clause = policy.clause(self._key, shipment)
        if not Stated(clause).exists():
            return self._probe.outcome(field, shipment, policy)
        values = {"reference": clause.reference(), "entry": field.text()}
        rates = tuple(
            rate
            for entry in (*clause.entries(), clause.text())
            for rate in Percent(entry).fractions()
        )
        insured = shipment.field("sum").amounts()
        if not rates:
            return Finding(Review(), "rate_unreadable", values)
        if not insured:
            return Finding(Review(), "sum_unreadable", values)
        return self._comparison.outcome(
            premiums, tuple(insured[0].share(rate) for rate in rates), values
        )
