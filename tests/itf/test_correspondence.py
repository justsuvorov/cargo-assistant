import json
import logging
import random
import uuid

from hamcrest import assert_that, contains_string, equal_to
from pydantic import BaseModel

from app.core.journal import LogJournal
from app.itf.correspondence import Correspondence
from app.itf.reference import Listing, Record, Sample
from app.llm.errors import UnavailableError
from app.llm.fake import FakeModel
from app.llm.messages import Message


class Silent:
    """Model double whose gateway never answers."""

    def answer[T: BaseModel](
        self, purpose: str, _messages: tuple[Message, ...], _schema: type[T]
    ) -> T:
        raise UnavailableError(f"шлюз не ответил на запрос {purpose}")


class Recorder:
    """Model double that keeps the data of every question and maps no term."""

    def __init__(self, questions: list[tuple[str, ...]]) -> None:
        self._questions = questions

    def answer[T: BaseModel](
        self, _purpose: str, messages: tuple[Message, ...], schema: type[T]
    ) -> T:
        self._questions.append(tuple(message.text() for message in messages))
        return schema.model_validate_json(_choices())


def _journal() -> LogJournal:
    return LogJournal(logging.getLogger("itf"))


def _reference() -> Listing:
    return Listing(
        (
            Record('Обувь "89"'),
            Record('Овощи "91"'),
            Record('Фрукты и ягоды "164"'),
            Record('Изделия «Кабельные» "34"'),
        ),
        "",
        (),
    )


def _choices(*pairs: tuple[int, tuple[str, ...]]) -> str:
    return json.dumps({"answers": [{"id": key, "codes": list(codes)} for key, codes in pairs]})


def test_fills_a_term_that_repeats_an_entry_of_the_reference() -> None:
    assert_that(
        Correspondence(_reference(), FakeModel({}), _journal(), "cargo")
        .mapping(("Обувь",))
        .value(),
        equal_to('Обувь "89"'),
        "Correspondence does not fill the entry that the term repeats",
    )


def test_maps_each_part_of_a_term_split_by_semicolons() -> None:
    assert_that(
        Correspondence(_reference(), FakeModel({"itf.cargo": _choices()}), _journal(), "cargo")
        .mapping(("Обувь; Овощи",))
        .value(),
        equal_to('Обувь "89"; Овощи "91"'),
        "Correspondence does not map the parts of a term separately",
    )


def test_fills_a_term_that_differs_from_an_entry_in_case_spaces_and_quotes() -> None:
    assert_that(
        Correspondence(_reference(), FakeModel({}), _journal(), "cargo")
        .mapping(('  изделия   "КАБЕЛЬНЫЕ"',))
        .value(),
        equal_to('Изделия «Кабельные» "34"'),
        "Correspondence does not ignore case, spaces and quotes of the term",
    )


def test_asks_the_model_nothing_when_the_code_maps_every_term() -> None:
    model = FakeModel({"itf.cargo": _choices()})
    Correspondence(_reference(), model, _journal(), "cargo").mapping(("Овощи", "обувь"))
    assert_that(
        model.count(), equal_to(0), "Correspondence does not keep the model out of mapped terms"
    )


def test_fills_the_entries_that_the_model_chooses_for_a_term() -> None:
    model = FakeModel({"itf.cargo": _choices((1, ("91", "164")))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo")
        .mapping(("Овощи, фрукты",))
        .value(),
        equal_to('Овощи "91"; Фрукты и ягоды "164"'),
        "Correspondence does not fill the entries chosen by the model",
    )


def test_writes_an_entry_once_when_several_terms_map_to_it() -> None:
    model = FakeModel({"itf.cargo": _choices((1, ("91",)))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo")
        .mapping(("Овощи", "Овощи свежие"))
        .value(),
        equal_to('Овощи "91"'),
        "Correspondence does not write a repeated entry once",
    )


def test_rejects_a_code_that_the_reference_does_not_have() -> None:
    model = FakeModel({"itf.cargo": _choices((1, ("91", str(random.randint(1000, 9999)))))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo")
        .mapping(("Овощи, кабель",))
        .state()
        .text(),
        equal_to("требует сопоставления"),
        "Correspondence accepts a code that is not in the reference",
    )


def test_names_in_the_note_every_term_left_without_an_entry() -> None:
    term = uuid.uuid4().hex
    model = FakeModel({"itf.cargo": _choices((1, ()))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo").mapping(("Обувь", term)).note(),
        contains_string(f"«{term}»"),
        "Correspondence does not name the unmapped term in the note",
    )


def test_asks_to_check_a_field_where_only_some_terms_map() -> None:
    model = FakeModel({"itf.cargo": _choices((1, ()))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo")
        .mapping(("Обувь", "Минеральная продукция"))
        .state()
        .text(),
        equal_to("требует проверки"),
        "Correspondence does not ask to check a partly mapped field",
    )


def test_leaves_the_field_empty_when_no_term_maps() -> None:
    model = FakeModel({"itf.cargo": _choices((1, ()), (2, ()))})
    assert_that(
        Correspondence(_reference(), model, _journal(), "cargo")
        .mapping(("Минеральная продукция", uuid.uuid4().hex))
        .value(),
        equal_to(""),
        "Correspondence fills a field where no term maps",
    )


def test_reports_a_field_without_terms_as_not_found() -> None:
    assert_that(
        Correspondence(_reference(), FakeModel({}), _journal(), "route").mapping(()).state().text(),
        equal_to("не найдено"),
        "Correspondence does not report a field without terms as not found",
    )


def test_asks_the_model_once_about_all_unmapped_terms() -> None:
    model = FakeModel({"itf.cargo": _choices()})
    Correspondence(_reference(), model, _journal(), "cargo").mapping(
        tuple(uuid.uuid4().hex for _ in range(random.randint(2, 40)))
    )
    assert_that(model.count(), equal_to(1), "Correspondence does not keep to one model call")


def test_shows_the_model_the_precedents_of_the_reference() -> None:
    term = uuid.uuid4().hex
    questions: list[tuple[str, ...]] = []
    Correspondence(
        Listing(_reference().entries(), "", (Sample(term, ("89",)),)),
        Recorder(questions),
        _journal(),
        "cargo",
    ).mapping((uuid.uuid4().hex,))
    assert_that(
        json.loads(questions[0][-1])["примеры"],
        equal_to([{"формулировка": term, "значения": [{"код": "89", "название": "Обувь"}]}]),
        "Correspondence does not show the model the precedents of the reference",
    )


def test_gives_the_model_the_rule_of_the_reference() -> None:
    rule = uuid.uuid4().hex
    questions: list[tuple[str, ...]] = []
    Correspondence(
        Listing(_reference().entries(), rule, ()), Recorder(questions), _journal(), "cargo"
    ).mapping((uuid.uuid4().hex,))
    assert_that(
        questions[0][0],
        contains_string(rule),
        "Correspondence does not give the model the rule of the reference",
    )


def test_leaves_the_terms_unmapped_when_the_model_does_not_answer() -> None:
    assert_that(
        Correspondence(_reference(), Silent(), _journal(), "cargo")
        .mapping(("Обувь", "Овощи, фрукты"))
        .note(),
        contains_string("модель не ответила"),
        "Correspondence does not explain that the model gave no answer",
    )
