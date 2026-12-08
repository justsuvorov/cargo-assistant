from datetime import date

from hamcrest import assert_that, contains_string, equal_to

from app.itf.revisions import Asked, Checked, Cited, Stamp
from app.itf.schema.change import Change, Changes, Revisions
from app.llm.fake import FakeModel
from app.policy.extraction_text import Original
from app.policy.papers import Agreement, Opened


def _agreement(text: str, number: int = 5) -> Agreement:
    return Agreement(Opened(f"ДС/ДС {number}.docx", text), number, date(2025, 6, 1), ())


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


class _Found:
    """Findings of an amendment that are already known."""

    def __init__(self, *changes: Change) -> None:
        self._changes = changes

    def changes(self) -> tuple[Change, ...]:
        return self._changes

    def problems(self) -> tuple[str, ...]:
        return ()

    def doubts(self) -> tuple[tuple[str, str], ...]:
        return ()


def test_asked_gives_the_changes_that_the_model_found() -> None:
    amendment = _agreement("Изложить пункт 13 в редакции: 13. Новый текст")
    assert_that(
        Asked(
            FakeModel({"itf.amendments.5": _answer(("13", "wording", "13. Новый текст"))}),
            (amendment,),
            ("13",),
        )
        .findings()[0][1]
        .changes(),
        equal_to((Change(point="13", action="wording", text="13. Новый текст"),)),
        "Asked does not give the changes that the model found",
    )


def test_asked_doubts_the_points_that_an_unread_amendment_names() -> None:
    findings = Asked(
        FakeModel({"itf.amendments.5": "не JSON"}),
        (_agreement("Изложить пункт 13.2 в новой редакции"),),
        ("12", "13", "13.2", "14"),
    ).findings()[0][1]
    assert_that(
        tuple(point for point, _ in findings.doubts()),
        equal_to(("13",)),
        "Asked does not doubt the points that an unread amendment names",
    )


def test_asked_doubts_every_point_when_an_unread_amendment_names_none() -> None:
    findings = Asked(
        FakeModel({"itf.amendments.5": "не JSON"}),
        (_agreement("Стороны договорились о новых условиях"),),
        ("1", "2", "2.1"),
    ).findings()[0][1]
    assert_that(
        tuple(point for point, _ in findings.doubts()),
        equal_to(("1", "2")),
        "Asked does not doubt every point when an unread amendment names none",
    )


def test_asked_names_the_amendment_that_the_model_did_not_read() -> None:
    findings = Asked(
        FakeModel({"itf.amendments.5": "не JSON"}), (_agreement("Текст"),), ("1",)
    ).findings()[0][1]
    assert_that(
        "\n".join(findings.problems()),
        contains_string("ДС/ДС 5.docx"),
        "Asked does not name the amendment that the model did not read",
    )


def test_asked_leaves_unread_an_amendment_that_the_answer_skips() -> None:
    findings = Asked(
        FakeModel({"itf.amendments.5+6": _answer(("13", "wording", "13. Новый текст"))}),
        (_agreement("Изложить пункт 13", 5), _agreement("Изложить пункт 14", 6)),
        ("13", "14"),
    ).findings()[1][1]
    assert_that(
        "\n".join(findings.problems()),
        contains_string("ДС/ДС 6.docx"),
        "Asked does not leave unread an amendment that the answer skips",
    )


def test_cited_drops_a_change_of_a_point_that_the_amendment_does_not_name() -> None:
    findings = Cited(
        _Found(Change(point="14", action="wording", text="13. Новый текст")),
        Original("Изложить пункт 13 в редакции: 13. Новый текст"),
        "ДС 5",
    )
    assert_that(
        (findings.changes(), findings.problems()[0]),
        equal_to(((), "ДС 5: документ не называет пункт 14, правка отброшена")),
        "Cited keeps a change of a point that the amendment does not name",
    )


def test_cited_doubts_a_point_whose_change_it_drops() -> None:
    findings = Cited(
        _Found(Change(point="2.1", action="wording", text="2.1. Новый текст")),
        Original("Пункт № 2.1 ГП изложить в новой редакции: «2.1. Новый текст»"),
        "ДС 5",
    )
    assert_that(
        tuple(point for point, _ in findings.doubts()),
        equal_to(("2",)),
        "Cited does not leave to a person a point whose change it drops",
    )


