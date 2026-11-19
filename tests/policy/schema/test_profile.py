import json
import random
import uuid
from datetime import date

from hamcrest import assert_that, equal_to, raises
from pydantic import ValidationError

from app.policy.schema.profile import Profile, Wording


def test_wording_concerns_every_declaration_by_default() -> None:
    assert_that(
        Wording(source=uuid.uuid4().hex, effective=date(2026, 1, random.randint(1, 28))).scope,
        equal_to("all"),
        "Wording does not concern every declaration by default",
    )


def test_wording_keeps_the_declarations_of_its_scope() -> None:
    number = str(random.randint(1, 999))
    assert_that(
        Wording.model_validate(
            {"source": "ДС 1", "effective": "2026-01-01", "scope": [number]}
        ).scope,
        equal_to((number,)),
        "Wording does not keep the declarations of its scope",
    )


def test_wording_stands_for_the_whole_clause_by_default() -> None:
    assert_that(
        Wording(source=uuid.uuid4().hex, effective=date(2026, 1, random.randint(1, 28))).point,
        equal_to(""),
        "Wording does not stand for the whole clause by default",
    )


def test_profile_rejects_an_unknown_field() -> None:
    body = {
        "number": uuid.uuid4().hex,
        "issued": "2026-01-01",
        "insurer": uuid.uuid4().hex,
        "clauses": {},
        "extra": True,
    }
    assert_that(
        lambda: Profile.model_validate(body),
        raises(ValidationError),
        "Profile does not reject an unknown field",
    )


def test_profile_saved_with_the_term_extension_is_still_read() -> None:
    stored = json.dumps(
        {
            "number": "0000X",
            "issued": "2026-01-15",
            "insurer": "ООО Страхователь",
            "clauses": {
                "term": [{"source": "ГП п. 6", "effective": "2026-01-15"}],
                "term_extension": [
                    {
                        "source": "ГП п. 6.2",
                        "effective": "2026-01-15",
                        "text": "до окончания ответственности",
                    }
                ],
            },
        }
    )
    assert_that(
        sorted(Profile.model_validate_json(stored).clauses),
        equal_to(["term", "term_extension"]),
        "Profile saved with the term extension clause is not read",
    )
