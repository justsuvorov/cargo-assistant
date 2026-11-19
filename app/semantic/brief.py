import json
from typing import Final, Protocol, final

from app.domain.semantics import Question
from app.llm.messages import Message, System, User

_INSTRUCTION = """Ты помогаешь эксперту страховой компании сверять декларацию на перевозку груза
с генеральным полисом по смыслу.

Тебе дан JSON с тремя списками:
- «пункты» — пункты полиса: номер, ссылка и текст пункта;
- «правила» — правила проверки: номер, поле декларации и текст правила;
- «значения» — значения полей декларации: id, номер пункта, номер правила и само значение.
Значения могут относиться к разным полям одной декларации, например к пунктам отправления,
перегрузки и назначения одного маршрута: каждое значение решай по его пункту и его правилу.

Для каждого значения реши по тексту его пункта и его правилу:
- match — значение соответствует пункту;
- mismatch — значение явно противоречит пункту, например входит в исключения;
- review — решить уверенно нельзя: значение неполное или неоднозначное, текста пункта не
  хватает или правило велит передать значение эксперту.

Значения могут быть записаны на английском или смешанно (русский и английский, латиница,
транслитерация), а полис — на русском. Сверяй смысл значения с текстом полиса сам, без
отдельного перевода: язык записи и транслитерация не являются расхождением.

Если сомневаешься — review. Не придумывай условий, которых нет в тексте пункта и в правиле.
Даты, суммы, лимиты, номера и заполненность полей не проверяй — это делает программа.

Ответь одним JSON-объектом: в «answers» по одному элементу на каждый id из «значений»:
id, status (match, mismatch или review) и comment — комментарий для эксперта на русском
языке, не длиннее 200 символов. Если правило говорит, что написать в комментарии, следуй
ему. Для mismatch и review назови в комментарии ту часть значения, которая определила
статус."""

_CONDITIONS = """

В JSON может быть ещё список «особые_условия» — особые условия этого полиса с пометкой
источника и приоритета. Условие с приоритетом «выше» перевешивает общее при противоречии. Учитывай
их при решении так же, как текст пункта; не придумывай из них новых проверок дат, сумм и номеров."""
_NOTES = 50
_LENGTH = 1000


class Prompt(Protocol):
    """Conversation that puts one batch of questions before the model, and its version."""

    def messages(self, questions: tuple[Question, ...]) -> tuple[Message, ...]: ...

    def version(self) -> str: ...


def _point(question: Question) -> tuple[str, str]:
    return (question.clause().reference(), question.clause().text())


def _rule(question: Question) -> tuple[str, str]:
    return (question.place().field(), question.rule())


@final
class Brief:
    """Prompt that lists each clause once, each rule once with the field of its card, and
    numbers the values, each tied to its clause and rule, so the fields of a semantic pack
    share the text of a common clause; only the values, the clauses and the rules reach the
    model, no other field of the declaration and nothing about the policy holder.

    The given special conditions of the policy, each with its source and priority, follow as
    text; there are at most a fixed number of them, each cut to a fixed length.
    """

    __slots__ = ("_notes",)

    def __init__(self, notes: tuple[str, ...] = ()) -> None:
        self._notes: Final = notes

    def messages(self, questions: tuple[Question, ...]) -> tuple[Message, ...]:
        points = tuple(dict.fromkeys(_point(question) for question in questions))
        rules = tuple(dict.fromkeys(_rule(question) for question in questions))
        return (
            System(_INSTRUCTION + (_CONDITIONS if self._notes else "")),
            User(
                json.dumps(
                    {
                        "пункты": [
                            {"пункт": index, "ссылка": point[0], "текст": point[1]}
                            for index, point in enumerate(points, start=1)
                        ],
                        "правила": [
                            {"правило": index, "поле": rule[0], "текст": rule[1]}
                            for index, rule in enumerate(rules, start=1)
                        ],
                        **(
                            {"особые_условия": [note[:_LENGTH] for note in self._notes[:_NOTES]]}
                            if self._notes
                            else {}
                        ),
                        "значения": [
                            {
                                "id": index,
                                "пункт": points.index(_point(question)) + 1,
                                "правило": rules.index(_rule(question)) + 1,
                                "значение": question.value(),
                            }
                            for index, question in enumerate(questions, start=1)
                        ],
                    },
                    ensure_ascii=False,
                    indent=1,
                )
            ),
        )

    def version(self) -> str:
        return "semantic-3"
