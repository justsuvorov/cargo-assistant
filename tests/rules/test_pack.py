import random
import uuid

from hamcrest import assert_that, equal_to

from app.domain.status import Match
from app.rules.pack import Column, Gathered, Share
from app.rules.probe import Constant, Emptied, Grounded
from app.rules.semantic import Asking, Plain
from app.rules.wording import Comments
from tests.rules.fakes import Oracle, Paper, Profile, Text


def _pack(oracle: Oracle, rule: str = "") -> Gathered:
    return Gathered(
        tuple(
            Column(
                key,
                Grounded("territory", Asking((), Plain(rule or f"правило {key}"))),
                Comments({}),
            )
            for key in ("departure", "destination")
        ),
        oracle,
    )


def _paper(count: int) -> Paper:
    return Paper(
        "31",
        "psg",
        tuple(
            {
                "departure": (random.choice(("г. Первый", "г. Второй")),),
                "destination": (uuid.uuid4().hex,),
            }
            for _ in range(count)
        ),
    )


def _policy() -> Profile:
    return Profile({"territory": Text("ГП п. 9", "РФ")})


def test_cards_of_a_pack_ask_the_judge_one_batch_for_a_declaration() -> None:
    oracle = Oracle(Match())
    pack = _pack(oracle)
    paper = _paper(random.randint(2, 40))
    policy = _policy()
    for key in ("departure", "destination"):
        Share(key, pack).verdicts(paper, policy)
    assert_that(
        (len(oracle.batches), sorted({q.place().field() for q in oracle.batches[0]})),
        equal_to((1, ["departure", "destination"])),
        "Gathered does not ask the fields of all cards of a pack in one batch",
    )


def test_each_card_of_a_pack_gets_only_its_own_field() -> None:
    pack = _pack(Oracle(Match()))
    paper = _paper(random.randint(1, 9))
    assert_that(
        {
            verdict.place().field()
            for verdict in Share("destination", pack).verdicts(paper, _policy())
        },
        equal_to({"destination"}),
        "Share does not keep only the verdicts of its own field",
    )


def test_pack_asks_again_for_another_declaration() -> None:
    oracle = Oracle(Match())
    pack = _pack(oracle)
    policy = _policy()
    for paper in (_paper(2), _paper(3)):
        Share("departure", pack).verdicts(paper, policy)
        Share("destination", pack).verdicts(paper, policy)
    assert_that(
        len(oracle.batches),
        equal_to(2),
        "Gathered does not ask the judge once for each declaration",
    )


def test_same_value_in_two_fields_keeps_the_code_of_its_own_field() -> None:
    value = uuid.uuid4().hex
    pack = _pack(Oracle(Match()), "одно правило")
    paper = Paper("32", "vertical", ({"departure": (value,), "destination": (value,)},))
    assert_that(
        tuple(
            verdict.reason().code()
            for key in ("departure", "destination")
            for verdict in Share(key, pack).verdicts(paper, _policy())
        ),
        equal_to(("departure.judged", "destination.judged")),
        "Gathered does not keep the code of its own field for the same value in two fields",
    )


def test_pack_words_each_field_by_its_own_card() -> None:
    pack = Gathered(
        tuple(
            Column(
                key,
                Emptied(
                    (),
                    Constant(Match(), "empty"),
                    Grounded("territory", Asking((), Plain("правило"))),
                ),
                Comments({"match": f"пусто {key}"}),
            )
            for key in ("departure", "destination")
        ),
        Oracle(Match()),
    )
    paper = Paper("33", "vertical", ({"departure": ("г. Первый",)},))
    assert_that(
        tuple(
            verdict.remark().comment()
            for verdict in Share("destination", pack).verdicts(paper, _policy())
        ),
        equal_to(("пусто destination",)),
        "Gathered does not word a field by the comments of its own card",
    )