def test_checked_drops_a_wording_that_the_amendment_does_not_hold_and_doubts_its_point() -> None:
    text = "Изложить пункт 13.1 в редакции: 13.1. Новый текст"
    findings = Checked(
        _Found(Change(point="13.1", action="wording", text="13.1. Придуманный текст")),
        text,
        "ДС 5",
    )
    assert_that(
        (findings.changes(), tuple(point for point, _ in findings.doubts())),
        equal_to(((), ("13",))),
        "Checked keeps a wording that the amendment does not hold",
    )


def test_checked_keeps_a_wording_written_in_the_amendment_with_other_quotes() -> None:
    change = Change(
        point="14",
        action="wording",
        text='Безусловная франшиза 1,5 % при перевозках груза "Светильники".',
    )
    findings = Checked(
        _Found(change),
        "Пункт 14 (Безусловная франшиза) Полиса принять в следующей редакции:\n"
        "«Безусловная франшиза 1,5 % при перевозках груза «Светильники».».",
        "ДС 5",
    )
    assert_that(
        findings.changes(),
        equal_to((change,)),
        "Checked does not keep a wording that the amendment holds with other quotes",
    )


def test_checked_drops_and_names_a_wording_that_stands_under_another_point() -> None:
    findings = Checked(
        _Found(Change(point="13", action="wording", text="незамедлительно заявить Страховщику.")),
        "Пункт 13 (Ставка страховой премии) Полиса принять в следующей редакции:\n"
        "«По настоящему Полису ставка страховой премии устанавливается в размере 0,036% от "
        "страховой суммы.».\n"
        "Подпункт 19.1.1. (Порядок уведомления о страховом случае. Порядок и условия "
        "осуществления страховой выплаты) Полиса принять в следующей редакции:\n"
        "«незамедлительно заявить Страховщику.».",
        "ДС 5",
    )
    assert_that(
        (findings.changes(), findings.problems()),
        equal_to(
            (
                (),
                (
                    "ДС 5: текст новой редакции пункта 13 есть в документе, но не подтверждает "
                    "редакцию этого пункта, правка отброшена",
                ),
            )
        ),
        "Checked does not drop and name a wording that stands under another point",
    )


def test_checked_drops_a_wording_that_its_directive_does_not_give_whole_to_the_point() -> None:
    rates = (
        "Пункт 13 (Ставка страховой премии) Полиса принять в следующей редакции:\n"
        "«13.1. При перевозках по маршрутам:\n- 0,01% от страховой суммы;\n"
        "а для иных маршрутов:\n- 0,036% от страховой суммы.\n"
        "13.2. При перевозках, где Выгодоприобретателем выступают: ООО «Икс» ИНН 0000000000 - "
        "устанавливается тариф 0,025% от страховой суммы.»"
    )
    cases = (
        (
            Change(
                point="5",
                action="wording",
                text="Объектом страхования являются имущественные интересы Страхователя.",
            ),
            "1.1. Пункт 5 (Объект страхования) Полиса принять в следующей редакции:\n"
            "«Объектом страхования являются имущественные интересы Страхователя.\n"
            "Категория № 2: картофель семенной.»",
        ),
        (
            Change(point="13.1", action="wording", text="13.1. При перевозках по маршрутам:"),
            rates,
        ),
        (
            Change(
                point="13",
                action="wording",
                text="13.1. При перевозках по маршрутам:\n- 0,01% от страховой суммы;\n"
                "а для иных маршрутов:\n- 0,036% от страховой суммы.",
            ),
            rates,
        ),
        (
            Change(
                point="6",
                action="wording",
                text="По истечении указанного срока Полис автоматически продлевается.",
            ),
            "1.1. Дополнить пункт 6 (Срок действия Полиса) Полиса подпунктом 6.3. и принять "
            "его в следующей редакции:\n"
            "«По истечении указанного срока Полис автоматически продлевается.»",
        ),
    )
    assert_that(
        tuple(Checked(_Found(change), text, "ДС 5").changes() for change, text in cases),
        equal_to(((), (), (), ())),
        "Checked does not drop a wording that its directive does not give whole to the point",
    )


