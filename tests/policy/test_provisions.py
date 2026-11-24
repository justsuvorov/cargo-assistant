import json
import random
import uuid
from datetime import date, timedelta

from hamcrest import assert_that, empty, equal_to, has_item
from pydantic import BaseModel

from app.llm.errors import UnavailableError
from app.llm.fake import FakeModel
from app.llm.ledger import Memory, Route
from app.llm.messages import Message
from app.llm.model import Strict
from app.policy.conditions import Found
from app.policy.outcome import Result
from app.policy.provisions import Provisions
from app.policy.schema.profile import Profile, Wording
from tests.llm.stub import Scripted


class Silent:
    """Model double that is never reachable."""

    def answer[T: BaseModel](
        self, _purpose: str, _messages: tuple[Message, ...], _schema: type[T]
    ) -> T:
        raise UnavailableError("Модель в тесте недоступна")


def profile(**clauses: tuple[Wording, ...]) -> Profile:
    return Profile(
        number=f"ГП-{random.randint(1000, 9999)}",
        issued=date(2026, 1, 1) + timedelta(days=random.randint(0, 300)),
        insurer="ООО «Ромашка»",
        clauses=clauses,
    )


def client(text: str, path: str = "Особые условия/условия.docx") -> Found:
    return Found(text, f"файл клиента {path}", prevails=True)


def shared(text: str, line: int = 5) -> Found:
    return Found(text, f"общий файл условия.xlsx, лист «ГП», строка {line}", prevails=False)


def found(*items: Found) -> Result[Found]:
    return Result(items, ())


def provision(
    key: str, text: str, field: str = "", entries: tuple[str, ...] = (), condition: int = 1
) -> dict[str, object]:
    return {
        "condition": condition,
        "key": key,
        "field": field,
        "text": text,
        "entries": list(entries),
    }


def construal(*provisions: dict[str, object]) -> str:
    return json.dumps({"provisions": provisions}, ensure_ascii=False)


def test_takes_the_address_of_the_site_of_the_client_as_accepted_for_the_route() -> None:
    address = "Энская обл., г. Энск, Промплощадка N, склад 3"
    text = f"Адрес объекта страхователя: {address} — принимать как точный адрес."
    built = Provisions(
        profile(),
        found(client(text)),
        FakeModel(
            {
                "profile.conditions": construal(
                    provision("accepted", text, "departure", (address,)),
                    provision("accepted", text, "destination", (address,)),
                )
            }
        ),
    ).profile()
    assert_that(
        (
            built.clauses["accepted.departure"][0].entries,
            built.clauses["accepted.destination"][0].entries,
        ),
        equal_to(((address,), (address,))),
        "Address of the site of the client is not accepted for the points of the route",
    )


def test_takes_the_phrase_of_the_transshipment_as_a_hint() -> None:
    phrase = "Перегрузка по решению перевозчика"
    text = f"При смешанной перевозке в незаполненный пункт перегрузки вписывать: «{phrase}»."
    assert_that(
        Provisions(
            profile(),
            found(client(text)),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("transshipment_hint", text, entries=(phrase,))
                    )
                }
            ),
        )
        .profile()
        .clauses["transshipment_hint"][0]
        .text,
        equal_to(phrase),
        "Phrase of the transshipment is not taken as the text of the hint",
    )


def test_takes_references_to_the_policy_and_the_decision_of_the_carrier_as_accepted() -> None:
    text = (
        "В графе «Груз» допускается «в соответствии с п.5 ГП», в графе «Транспорт» — «в "
        "соответствии с п.8 ГП», в графе «Перегрузка» — «по решению перевозчика»."
    )
    built = Provisions(
        profile(),
        found(shared(text)),
        FakeModel(
            {
                "profile.conditions": construal(
                    provision("accepted", text, "cargo", ("в соответствии с п.5 ГП",)),
                    provision("accepted", text, "transport", ("в соответствии с п.8 ГП",)),
                    provision("accepted", text, "transshipment", ("по решению перевозчика",)),
                )
            }
        ),
    ).profile()
    assert_that(
        {key: wordings[0].entries for key, wordings in built.clauses.items()},
        equal_to(
            {
                "accepted.cargo": ("в соответствии с п.5 ГП",),
                "accepted.transport": ("в соответствии с п.8 ГП",),
                "accepted.transshipment": ("по решению перевозчика",),
            }
        ),
        "References to the policy and the decision of the carrier are not accepted by field",
    )


