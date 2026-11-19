from datetime import date

from hamcrest import assert_that, equal_to

from app.policy.carriers import Carriers
from app.policy.outcome import Result
from app.policy.papers import Agreement, Opened


def _amendment(reference: str, number: int, text: str) -> Agreement:
    return Agreement(Opened(reference, text), number, date(2026, 1, 1), ())


def test_takes_lines_of_the_last_amendment_named_after_carriers() -> None:
    carriers = Carriers(
        (
            _amendment("ДС/Перевозчики 2.docx", 2, "Один\n\nДва"),
            _amendment("Перевозчики 7/a.docx", 7, "Три\n Четыре "),
            _amendment("ДС/9.docx", 9, "Пять"),
        ),
        Result(("Папка",), ("проблема",)),
    )
    assert_that(
        (carriers.survey().items(), carriers.survey().problems()),
        equal_to((("Три", "Четыре"), ("проблема",))),
        "Carriers do not take the lines of the last amendment named after carriers",
    )


def test_keeps_the_folder_list_without_amendments_named_after_carriers() -> None:
    assert_that(
        Carriers((_amendment("ДС/1.docx", 1, "Один"),), Result(("Папка",), ())).survey().items(),
        equal_to(("Папка",)),
        "Carriers do not keep the list of the folder when no amendment is named after carriers",
    )