def test_checked_drops_a_wording_cut_at_a_closing_mark_of_a_quotation_inside_it() -> None:
    findings = Checked(
        _Found(
            Change(
                point="13.1",
                action="wording",
                text="При перевозках, где Выгодоприобретателями выступают иные лица чем: ООО «Икс",
            )
        ),
        "Подпункт 13.1 (Ставка страховой премии) Полиса принять в следующей редакции:\n"
        "«При перевозках, где Выгодоприобретателями выступают иные лица чем: ООО «Икс» ИНН "
        "0000000000; АО «Игрек» ИНН 0000000001, ставка устанавливается в размере:\n"
        "-  0,01% от страховой суммы;\n"
        "- 0,041% от страховой суммы для грузов, требующих температурного режима».",
        "ДС 5",
    )
    assert_that(
        findings.changes(),
        equal_to(()),
        "Checked does not drop a wording cut at a closing mark of a quotation inside it",
    )


def test_checked_drops_a_wording_of_a_point_that_a_line_inside_a_quotation_starts_with() -> None:
    findings = Checked(
        _Found(
            Change(
                point="12.5",
                action="wording",
                text="12.5. Полиса, Страхователь обязан направить Страховщику Декларацию за 3 "
                "(три) рабочих дня до начала перевозки.",
            )
        ),
        "1.3. Подпункт 15.1. (Порядок заявления грузов на страхование) Полиса принять в "
        "следующей редакции:\n"
        "«В целях распространения действия Полиса Страхователь направляет Страховщику "
        "Декларацию об отгрузке; если страховая сумма превышает максимальную, указанную в п.\n"
        "12.5. Полиса, Страхователь обязан направить Страховщику Декларацию за 3 (три) рабочих "
        "дня до начала перевозки.»",
        "ДС 10",
    )
    assert_that(
        findings.changes(),
        equal_to(()),
        "Checked does not drop a wording of a point that a line inside a quotation starts with",
    )


def test_checked_keeps_a_wording_that_its_directive_gives_the_point() -> None:
    unclosed = (
        "Пункт 5 (Объект страхования) Полиса принять в следующей редакции:\n"
        "«Объектом страхования являются интересы Страхователя.\n"
        "Груз, бывший в употреблении – исправный и работоспособный.\n"
        "Пункт 14 (Безусловная франшиза) Полиса принять в следующей редакции:\n"
        "«Безусловная франшиза 0,5 % от страховой суммы.»."
    )
    rates = (
        "Пункт 13 (Ставка страховой премии) Полиса принять в следующей редакции:\n"
        "«13.1. При перевозках по маршрутам:\n- 0,01% от страховой суммы;\n"
        "а для иных маршрутов:\n- 0,036% от страховой суммы.\n"
        "13.2. При перевозках, где Выгодоприобретателем выступают: ООО «Икс» ИНН 0000000000 - "
        "устанавливается тариф 0,025% от страховой суммы.»"
    )
    cases = (
        (
            Change(
                point="5",
                action="wording",
                text="Объектом страхования являются имущественные интересы Страхователя.\n"
                "Категория № 2: картофель семенной.",
            ),
            "1.1. Пункт 5 (Объект страхования) Полиса принять в следующей редакции:\n"
            "«Объектом страхования являются имущественные интересы Страхователя.\n"
            "Категория № 2: картофель семенной.»\n"
            "Остальные условия Полиса остаются без изменений.",
        ),
        (
            Change(
                point="5",
                action="wording",
                text="Объектом страхования являются интересы Страхователя.\n"
                "Категория 1: кислота соляная.\nГруз бывший в употреблении",
            ),
            "В рамках Генерального полиса от 20.08.2025 г., для перевозки по декларации № 83 "
            "об отгрузке:\n"
            "Пункт 5 (Объект страхования) Полиса принять в следующей редакции:\n"
            "«Объектом страхования являются интересы Страхователя.\n"
            "Категория 1: кислота соляная.\nГруз бывший в употреблении».",
        ),
        (
            Change(
                point="19.1.1",
                action="wording",
                text="незамедлительно, но не позднее одних суток, заявить Страховщику (далее – "
                "«событие»).\nПри необходимости Страхователь может обратиться по телефону: "
                "+7 (495) 000-00-00.",
            ),
            "Подпункт 19.1.1. (Порядок уведомления о страховом случае. Порядок и условия "
            "осуществления страховой выплаты) Полиса принять в следующей редакции:\n"
            "«незамедлительно, но не позднее одних суток, заявить Страховщику (далее – "
            "«событие»).\nПри необходимости Страхователь может обратиться по телефону: "
            "+7 (495) 000-00-00.».",
        ),
        (
            Change(
                point="13.1",
                action="wording",
                text="13.1. При перевозках по маршрутам:\n- 0,01% от страховой суммы;\n"
                "а для иных маршрутов:\n- 0,036% от страховой суммы.",
            ),
            rates,
        ),
        (
            Change(
                point="13.2",
                action="wording",
                text="13.2. При перевозках, где Выгодоприобретателем выступают: ООО «Икс» ИНН "
                "0000000000 - устанавливается тариф 0,025% от страховой суммы.",
            ),
            rates,
        ),
        (
            Change(
                point="6.3",
                action="wording",
                text="По истечении указанного срока Полис автоматически продлевается.",
            ),
            "1.1. Дополнить пункт 6 (Срок действия Полиса) Полиса подпунктом 6.3. и принять "
            "его в следующей редакции:\n"
            "«По истечении указанного срока Полис автоматически продлевается.»",
        ),
        (
            Change(
                point="21.1",
                action="wording",
                text="21.1. К Страховщику переходит право требования. Страховщик не предъявляет "
                "требований к ООО «Икс».",
            ),
            "Подпункт 21.1. (Право требования (суброгация) Полиса принять в следующей "
            "редакции:\n"
            "«21.1. К Страховщику переходит право требования. Страховщик не предъявляет "
            "требований к ООО «Икс».»",
        ),
        (
            Change(
                point="5",
                action="wording",
                text="Объектом страхования являются интересы Страхователя.\n"
                "Груз, бывший в употреблении – исправный и работоспособный.",
            ),
            unclosed,
        ),
        (
            Change(
                point="14",
                action="wording",
                text="Безусловная франшиза 0,5 % от страховой суммы.",
            ),
            unclosed,
        ),
    )
    assert_that(
        tuple(Checked(_Found(change), text, "ДС 5").changes() for change, text in cases),
        equal_to(tuple((change,) for change, _ in cases)),
        "Checked does not keep a wording that its directive gives the point",
    )