def test_adds_nothing_for_conditions_about_formatting_and_letters() -> None:
    before = profile()
    assert_that(
        Provisions(
            before,
            found(
                client("Декларации направлять в формате xlsx на адрес отдела не позднее 5 числа."),
                client("Шрифт таблицы — Times New Roman, 12 пт."),
            ),
            FakeModel({"profile.conditions": construal()}),
        ).profile(),
        equal_to(before),
        "Conditions about formatting, letters and deadlines do not leave the profile as it is",
    )


def test_takes_a_waiver_of_the_exact_address_from_a_memo_of_the_client() -> None:
    text = "Допускается указывать в маршруте город без точного адреса."
    assert_that(
        Provisions(
            profile(),
            found(client(text, "Прочее/Памятка клиента.docx")),
            FakeModel({"profile.conditions": construal(provision("address_waived", text))}),
        )
        .profile()
        .clauses["address_waived"][0]
        .source,
        equal_to("Особые условия: файл клиента Прочее/Памятка клиента.docx"),
        "Waiver of the exact address is not taken from a memo of the client with its file",
    )


def test_dates_a_provision_by_the_policy_and_gives_it_to_all_declarations() -> None:
    text = "Вид транспорта можно не указывать, если указан перевозчик."
    before = profile()
    wording = (
        Provisions(
            before,
            found(client(text)),
            FakeModel({"profile.conditions": construal(provision("transport_optional", text))}),
        )
        .profile()
        .clauses["transport_optional"][0]
    )
    assert_that(
        (wording.effective, wording.scope, wording.amendment, wording.point, wording.text),
        equal_to((before.issued, "all", 0, "", text)),
        "Provision is not dated by the policy or does not concern all declarations",
    )


def test_does_not_ask_the_model_without_conditions() -> None:
    model = FakeModel({"profile.conditions": construal()})
    Provisions(profile(), found(), model).profile()
    assert_that(model.count(), equal_to(0), "Model is asked although no condition was found")


def test_leaves_the_profile_as_it_is_without_conditions() -> None:
    before = profile()
    assert_that(
        Provisions(
            before, Result((), ("файл особых условий клиента не найден или пуст",)), Silent()
        ).profile(),
        equal_to(before),
        "Profile is changed although no condition was found",
    )


def test_asks_the_model_once_for_all_conditions() -> None:
    model = FakeModel({"profile.conditions": construal()})
    Provisions(
        profile(),
        found(*(client(uuid.uuid4().hex, f"{index}.txt") for index in range(30)), shared("x")),
        model,
    ).profile()
    assert_that(model.count(), equal_to(1), "Model is not asked once for all the conditions")


def test_numbers_each_file_of_conditions_as_one_text() -> None:
    backend = Scripted([construal()])
    Provisions(
        profile(),
        found(client("Первая строка"), client("Вторая строка"), shared("Строка общего файла")),
        Strict(backend, Route("vsk", "m"), Memory(), 5.0),
    ).profile()
    assert_that(
        backend.conversations[0][-1].text(),
        equal_to("Условие 1:\nПервая строка\nВторая строка\n\nУсловие 2:\nСтрока общего файла"),
        "Lines of one file are not numbered as one text of conditions",
    )


def test_keeps_the_names_of_files_out_of_the_question() -> None:
    backend = Scripted([construal()])
    Provisions(
        profile(),
        found(client("Условие", "Прочее/Памятка Ромашка.docx")),
        Strict(backend, Route("vsk", "m"), Memory(), 5.0),
    ).profile()
    assert_that(
        "Ромашка" in backend.conversations[0][-1].text(),
        equal_to(False),
        "Name of the file of conditions is not kept from the model",
    )


def test_asks_the_model_once_more_after_an_invalid_answer() -> None:
    backend = Scripted(["не JSON"])
    Provisions(
        profile(), found(client("Условие")), Strict(backend, Route("vsk", "m"), Memory(), 5.0)
    ).profile()
    assert_that(backend.calls, equal_to(2), "Model is not asked exactly once more after junk")


