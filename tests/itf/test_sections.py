from hamcrest import assert_that, contains_string, equal_to, has_item, has_length

from app.itf.sections import Sections
from app.policy.papers import Opened


def _texts(text: str) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (key, wording.point, wording.text)
        for key, wording in Sections(Opened("ГП.docx", text)).survey().wordings()
    )


def test_takes_the_text_before_the_first_point_as_the_preamble() -> None:
    assert_that(
        _texts("Генеральный полис\nг. Москва\n1. Страхователь: Икс")[0],
        equal_to(("Преамбула", "", "Генеральный полис\nг. Москва")),
        "Sections do not take the text before point 1 as the preamble",
    )


def test_keeps_the_continuation_of_a_point_in_that_point() -> None:
    assert_that(
        _texts("Полис\n1. Первый пункт\n2. Второй пункт\nПродолжение")[2],
        equal_to(("2", "2", "2. Второй пункт\nПродолжение")),
        "Sections do not keep the continuation of a point in that point",
    )


def test_gives_each_subpoint_a_wording_of_its_own_under_its_point() -> None:
    assert_that(
        _texts("1. Срок: 1.1. Начало\n1.2. Окончание\n1.2.1. уточнение")[1:-1],
        equal_to(
            (
                ("1", "1", "1. Срок:"),
                ("1", "1.1", "1.1. Начало"),
                ("1", "1.2", "1.2. Окончание"),
                ("1", "1.2.1", "1.2.1. уточнение"),
            )
        ),
        "Sections do not give each subpoint a wording of its own",
    )


def test_keeps_a_list_numbered_from_one_inside_its_point() -> None:
    assert_that(
        tuple(key for key, _, _ in _texts("1. А\n2. Перечень:\n1. Первое\n2. Второе\n3. Б")),
        equal_to(("Преамбула", "1", "2", "3", "Подписи сторон")),
        "Sections do not keep the items of a list inside its point",
    )


def test_keeps_a_list_item_that_could_be_the_next_point_when_that_point_comes_later() -> None:
    assert_that(
        _texts("1. А\n2. Перечень:\n1. Первое\n2. Второе\n3. Третье\n3. Б")[2],
        equal_to(("2", "2", "2. Перечень:\n1. Первое\n2. Второе\n3. Третье")),
        "Sections do not keep a list item that only looks like the next point",
    )


def test_starts_the_signatures_at_the_line_of_the_parties() -> None:
    assert_that(
        _texts("1. А\n2. Б\nСтраховщик Страхователь\nПредставитель")[-1],
        equal_to(("Подписи сторон", "", "Страховщик Страхователь\nПредставитель")),
        "Sections do not start the signatures at the line of the parties",
    )


def test_doubts_a_point_whose_number_repeats() -> None:
    assert_that(
        Sections(Opened("ГП.docx", "1. А\n2. Б\n2. В\n3. Г")).survey().doubts(),
        equal_to((("2", "ГП.docx: номер пункта 2 повторяется, пункт 2 читает специалист"),)),
        "Sections do not doubt a point whose number repeats",
    )


def test_doubts_both_points_around_a_skipped_number() -> None:
    doubts = Sections(Opened("ГП.docx", "1. А\n2. Б\n4. Г\n5. Д")).survey().doubts()
    assert_that(
        tuple(point for point, _ in doubts),
        equal_to(("2", "4")),
        "Sections do not doubt both points around a skipped number",
    )


def test_names_the_skipped_number_in_the_doubt() -> None:
    assert_that(
        Sections(Opened("ГП.docx", "1. А\n2. Б\n4. Г")).survey().doubts()[0][1],
        contains_string("после пункта 2 идёт пункт 4"),
        "Sections do not name the skipped number in the doubt",
    )


def test_doubts_the_preamble_of_a_policy_without_points() -> None:
    assert_that(
        tuple(
            point for point, _ in Sections(Opened("ГП.docx", "Полис без пунктов")).survey().doubts()
        ),
        has_item("Преамбула"),
        "Sections do not doubt a policy that has no point 1",
    )


def test_takes_no_sum_at_the_start_of_a_line_for_a_point() -> None:
    assert_that(
        _texts("1. Лимит:\n5 000 000 рублей\n2. Б"),
        has_length(4),
        "Sections do not leave a sum at the start of a line inside its point",
    )