def test_checked_drops_an_exclusion_without_its_ground_in_the_amendment() -> None:
    findings = Checked(
        _Found(Change(point="7", action="exclusion", text="Пункт 7 упомянут")),
        "Пункт 7 упомянут",
        "ДС 5",
    )
    assert_that(
        (findings.changes(), tuple(point for point, _ in findings.doubts())),
        equal_to(((), ("7",))),
        "Checked keeps an exclusion whose sentence does not exclude the point",
    )


def test_checked_drops_an_exclusion_whose_sentence_denies_or_bans_it() -> None:
    sentences = (
        ("Пункт 7 не исключается", "Пункт 7 не исключается."),
        ("Исключить пункт 7", "Исключить пункт 7 не допускается."),
        ("Запрещается исключать пункт 7", "Запрещается исключать пункт 7."),
        (
            "исключать пункт 7 Полиса",
            "Не допускается, в том числе по соглашению сторон, исключать пункт 7 Полиса.",
        ),
        ("Пункт 7 исключить", "Пункт 7 исключить, поскольку он не применяется."),
    )
    assert_that(
        tuple(
            Checked(
                _Found(Change(point="7", action="exclusion", text=quote)), sentence, "ДС 5"
            ).changes()
            for quote, sentence in sentences
        ),
        equal_to(((), (), (), (), ())),
        "Checked does not drop an exclusion whose sentence denies or bans it",
    )


def test_checked_drops_an_exclusion_whose_sentence_names_another_point() -> None:
    sentences = (
        ("Пункт 7 изменить, а пункт 8 исключить", "Пункт 7 изменить, а пункт 8 исключить."),
        (
            "Пункт 7 сохранить, а пункт № 8 исключить",
            "Пункт 7 сохранить, а пункт № 8 исключить.",
        ),
        ("Пункт 7 сохранить, а 8 исключить", "Пункт 7 сохранить, а 8 исключить."),
        ("Пункты 7 и 8 исключить", "Пункты 7 и 8 исключить."),
        ("Исключить пункт 7 Полиса", "Стороны сохраняют пункт 8. Исключить пункт 7 Полиса."),
        (
            "8. Исключить, а пункт 7 сохранить",
            "Стороны согласовали изменения (нумерация соответствует пунктам Полиса):\n"
            "8. Исключить, а пункт 7 сохранить.",
        ),
        (
            "8. Пункт Полиса исключить, а пункт 7 сохранить",
            "Стороны согласовали изменения (нумерация соответствует пунктам Полиса):\n"
            "8. Пункт Полиса исключить, а пункт 7 сохранить.",
        ),
    )
    assert_that(
        tuple(
            Checked(
                _Found(Change(point="7", action="exclusion", text=quote)), sentence, "ДС 5"
            ).changes()
            for quote, sentence in sentences
        ),
        equal_to(((), (), (), (), (), (), ())),
        "Checked does not drop an exclusion whose sentence names another point",
    )