def test_names_conditions_not_construed_after_two_invalid_answers() -> None:
    built = Provisions(
        profile(),
        found(client("Условие")),
        Strict(Scripted(["не JSON"]), Route("vsk", "m"), Memory(), 5.0),
    ).profile()
    assert_that(
        (built.clauses, built.problems),
        equal_to(
            (
                {},
                ("Особые условия не разобраны: ответ модели дважды не прошёл проверку по схеме",),
            )
        ),
        "Two invalid answers do not leave the profile without provisions and with a problem",
    )


def test_names_conditions_not_construed_when_the_model_is_unavailable() -> None:
    assert_that(
        Provisions(profile(), found(client("Условие")), Silent()).profile().problems,
        equal_to(("Особые условия не разобраны: модель не ответила",)),
        "Unavailable model does not leave a problem about the conditions",
    )


def test_drops_an_accepted_value_that_the_condition_does_not_hold() -> None:
    text = "В графе «Груз» допускается «в соответствии с п.5 ГП»."
    assert_that(
        Provisions(
            profile(),
            found(client(text)),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("accepted", text, "cargo", ("согласно полису",))
                    )
                }
            ),
        )
        .profile()
        .clauses,
        equal_to({}),
        "Accepted value that the text of the condition does not hold is not dropped",
    )


def test_names_an_accepted_value_that_the_condition_does_not_hold() -> None:
    text = "В графе «Груз» допускается «в соответствии с п.5 ГП»."
    assert_that(
        Provisions(
            profile(),
            found(client(text, "u.txt")),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("accepted", text, "cargo", ("согласно полису",))
                    )
                }
            ),
        )
        .profile()
        .problems,
        has_item(
            "Особые условия, файл клиента u.txt: значение «согласно полису» пункта "
            "accepted.cargo не найдено в тексте условия и отброшено"
        ),
        "Accepted value that the text of the condition does not hold is not named",
    )


def test_drops_a_provision_whose_fragment_the_condition_does_not_hold() -> None:
    assert_that(
        Provisions(
            profile(),
            found(client("Декларации подавать вовремя.")),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("address_waived", "Точный адрес можно не указывать")
                    )
                }
            ),
        )
        .profile()
        .clauses,
        equal_to({}),
        "Provision whose fragment the text of the condition does not hold is not dropped",
    )


def test_drops_a_provision_that_refers_to_a_missing_condition() -> None:
    text = "Вид транспорта можно не указывать."
    assert_that(
        Provisions(
            profile(),
            found(client(text)),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("transport_optional", text, condition=2)
                    )
                }
            ),
        )
        .profile()
        .problems,
        equal_to(
            (
                "Особые условия: модель сослалась на условие 2, которого нет, пункт "
                "transport_optional отброшен",
            )
        ),
        "Provision that refers to a missing condition is not dropped with a problem",
    )


def test_drops_accepted_values_without_a_field() -> None:
    text = "Допускается «в соответствии с п.5 ГП»."
    assert_that(
        Provisions(
            profile(),
            found(client(text)),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("accepted", text, "", ("в соответствии с п.5 ГП",))
                    )
                }
            ),
        )
        .profile()
        .clauses,
        equal_to({}),
        "Accepted values without a field of the declaration are not dropped",
    )


def test_joins_accepted_values_of_one_field_from_several_files_into_one_wording() -> None:
    one, two = "в соответствии с п.5 ГП", "согласно Генеральному полису"
    first, second = f"Груз: «{one}».", f"Груз: «{two}»."
    wordings = (
        Provisions(
            profile(),
            found(client(first, "a.txt"), shared(second)),
            FakeModel(
                {
                    "profile.conditions": construal(
                        provision("accepted", first, "cargo", (one,)),
                        provision("accepted", second, "cargo", (two,), condition=2),
                    )
                }
            ),
        )
        .profile()
        .clauses["accepted.cargo"]
    )
    assert_that(
        tuple((wording.source, wording.entries) for wording in wordings),
        equal_to(
            (
                (
                    "Особые условия: файл клиента a.txt; общий файл условия.xlsx, лист «ГП», "
                    "строка 5",
                    (one, two),
                ),
            )
        ),
        "Accepted values of one field are not joined into one wording",
    )


