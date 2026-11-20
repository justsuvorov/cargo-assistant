from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Final, final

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

_ORDER = {"premium_match": 0, "premium_differs": 1, "premium_currency": 2}


@final
class Premium:
    """Probe that checks an insurance premium stated in a free text against the insured sum
    of the shipment times a rate of the policy clause, within a slack.

    The policy is asked for the clause only when the text states a sum, so other details
    without a premium never depend on the profile. A text with no sum, or a profile without
    the clause, goes to the inner probe. The premium matches if any sum of the text is within
    the slack of the calculation by any rate; sums in another currency than the insured sum
    are neither converted nor compared and get the status of the card for a foreign currency.
    """

    __slots__ = ("_key", "_probe", "_slack", "_statuses")

    def __init__(
        self, key: str, differs: Status, foreign: Status, slack: Decimal, probe: Probe
    ) -> None:
        self._key: Final = key
        self._statuses: Final = {
            "premium_match": Match(),
            "premium_differs": differs,
            "premium_currency": foreign,
        }
        self._slack: Final = slack
        self._probe: Final = probe

    def outcome(self, field: Field, shipment: Shipment, policy: Policy) -> Outcome:
        if not field.amounts():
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
        return self._compared(
            field.amounts(), tuple(insured[0].share(rate) for rate in rates), values
        )

    def _compared(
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
