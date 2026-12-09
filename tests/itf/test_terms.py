import random
from datetime import date
from pathlib import Path

from docx import Document
from hamcrest import assert_that, contains_string, equal_to, raises
from pydantic import BaseModel

from app.domain.errors import UnreadableError
from app.itf.schema.change import Change, Changes, Revisions
from app.itf.terms import Revising, Terms
from app.llm.deadline import Deadline, Rhythm
from app.llm.errors import TruncatedError
from app.llm.fake import FakeModel
from app.llm.ledger import Memory, Route
from app.llm.messages import Message
from app.llm.model import Strict
from app.llm.provider import Answered, Cut, Insistent, Reply
from app.llm.schema.shape import Shape
from app.policy.assembled import Assembled, Listed, Noted
from app.policy.directory import Directory
from app.policy.opening import Unopened
from app.policy.package import Amendment
from app.policy.papers import Agreement, Opened
from tests.llm.stub import Quiet


def _package(*amendments: Amendment, policy: str = "") -> Assembled:
    return Assembled(
        Opened(
            "ГП.docx",
            policy
            or "Генеральный полис\n"
            + "".join(f"{number}. Пункт\n" for number in range(1, 13))
            + "13. Условия: 13.1. Старое условие\n13.2. Соседнее условие\n14. Иное",
        ),
        amendments,
        Listed((), ()),
        Noted((), ()),
    )


def _agreement(
    number: int, text: str, effective: date = date(2025, 6, 1), scope: tuple[str, ...] = ()
) -> Agreement:
    return Agreement(Opened(f"ДС/ДС {number}.docx", text), number, effective, scope)


class _Cut:
    """Model double whose answer about more than one amendment is cut at the limit of tokens;
    it remembers every request."""

    def __init__(self, model: FakeModel) -> None:
        self.model = model
        self.asked: list[tuple[Message, ...]] = []

    def answer[T: BaseModel](
        self, purpose: str, messages: tuple[Message, ...], schema: type[T]
    ) -> T:
        self.asked.append(messages)
        if "+" in purpose:
            raise TruncatedError(f"Ответ на запрос {purpose} обрезан")
        return self.model.answer(purpose, messages, schema)


class _Exhausted:
    """Backend double whose model spends the whole token limit on reasoning about more than one
    amendment and answers about a single one from the recorded answers by its text."""

    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers

    def reply(self, messages: tuple[Message, ...], _shape: Shape, _deadline: Deadline) -> Reply:
        request = messages[-1].text()
        if "=== Документ 2 ===" in request:
            return Cut("", (5, 4))
        return Answered(
            next(answer for text, answer in self.answers.items() if text in request), (5, 4)
        )


def _answer(*changes: tuple[str, str, str]) -> str:
    return Revisions(
        amendments=(
            Changes(
                id=1,
                changes=tuple(
                    Change.model_validate({"point": point, "action": action, "text": text})
                    for point, action, text in changes
                ),
            ),
        )
    ).model_dump_json()


def test_reads_points_and_the_continuation_of_the_next_point() -> None:
    terms = Revising(
        _package(policy="Преамбула\n1. Первый пункт\n2. Второй пункт\nПродолжение"),
        FakeModel({}),
        date(2025, 1, 1),
        100_000,
    ).terms()
    assert_that(
        (terms.points(), terms.clause("2").text()),
        equal_to((("Преамбула", "1", "2", "Подписи сторон"), "2. Второй пункт\nПродолжение")),
        "Terms do not keep the continuation of the next point",
    )


