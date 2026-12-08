import random
import uuid

from hamcrest import assert_that, equal_to, raises
from pydantic import ValidationError

from app.itf.schema.change import Change, Changes, Revisions


def test_removes_the_point_after_the_number_of_a_point() -> None:
    assert_that(
        Change.model_validate({"point": "13.1.", "action": "wording", "text": ""}).point,
        equal_to("13.1"),
        "Change does not remove the point after the number of a point",
    )


def test_rejects_a_point_written_with_words() -> None:
    body = {"point": f"п. {random.randint(1, 20)}", "action": "wording", "text": ""}
    assert_that(
        lambda: Change.model_validate(body),
        raises(ValidationError),
        "Change does not reject a point written with words",
    )


def test_rejects_an_action_outside_the_list() -> None:
    body = {"point": "13", "action": uuid.uuid4().hex, "text": ""}
    assert_that(
        lambda: Change.model_validate(body),
        raises(ValidationError),
        "Change does not reject an action outside the list",
    )


def test_rejects_a_field_of_the_answer_outside_the_list() -> None:
    body = {"id": 1, "changes": [], uuid.uuid4().hex: ""}
    assert_that(
        lambda: Changes.model_validate(body),
        raises(ValidationError),
        "Changes do not reject a field of the answer outside the list",
    )


def test_rejects_an_entry_into_force_from_the_model() -> None:
    body = {
        "id": 1,
        "changes": [
            {"point": "13", "action": "wording", "text": "", "effective": "2026-01-01"},
        ],
    }
    assert_that(
        lambda: Changes.model_validate(body),
        raises(ValidationError),
        "Changes do not reject an entry into force from the model",
    )


def test_rejects_two_answers_about_one_amendment() -> None:
    number = random.randint(1, 20)
    body = {"amendments": [{"id": number, "changes": []}, {"id": number, "changes": []}]}
    assert_that(
        lambda: Revisions.model_validate(body),
        raises(ValidationError),
        "Revisions do not reject two answers about one amendment",
    )


def test_rejects_an_amendment_named_with_a_truth_value() -> None:
    body = {"amendments": [{"id": True, "changes": []}]}
    assert_that(
        lambda: Revisions.model_validate(body),
        raises(ValidationError),
        "Revisions do not reject an amendment named with a truth value",
    )
