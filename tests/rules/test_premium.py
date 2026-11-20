from decimal import Decimal

from hamcrest import assert_that, equal_to

from app.declarations.schema import Fields
from app.declarations.sums import Phrased
from app.domain.clause import Clause
from app.domain.place import Spot
from app.domain.policy import Policy, Unbound, Vacant
from app.domain.status import Match, Review
from app.domain.verdict import Verdict
from app.rules.answers import Replies
from app.rules.premium import Premium, Within
from app.rules.probe import Constant, Doubted
from app.rules.wording import Comments
from tests.rules.fakes import Paper, Profile, Text


def _verdict(other: str, insured: tuple[str, str], policy: Policy) -> Verdict:
    shipment = Paper("9", "vertical", ({"other": (other,), "sum": insured},)).shipments()[0]
    return (
        Doubted(
            Premium(
                "premium_rate",
                Phrased(("премия", "СП", "premium")),
                Within(
                    {"premium_differs": Review(), "premium_currency": Review()}, Decimal("0.01")
                ),
                Constant(Match(), "filled"),
            )
        )
        .outcome(Fields().field("other", (other,)), shipment, policy)
        .verdict(
            Spot("9", "other"),
            Comments(
                {
                    "match": "Указано: {entry}",
                    "mismatch": "",
                    "review": "",
                    "premium_differs": "премия в декларации {amount}, расчётная {limit}",
                    "premium_currency": "валюты {amount} и {limit}",
                    "policy_profile": "нет профиля",
                }
            ),
            Replies((), ()),
        )
    )


def _rated(*entries: str) -> Policy:
    clauses: dict[str, Clause] = {"premium_rate": Text("ГП п. 7", "Ставка", entries=entries)}
    return Profile(clauses)


def test_premium_equal_to_sum_times_rate_matches() -> None:
    verdict = _verdict("Страховая премия - 500 рублей", ("1000000", "RUB"), _rated("0,05%"))
    assert_that(
        (verdict.status().key(), verdict.reason().code()),
        equal_to(("match", "other.premium_match")),
        "Premium does not match a premium equal to the sum times the rate",
    )


def test_premium_within_a_kopeck_of_the_calculated_one_matches() -> None:
    assert_that(
        _verdict("Премия 500,01 рублей", ("1000000", "RUB"), _rated("0,05%")).status().key(),
        equal_to("match"),
        "Premium does not accept a difference within the slack",
    )


def test_other_premium_needs_a_check_and_names_both_sums() -> None:
    verdict = _verdict("Премия 600 рублей", ("1000000", "RUB"), _rated("0,05%"))
    assert_that(
        (verdict.status().key(), verdict.remark().comment()),
        equal_to(("review", "премия в декларации 600,00 RUB, расчётная 500,00 RUB")),
        "Premium does not send a differing premium to a person with both sums",
    )


def test_premium_in_another_currency_needs_a_check() -> None:
    verdict = _verdict("Premium 120.50 USD", ("1000000", "RUB"), _rated("0,05%"))
    assert_that(
        (verdict.status().key(), verdict.reason().code()),
        equal_to(("review", "other.premium_currency")),
        "Premium does not send sums in different currencies to a person",
    )


def test_text_without_a_premium_matches_and_does_not_ask_the_policy() -> None:
    verdict = _verdict(
        "Перевозка с сопровождением", ("1000000", "RUB"), Unbound("policy_profile", "1")
    )
    assert_that(
        (verdict.status().key(), verdict.reason().code()),
        equal_to(("match", "other.filled")),
        "Premium asks the policy about other details with no premium",
    )


def test_premium_without_a_rate_in_the_profile_is_the_full_text() -> None:
    verdict = _verdict("Премия 600 рублей", ("1000000", "RUB"), Vacant("1"))
    assert_that(
        (verdict.status().key(), verdict.remark().comment()),
        equal_to(("match", "Указано: Премия 600 рублей")),
        "Premium does not leave other details as they are when the profile has no rate",
    )


def test_premium_with_a_declaration_bound_to_no_policy_needs_a_check() -> None:
    verdict = _verdict("Премия 600 рублей", ("1000000", "RUB"), Unbound("policy_profile", "1"))
    assert_that(
        (verdict.status().key(), verdict.remark().comment()),
        equal_to(("review", "нет профиля")),
        "Premium does not send a premium without a profile to a person",
    )


def test_rate_that_is_not_a_percent_needs_a_check() -> None:
    assert_that(
        _verdict("Премия 600 рублей", ("1000000", "RUB"), _rated("по тарифу")).reason().code(),
        equal_to("other.rate_unreadable"),
        "Premium compares a premium with a rate that it cannot read",
    )


def test_unreadable_insured_sum_needs_a_check() -> None:
    assert_that(
        _verdict("Премия 600 рублей", ("", ""), _rated("0,05%")).reason().code(),
        equal_to("other.sum_unreadable"),
        "Premium compares a premium with an insured sum that it cannot read",
    )


def test_any_of_several_rates_may_give_the_premium() -> None:
    assert_that(
        _verdict("Премия 10000 рублей", ("1000000", "RUB"), _rated("0,05%", "1%")).status().key(),
        equal_to("match"),
        "Premium does not accept a premium that one of the rates gives",
    )


def test_sum_that_is_not_the_premium_does_not_hide_the_matching_one() -> None:
    assert_that(
        _verdict("Премия 500 рублей, франшиза 5 USD", ("1000000", "RUB"), _rated("0,05%"))
        .status()
        .key(),
        equal_to("match"),
        "Premium does not match the premium when another sum is in the text",
    )


def test_sum_without_a_premium_word_is_not_a_premium() -> None:
    verdict = _verdict("Франшиза 5000 рублей", ("1000000", "RUB"), _rated("0,05%"))
    assert_that(
        (verdict.status().key(), verdict.reason().code()),
        equal_to(("match", "other.filled")),
        "Premium does not leave a sum without a premium word as the full text",
    )


def test_sum_without_a_premium_word_does_not_ask_the_policy() -> None:
    verdict = _verdict("Франшиза 5000 рублей", ("1000000", "RUB"), Unbound("policy_profile", "1"))
    assert_that(
        verdict.status().key(),
        equal_to("match"),
        "Premium does not keep from asking the policy about a sum without a premium word",
    )


def test_premium_word_is_matched_by_stem_and_case() -> None:
    assert_that(
        tuple(
            _verdict(text, ("1000000", "RUB"), _rated("0,05%")).reason().code()
            for text in (
                "СТРАХОВАЯ ПРЕМИЯ - 600 рублей",
                "Премии 600 рублей",
                "СП 600 рублей",
                "Спецодежда 600 рублей",
            )
        ),
        equal_to(
            (
                "other.premium_differs",
                "other.premium_differs",
                "other.premium_differs",
                "other.filled",
            )
        ),
        "Premium does not match a premium word by its stem and ignoring case",
    )


def test_premium_is_the_sum_after_the_word_in_its_own_phrase() -> None:
    verdict = _verdict("Франшиза 5 USD; премия 500 рублей", ("1000000", "RUB"), _rated("0,05%"))
    assert_that(
        verdict.reason().code(),
        equal_to("other.premium_match"),
        "Premium does not take the sum after the premium word of its own phrase",
    )