def test_lets_the_waiver_of_the_client_prevail_over_the_shared_demand() -> None:
    waiver, demand = "Точный адрес можно не указывать.", "Точный адрес обязателен."
    built = Provisions(
        profile(),
        found(client(waiver), shared(demand)),
        FakeModel(
            {
                "profile.conditions": construal(
                    provision("address_waived", waiver),
                    provision("address_required", demand, condition=2),
                )
            }
        ),
    ).profile()
    assert_that(
        tuple(key for key in ("address_waived", "address_required") if key in built.clauses),
        equal_to(("address_waived",)),
        "Waiver of the exact address of the client does not prevail over the shared demand",
    )


def test_keeps_both_a_waiver_and_a_demand_of_equal_weight_for_the_expert() -> None:
    waiver, demand = "Точный адрес можно не указывать.", "Точный адрес обязателен."
    built = Provisions(
        profile(),
        found(client(waiver, "a.txt"), client(demand, "b.txt")),
        FakeModel(
            {
                "profile.conditions": construal(
                    provision("address_waived", waiver),
                    provision("address_required", demand, condition=2),
                )
            }
        ),
    ).profile()
    assert_that(
        (
            tuple(key for key in ("address_waived", "address_required") if key in built.clauses),
            built.problems,
        ),
        equal_to(
            (
                ("address_waived", "address_required"),
                (
                    "Особые условия и разрешают декларации без точного адреса, и запрещают их, "
                    "решает эксперт",
                ),
            )
        ),
        "Waiver and demand of equal weight are not both kept with a problem",
    )


def test_keeps_the_clauses_of_the_policy() -> None:
    term = Wording(source="ГП п. 6", effective=date(2026, 1, 1), text=uuid.uuid4().hex)
    text = "Вид транспорта можно не указывать."
    assert_that(
        Provisions(
            profile(term=(term,)),
            found(client(text)),
            FakeModel({"profile.conditions": construal(provision("transport_optional", text))}),
        )
        .profile()
        .clauses["term"],
        equal_to((term,)),
        "Clauses of the policy are not kept beside the provisions",
    )


def test_tells_the_model_to_leave_formatting_letters_and_deadlines_out() -> None:
    backend = Scripted([construal()])
    Provisions(
        profile(), found(client("Условие")), Strict(backend, Route("vsk", "m"), Memory(), 5.0)
    ).profile()
    text = backend.conversations[0][0].text()
    assert_that(
        tuple(word for word in ("оформлен", "адресат", "срок") if word in text),
        equal_to(("оформлен", "адресат", "срок")),
        "Model is not told to leave formatting, addressees and deadlines out",
    )


def test_names_the_version_of_its_prompt() -> None:
    assert_that(
        Provisions(profile(), found(), FakeModel({})).version(),
        equal_to("conditions-1"),
        "Provisions does not name the version of its prompt",
    )


def test_leaves_the_problems_of_the_profile_in_place() -> None:
    before = profile().model_copy(update={"problems": ("Файл ДС 1: модель не ответила",)})
    assert_that(
        Provisions(before, found(client("Условие")), Silent()).profile().problems,
        has_item("Файл ДС 1: модель не ответила"),
        "Problems of the profile are not kept when the conditions are construed",
    )


def test_gives_no_provisions_when_the_model_finds_none() -> None:
    assert_that(
        Provisions(
            profile(), found(client("Условие")), FakeModel({"profile.conditions": construal()})
        )
        .profile()
        .problems,
        empty(),
        "Answer without provisions does not leave the problems empty",
    )


def test_keeps_both_when_the_client_and_the_shared_file_both_waive() -> None:
    waiver, demand = "Точный адрес можно не указывать.", "Точный адрес обязателен."
    built = Provisions(
        profile(),
        found(client(waiver), shared(waiver, 7), client(demand, "b.txt")),
        FakeModel(
            {
                "profile.conditions": construal(
                    provision("address_waived", waiver),
                    provision("address_waived", waiver, condition=2),
                    provision("address_required", demand, condition=3),
                )
            }
        ),
    ).profile()
    assert_that(
        tuple(key for key in ("address_waived", "address_required") if key in built.clauses),
        equal_to(("address_waived", "address_required")),
        "Waiver backed by the client is not kept beside a demand of the client",
    )