def test_checked_drops_an_exclusion_whose_quote_does_not_exclude() -> None:
    findings = Checked(
        _Found(Change(point="7", action="exclusion", text="Пункт 7 не изменяется")),
        "Пункт 7 не изменяется, а пункт 8 исключается.",
        "ДС 5",
    )
    assert_that(
        findings.changes(),
        equal_to(()),
        "Checked does not drop an exclusion whose quote does not exclude the point",
    )


def test_checked_names_a_quoted_exclusion_that_its_sentence_does_not_confirm() -> None:
    findings = Checked(
        _Found(Change(point="7", action="exclusion", text="Пункт 7 не исключается")),
        "Пункт 7 не исключается.",
        "ДС 5",
    )
    assert_that(
        findings.problems(),
        equal_to(
            (
                "ДС 5: цитата исключения пункта 7 есть в документе, но не подтверждает "
                "исключение, правка отброшена",
            )
        ),
        "Checked does not name a quoted exclusion that its sentence does not confirm",
    )


def test_checked_keeps_an_exclusion_of_a_point_named_by_its_abbreviation() -> None:
    change = Change(point="7", action="exclusion", text="Исключить п. 7 Полиса")
    findings = Checked(_Found(change), "Исключить п. 7 Полиса.", "ДС 5")
    assert_that(
        findings.changes(),
        equal_to((change,)),
        "Checked does not keep an exclusion of a point named by its abbreviation",
    )


def test_checked_keeps_an_exclusion_whose_sentence_excludes_the_point() -> None:
    change = Change(point="7", action="exclusion", text="Пункт 7 Полиса исключить")
    findings = Checked(_Found(change), "Пункт 7 Полиса исключить.", "ДС 5")
    assert_that(
        findings.changes(),
        equal_to((change,)),
        "Checked does not keep an exclusion whose sentence excludes the point",
    )


def test_checked_names_an_exclusion_from_a_numbered_item_of_the_amendment() -> None:
    sentences = (
        ("Пункт 7 Полиса исключить", "1. Пункт 7 Полиса исключить."),
        ("Исключить пункт 7 Полиса", "1. Исключить пункт 7 Полиса."),
    )
    assert_that(
        tuple(
            Checked(
                _Found(Change(point="7", action="exclusion", text=quote)), sentence, "ДС 5"
            ).problems()
            for quote, sentence in sentences
        ),
        equal_to(
            (
                (
                    "ДС 5: цитата исключения пункта 7 есть в документе, но не подтверждает "
                    "исключение, правка отброшена",
                ),
            )
            * 2
        ),
        "Checked does not name an exclusion from a numbered item of the amendment",
    )


def test_checked_hands_a_partial_change_to_the_expert() -> None:
    findings = Checked(
        _Found(Change(point="13.1", action="partial", text="исключить слова «и Икс»")),
        "В пункте 13.1 исключить слова «и Икс»",
        "ДС 5",
    )
    assert_that(
        (findings.changes(), findings.doubts()),
        equal_to(
            (
                (),
                (("13", "ДС 5 меняет часть пункта 13.1, редакцию пункта собирает специалист"),),
            )
        ),
        "Checked does not hand a partial change to the expert",
    )


def test_stamp_gives_a_wording_with_the_requisites_of_the_amendment() -> None:
    wording = Stamp(_agreement("Текст", 5)).wordings(
        (Change(point="13.2", action="wording", text="13.2. Текст"),)
    )[0]
    assert_that(
        (wording[0], wording[1].source, wording[1].amendment, wording[1].effective),
        equal_to(("13", "ДС 5 п. 13.2", 5, date(2025, 6, 1))),
        "Stamp does not give a wording with the requisites of the amendment",
    )


def test_stamp_gives_an_excluded_point_an_empty_wording() -> None:
    assert_that(
        Stamp(_agreement("Текст"))
        .wordings((Change(point="7", action="exclusion", text="Пункт 7 исключить"),))[0][1]
        .text,
        equal_to(""),
        "Stamp does not give an excluded point an empty wording",
    )
