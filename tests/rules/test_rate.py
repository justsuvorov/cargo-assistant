from decimal import Decimal

from hamcrest import assert_that, empty, equal_to

from app.rules.rate import Percent


def test_percent_signs_and_words_give_fractions() -> None:
    assert_that(
        tuple(
            Percent(text).fractions()
            for text in ("0,05%", "0.05 %", "0,05 процента", "Ставка 0,05 percent от суммы")
        ),
        equal_to(((Decimal("0.0005"),),) * 4),
        "Percent does not read a rate written in percent",
    )


def test_text_without_percent_gives_no_rates() -> None:
    assert_that(
        Percent("тариф 0,05 от суммы, 12.05.2026").fractions(),
        empty(),
        "Percent does not leave out a number without a percent mark",
    )


def test_several_rates_are_given_in_their_order() -> None:
    assert_that(
        Percent("0,05% и 1 %").fractions(),
        equal_to((Decimal("0.0005"), Decimal("0.01"))),
        "Percent does not give every rate of a text",
    )