def test_replaces_a_subpoint_by_the_amendment_and_keeps_its_neighbour() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 13.1 в редакции: «13.1. Новое условие»")),
        FakeModel({"itf.amendments.5": _answer(("13.1", "wording", "13.1. Новое условие"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        terms.clause("13").text(),
        equal_to("13. Условия:\n13.1. Новое условие\n13.2. Соседнее условие"),
        "Terms do not replace a subpoint by the amendment",
    )


def test_gives_the_replaced_wording_as_superseded() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 13.1 в редакции: «13.1. Новое условие»")),
        FakeModel({"itf.amendments.5": _answer(("13.1", "wording", "13.1. Новое условие"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        tuple((wording.source, wording.text) for wording in terms.superseded("13")),
        equal_to((("ГП п. 13.1", "13.1. Старое условие"),)),
        "Terms do not give the replaced wording as superseded",
    )


def test_gives_the_standing_wordings_one_by_one() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 13.1 в редакции: «13.1. Новое условие»")),
        FakeModel({"itf.amendments.5": _answer(("13.1", "wording", "13.1. Новое условие"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        tuple(
            (wording.source, wording.amendment, wording.effective)
            for wording in terms.standing("13")
        ),
        equal_to(
            (
                ("ГП п. 13", 0, date.min),
                ("ДС 5 п. 13.1", 5, date(2025, 6, 1)),
                ("ГП п. 13.2", 0, date.min),
            )
        ),
        "Terms do not give the standing wordings one by one",
    )


def test_takes_the_later_amendment_over_the_earlier_one() -> None:
    terms = Revising(
        _package(
            _agreement(
                5, "Пункт 14 Полиса принять в следующей редакции:\n«14. Пятое»", date(2025, 6, 1)
            ),
            _agreement(
                6, "Пункт 14 Полиса принять в следующей редакции:\n«14. Шестое»", date(2025, 6, 2)
            ),
        ),
        FakeModel(
            {
                "itf.amendments.5+6": Revisions(
                    amendments=tuple(
                        Changes(
                            id=index, changes=(Change(point="14", action="wording", text=text),)
                        )
                        for index, text in ((1, "14. Пятое"), (2, "14. Шестое"))
                    )
                ).model_dump_json(),
            }
        ),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        terms.clause("14").reference(),
        equal_to("ДС 6 п. 14"),
        "Terms do not take the later amendment over the earlier one",
    )


def test_asks_the_model_once_about_amendments_that_fit_one_request() -> None:
    numbers = range(1, random.randint(5, 40))
    model = FakeModel(
        {
            "itf.amendments." + "+".join(map(str, numbers)): Revisions(
                amendments=tuple(Changes(id=number, changes=()) for number in numbers)
            ).model_dump_json()
        }
    )
    Revising(
        _package(*(_agreement(number, f"ДС {number} продлевает полис") for number in numbers)),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        model.count(),
        equal_to(1),
        "Terms do not ask the model once about amendments that fit one request",
    )


def test_asks_the_model_again_about_an_amendment_beyond_the_size_of_a_request() -> None:
    model = FakeModel({f"itf.amendments.{number}": _answer() for number in (5, 6)})
    Revising(
        _package(
            _agreement(5, "ДС пять продлевает полис"), _agreement(6, "ДС шесть продлевает полис")
        ),
        model,
        date(2025, 7, 1),
        len("ДС пять продлевает полис"),
    ).terms()
    assert_that(
        model.count(),
        equal_to(2),
        "Terms do not ask the model again about an amendment beyond the size of a request",
    )


def test_asks_again_in_halves_about_a_pack_whose_answer_is_cut() -> None:
    texts = (
        "Изложить пункт 13 в редакции:\n«13. Пятое»",
        "Изложить пункт 14 в редакции:\n«14. Шестое»",
    )
    model = _Cut(
        FakeModel(
            {
                "itf.amendments.5": _answer(("13", "wording", "13. Пятое")),
                "itf.amendments.6": _answer(("14", "wording", "14. Шестое")),
            }
        )
    )
    terms = Revising(
        _package(_agreement(5, texts[0]), _agreement(6, texts[1])),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (
            tuple(tuple(text in messages[-1].text() for text in texts) for messages in model.asked),
            terms.clause("13").reference(),
            terms.clause("14").reference(),
        ),
        equal_to((((True, True), (True, False), (False, True)), "ДС 5 п. 13", "ДС 6 п. 14")),
        "Terms do not ask again in halves about a pack whose answer is cut",
    )


def test_asks_again_in_halves_when_the_model_spends_the_limit_on_reasoning() -> None:
    texts = (
        "Изложить пункт 13 в редакции:\n«13. Пятое»",
        "Изложить пункт 14 в редакции:\n«14. Шестое»",
    )
    terms = Revising(
        _package(_agreement(5, texts[0]), _agreement(6, texts[1])),
        Strict(
            Insistent(
                _Exhausted(
                    {
                        texts[0]: _answer(("13", "wording", "13. Пятое")),
                        texts[1]: _answer(("14", "wording", "14. Шестое")),
                    }
                ),
                Rhythm(3, 0.0),
                Quiet(),
            ),
            Route("vsk", "m"),
            Memory(),
            5.0,
        ),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (terms.clause("13").reference(), terms.clause("14").reference()),
        equal_to(("ДС 5 п. 13", "ДС 6 п. 14")),
        "Terms do not ask again in halves when the model spends the limit on reasoning",
    )


def test_reads_typical_amendments_without_the_model() -> None:
    model = FakeModel({})
    numbers = range(1, random.randint(3, 20))
    terms = Revising(
        _package(
            *(
                _agreement(
                    number,
                    "Пункт 14 (Безусловная франшиза) Полиса принять в следующей редакции:\n"
                    f"«14. Франшиза {number}»",
                    date(2025, 6, number),
                )
                for number in numbers
            )
        ),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (model.count(), terms.clause("14").reference(), terms.clause("14").text()),
        equal_to((0, f"ДС {numbers[-1]} п. 14", f"14. Франшиза {numbers[-1]}")),
        "Terms do not read typical amendments without the model",
    )


def test_replaces_a_subpoint_of_a_point_that_a_typical_amendment_worded_anew() -> None:
    model = FakeModel({})
    terms = Revising(
        _package(
            _agreement(
                1,
                "Пункт 13 Полиса принять в следующей редакции:\n"
                "«13. Новые условия:\n13.1. Первое\n13.2. Второе»",
            ),
            _agreement(
                2,
                "Подпункт 13.2 Полиса принять в следующей редакции:\n«13.2. Третье»",
                date(2025, 6, 2),
            ),
        ),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (model.count(), terms.clause("13").text()),
        equal_to((0, "13. Новые условия:\n13.1. Первое\n13.2. Третье")),
        "Terms do not let a later amendment replace a subpoint of a point worded anew",
    )


def test_takes_the_subpoints_that_the_model_finds_under_a_point_worded_anew() -> None:
    terms = Revising(
        _package(
            _agreement(5, "Изложить пункт 13 в редакции:\n«13. Новые условия:\n13.1. Первое»")
        ),
        FakeModel(
            {
                "itf.amendments.5": _answer(
                    ("13", "wording", "13. Новые условия:"), ("13.1", "wording", "13.1. Первое")
                )
            }
        ),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        tuple(wording.source for wording in terms.standing("13")),
        equal_to(("ДС 5 п. 13", "ДС 5 п. 13.1")),
        "Terms do not take the subpoints that the model finds under a point worded anew",
    )


def test_asks_the_model_only_about_amendments_that_code_does_not_read() -> None:
    model = FakeModel({"itf.amendments.6": _answer(("13", "wording", "13. Шестое"))})
    terms = Revising(
        _package(
            _agreement(5, "Пункт 14 Полиса принять в следующей редакции:\n«14. Пятое»"),
            _agreement(6, "Изложить пункт 13 в редакции:\n«13. Шестое»"),
        ),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (
            model.count(),
            terms.clause("13").reference(),
            terms.clause("14").reference(),
        ),
        equal_to((1, "ДС 6 п. 13", "ДС 5 п. 14")),
        "Terms do not ask the model only about amendments that code does not read",
    )


def test_does_not_ask_about_an_amendment_that_takes_effect_after_the_day() -> None:
    model = FakeModel({})
    terms = Revising(
        _package(_agreement(5, "Пункт 14 изложить: 14. Пятое", date(2025, 8, 1))),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (model.count(), terms.clause("14").reference()),
        equal_to((0, "ГП п. 14")),
        "Terms do not skip an amendment that takes effect after the day",
    )


def test_names_an_amendment_to_named_declarations_as_not_applied() -> None:
    model = FakeModel({})
    terms = Revising(
        _package(_agreement(5, "Пункт 14 изложить: 14. Пятое", scope=("120",))),
        model,
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (model.count(), terms.problems()),
        equal_to((0, ("ДС/ДС 5.docx: ДС 5 относится к декларациям 120, не применено",))),
        "Terms do not leave out an amendment to named declarations",
    )


def test_refuses_a_point_whose_change_was_thrown_out() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 14 в редакции: 14. Новое")),
        FakeModel({"itf.amendments.5": _answer(("14", "wording", "14. Придуманное"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        lambda: terms.clause("14"),
        raises(UnreadableError, "ДС 5"),
        "Terms do not refuse a point whose change was thrown out",
    )


def test_refuses_the_point_named_by_an_amendment_that_the_model_did_not_read() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 14 в новой редакции")),
        FakeModel({"itf.amendments.5": "не JSON"}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        lambda: terms.standing("14"),
        raises(UnreadableError, "ДС/ДС 5.docx"),
        "Terms do not refuse a point named by an unread amendment",
    )


def test_keeps_a_point_that_an_unread_amendment_does_not_name() -> None:
    terms = Revising(
        _package(_agreement(5, "Изложить пункт 14 в новой редакции")),
        FakeModel({"itf.amendments.5": "не JSON"}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        terms.clause("13").reference(),
        equal_to("ГП п. 13, ГП п. 13.1, ГП п. 13.2"),
        "Terms refuse a point that an unread amendment does not name",
    )


def test_refuses_every_point_when_an_unread_amendment_names_none() -> None:
    terms = Revising(
        _package(_agreement(5, "Стороны договорились о новых условиях")),
        FakeModel({"itf.amendments.5": "не JSON"}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        lambda: terms.superseded("13"),
        raises(UnreadableError),
        "Terms do not refuse a point that an unread amendment may change",
    )


def test_refuses_two_different_wordings_of_one_point_from_one_amendment() -> None:
    terms = Revising(
        _package(
            _agreement(
                5,
                "Пункт 14 Полиса принять в следующей редакции:\n«14. Одно»\n"
                "Пункт 14 Полиса принять в следующей редакции:\n«14. Другое»",
            )
        ),
        FakeModel(
            {
                "itf.amendments.5": _answer(
                    ("14", "wording", "14. Одно"), ("14", "wording", "14. Другое")
                )
            }
        ),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        lambda: terms.clause("14"),
        raises(UnreadableError, "равноправные"),
        "Terms do not refuse two wordings of a point from one amendment",
    )


def test_gives_an_excluded_point_an_empty_text_with_its_source() -> None:
    terms = Revising(
        _package(_agreement(5, "Пункт 14 Полиса исключить.")),
        FakeModel({"itf.amendments.5": _answer(("14", "exclusion", "Пункт 14 Полиса исключить"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        (terms.clause("14").text(), terms.clause("14").reference()),
        equal_to(("", "ДС 5 п. 14")),
        "Terms do not give an excluded point an empty text",
    )


def test_adds_a_subpoint_that_an_amendment_supplements_a_point_with() -> None:
    terms = Revising(
        _package(
            _agreement(
                5,
                "1.1. Дополнить пункт 13 (Условия) Полиса подпунктом 13.3. и принять его в "
                "следующей редакции:\n«По истечении указанного срока Полис продлевается.»",
            )
        ),
        FakeModel(
            {
                "itf.amendments.5": _answer(
                    ("13.3", "wording", "По истечении указанного срока Полис продлевается.")
                )
            }
        ),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        tuple(wording.source for wording in terms.standing("13")),
        equal_to(("ГП п. 13", "ГП п. 13.1", "ГП п. 13.2", "ДС 5 п. 13.3")),
        "Terms do not add a subpoint that an amendment supplements a point with",
    )


def test_adds_a_new_point_of_an_amendment() -> None:
    terms = Revising(
        _package(_agreement(5, "Дополнить Полис пунктом 15: 15. Новый пункт")),
        FakeModel({"itf.amendments.5": _answer(("15", "wording", "15. Новый пункт"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        terms.points()[-3:],
        equal_to(("14", "15", "Подписи сторон")),
        "Terms do not add a new point of an amendment",
    )


def test_gives_an_unknown_point_as_absent_without_wordings() -> None:
    terms = Revising(_package(), FakeModel({}), date(2025, 7, 1), 100_000).terms()
    assert_that(
        (terms.clause("99").text(), terms.standing("99"), terms.superseded("99")),
        equal_to(("", (), ())),
        "Terms do not give an unknown point as absent",
    )


def test_refuses_a_point_with_broken_numbering() -> None:
    terms = Revising(
        _package(policy="1. А\n2. Б\n2. В\n3. Г"), FakeModel({}), date(2025, 7, 1), 100_000
    ).terms()
    assert_that(
        lambda: terms.clause("2"),
        raises(UnreadableError, "повторяется"),
        "Terms do not refuse a point with broken numbering",
    )


def test_names_the_doubts_among_the_problems() -> None:
    terms = Revising(
        _package(policy="1. А\n2. Б\n2. В\n3. Г"), FakeModel({}), date(2025, 7, 1), 100_000
    ).terms()
    assert_that(
        "\n".join(terms.problems()),
        contains_string("повторяется"),
        "Terms do not name the doubts among the problems",
    )


def test_keeps_a_table_of_the_policy_file_inside_its_point(tmp_path: Path) -> None:
    document = Document()
    document.add_paragraph("Генеральный полис страхования грузов")
    document.add_paragraph("1. Первый пункт")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "Продолжение в таблице"
    document.add_paragraph("2. Второй пункт")
    document.save(str(tmp_path / "ГП.docx"))
    assert_that(
        Revising(Directory(tmp_path).package(), FakeModel({}), date(2025, 7, 1), 100_000)
        .terms()
        .clause("1")
        .text(),
        equal_to("1. Первый пункт\nПродолжение в таблице"),
        "Terms do not keep a table of the policy file inside its point",
    )


def test_refuses_every_point_while_a_file_of_amendments_is_unread(tmp_path: Path) -> None:
    document = Document()
    for line in ("Генеральный полис страхования грузов", "1. Первый пункт", "2. Второй пункт"):
        document.add_paragraph(line)
    document.save(str(tmp_path / "ГП.docx"))
    (tmp_path / "ДС").mkdir()
    (tmp_path / "ДС" / "ДС 1.docx").write_bytes(b"not a document")
    terms = Revising(
        Directory(tmp_path).package(), FakeModel({}), date(2025, 7, 1), 100_000
    ).terms()
    assert_that(
        tuple(_refusal(terms, point) for point in terms.points()),
        equal_to(tuple((point, True) for point in ("Преамбула", "1", "2", "Подписи сторон"))),
        "Terms do not refuse every point while a file of amendments is unread",
    )


def test_refuses_a_point_added_by_an_amendment_while_another_file_is_unread() -> None:
    added = _package(_agreement(5, "Дополнить Полис пунктом 15: 15. Новый пункт"))
    terms = Revising(
        Assembled(
            added.policy(),
            added.amendments(),
            Listed((), ()),
            Noted((), (Unopened("ДС/ДС 6.docx", "файл повреждён"),)),
        ),
        FakeModel({"itf.amendments.5": _answer(("15", "wording", "15. Новый пункт"))}),
        date(2025, 7, 1),
        100_000,
    ).terms()
    assert_that(
        lambda: terms.clause("15"),
        raises(UnreadableError, "ДС/ДС 6.docx"),
        "Terms do not refuse a point added by an amendment while another file is unread",
    )


def _refusal(terms: Terms, point: str) -> tuple[str, bool]:
    try:
        terms.clause(point)
    except UnreadableError as error:
        return (point, "ДС/ДС 1.docx" in str(error))
    return (point, False)
