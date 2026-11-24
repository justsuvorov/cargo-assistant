from collections.abc import Callable, Mapping
from decimal import Decimal
from functools import reduce
from pathlib import Path
from string import Formatter
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from pydantic import Field as Attribute

from app.declarations.sums import Phrased
from app.domain.card import Card
from app.domain.semantics import Semantics
from app.domain.status import Match, Mismatch, Review, Status
from app.rules.card import Ruled
from app.rules.ceiling import Ceiling
from app.rules.errors import CardError
from app.rules.exact import Exact
from app.rules.filled import Parts, Party
from app.rules.fork import Condition, Flag, Fork, Mixed, Required
from app.rules.fuzzy import Fuzzy
from app.rules.modes import Conveyance, Modes
from app.rules.pack import Column, Lane, Share
from app.rules.premium import Premium, Within
from app.rules.probe import (
    Accepted,
    Constant,
    Doubted,
    Emptied,
    Excused,
    Grounded,
    Marked,
    Measure,
    Probe,
)
from app.rules.rows import Check
from app.rules.semantic import Asking, Chosen, Plain, Rule
from app.rules.window import Ordered, Window
from app.rules.wording import PLACEHOLDERS, Comments

type _Check = Literal[
    "exact", "fuzzy", "date_range", "lte_limit", "filled", "in_list", "conditional", "semantic"
]
type _Status = Literal["match", "mismatch", "review"]
type _Case = Literal["foreign", "fused", "latin", "unformed"]

_STATUSES: Mapping[str, Status] = {"match": Match(), "mismatch": Mismatch(), "review": Review()}
_GROUNDED = frozenset({"exact", "fuzzy", "date_range", "lte_limit", "in_list", "semantic"})
_BRANCHES = frozenset({*_GROUNDED, "filled", *_STATUSES})
_FORMS = frozenset({"vertical", "psg"})
_MIXED = ".mixed"
_CASES = frozenset({"foreign", "fused", "latin", "unformed"})
_BINDINGS = (
    "policy_missing",
    "policy_unreadable",
    "policy_unknown",
    "policy_ambiguous",
    "policy_profile",
)


class Form(BaseModel):
    """Place of a card in the result of one declaration form: row order and field title."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    order: int
    title: str


class Excuse(BaseModel):
    """Clause of the special conditions that gives an empty field another status, with the
    outcome name for its reason code and comment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    clause: str
    status: _Status
    outcome: str


class Precision(BaseModel):
    """Part of a semantic rule that depends on a requirement of the profile: the clause that
    demands it, the clause that waives the demand, the clause that orders it regardless, and
    the texts added to the rule when the requirement holds and when it does not."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    demand: str = ""
    waiver: str = ""
    order: str = ""
    strict: str = ""
    loose: str = ""


class Params(BaseModel):
    """Parameters of the check types; each check reads only its own ones."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    blank_words: tuple[str, ...] = ()
    shape: Literal["", "party"] = ""
    legal_forms: tuple[str, ...] = ()
    foreign_forms: tuple[str, ...] = ()
    party: dict[_Case, _Status] = Attribute(default_factory=dict)
    parts: tuple[Literal["number", "date"], ...] = ()
    ignore: tuple[str, ...] = ()
    synonyms: dict[str, str] = Attribute(default_factory=dict)
    bounds: tuple[Literal["start", "end"], ...] = ()
    end_before_start: Literal["", "match", "mismatch", "review"] = ""
    end_after_term: Literal["", "match", "mismatch", "review"] = ""
    foreign_currency: _Status = "review"
    modes: dict[str, tuple[str, ...]] = Attribute(default_factory=dict)
    exclusions: str = ""
    when: str = ""
    then: str = "filled"
    otherwise: str = Attribute(default="", alias="else")
    then_if_empty: Literal["", "match", "mismatch", "review"] = ""
    absent: Literal["", "filled", "match", "mismatch", "review"] = ""
    pack: str = ""
    premium_differs: Literal["", "match", "mismatch", "review"] = ""
    premium_foreign: _Status = "review"
    premium_slack: Decimal = Decimal("0.01")
    premium_words: tuple[str, ...] = ()
    excuses: tuple[Excuse, ...] = ()
    precision: Precision = Precision()


class Spec(BaseModel):
    """Rule card as written in its YAML file, checked against the card schema of the
    contracts and able to build the card object of the engine."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field: str
    forms: dict[str, Form]
    subject: str
    clause: str
    check: _Check
    rule: str
    params: Params = Params()
    if_empty: Literal["match", "mismatch", "review", "skip"]
    comments: dict[str, str]
    status: Literal["draft", "approved"]
    scope: Literal["row", "header"] = "row"
    evidence: tuple[str, ...] = ()
    clarify: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _known_forms(self) -> "Spec":
        if not self.forms or set(self.forms) - _FORMS:
            raise ValueError(f"формы карточки должны быть из {sorted(_FORMS)}")
        return self

    @model_validator(mode="after")
    def _worded(self) -> "Spec":
        if {"match", "mismatch", "review"} - set(self.comments):
            raise ValueError("в comments нужны шаблоны match, mismatch и review")
        unknown = {
            name
            for template in self.comments.values()
            for _, name, _, _ in Formatter().parse(template)
            if name is not None and name not in PLACEHOLDERS
        }
        if unknown:
            raise ValueError(f"в шаблонах неизвестные подстановки {sorted(unknown)}")
        return self

    @model_validator(mode="after")
    def _supported(self) -> "Spec":
        if self.if_empty == "skip":
            raise ValueError("if_empty skip движок пока не поддерживает")
        grounded = (
            {self.check, self.params.then, self.params.otherwise} & _GROUNDED
            if self.check == "conditional"
            else {self.check} & _GROUNDED
        )
        if grounded and self.clause == "none":
            raise ValueError(f"проверке {sorted(grounded)} нужен пункт полиса, а clause равен none")
        return self

    @model_validator(mode="after")
    def _parametrised(self) -> "Spec":
        problems = (
            ("date_range требует bounds", self.check == "date_range" and not self.params.bounds),
            (
                "date_range с end в bounds требует end_before_start",
                "end" in self.params.bounds and not self.params.end_before_start,
            ),
            (
                "date_range с end в bounds требует end_after_term",
                "end" in self.params.bounds and not self.params.end_after_term,
            ),
            (
                "absent требует проверки с пунктом полиса в карточке",
                bool(self.params.absent)
                and not {self.check, self.params.then, self.params.otherwise} & _GROUNDED,
            ),
            (
                "conditional требует when и else",
                self.check == "conditional" and not (self.params.when and self.params.otherwise),
            ),
            (
                f"ветви conditional должны быть из {sorted(_BRANCHES)}",
                self.check == "conditional"
                and bool({self.params.then, self.params.otherwise} - _BRANCHES),
            ),
            (
                "pack бывает только у карточки со смысловой проверкой",
                bool(self.params.pack)
                and "semantic" not in {self.check, self.params.then, self.params.otherwise},
            ),
            (
                "precision бывает только у карточки со смысловой проверкой",
                bool(self.params.precision.strict or self.params.precision.loose)
                and "semantic" not in {self.check, self.params.then, self.params.otherwise},
            ),
            (
                "precision требует demand, waiver, order и strict",
                bool(self.params.precision.strict or self.params.precision.loose)
                and not all(
                    (
                        self.params.precision.demand,
                        self.params.precision.waiver,
                        self.params.precision.order,
                        self.params.precision.strict,
                    )
                ),
            ),
            (
                "excuses требуют шаблоны comments для исходов "
                f"{sorted({each.outcome for each in self.params.excuses} - set(self.comments))}",
                bool({each.outcome for each in self.params.excuses} - set(self.comments)),
            ),
            (
                "shape party требует legal_forms",
                self.params.shape == "party" and not self.params.legal_forms,
            ),
            (
                f"shape party требует статусы party для случаев {sorted(_CASES)}",
                self.params.shape == "party" and bool(_CASES - set(self.params.party)),
            ),
        )
        broken = [text for text, failed in problems if failed]
        if broken:
            raise ValueError(broken[0])
        return self

    @model_validator(mode="after")
    def _unbound(self) -> "Spec":
        missing = [key for key in _BINDINGS if key not in self.comments]
        if self.clause != "none" and missing:
            raise ValueError(f"карточке с пунктом полиса нужны шаблоны comments {missing}")
        return self

    def covers(self, form: str) -> bool:
        return form in self.forms

    def header(self) -> bool:
        return self.scope == "header"

    def order(self, form: str) -> int:
        return self.forms[form].order

    def pack(self) -> str:
        return self.params.pack

    def card(self, specs: Mapping[str, "Spec"], semantics: Semantics) -> Card:
        return self._ruled(self.lane(specs).check(semantics))

    def shared(self, pack: Check) -> Card:
        return self._ruled(Share(self.field, pack))

    def lane(self, specs: Mapping[str, "Spec"]) -> Lane:
        return Column(self.field, Doubted(self._probe(specs)), Comments(self.comments))

    def _ruled(self, check: Check) -> Card:
        return Ruled(
            self.field,
            {form: place.title for form, place in self.forms.items()},
            self.subject,
            check,
        )

    def _probe(self, specs: Mapping[str, "Spec"]) -> Probe:
        if self.check == "conditional":
            return self._forked(
                Accepted(
                    self.field,
                    Fork(
                        self._condition(specs),
                        self._branch(
                            self.params.then, self.params.then_if_empty or self.if_empty, "then"
                        ),
                        self._branch(self.params.otherwise, self.if_empty, "otherwise"),
                    ),
                )
            )
        return Emptied(
            self.params.blank_words,
            self._blank(self.if_empty),
            Accepted(self.field, self._core(self.check)),
        )

    def _forked(self, probe: Probe) -> Probe:
        if self.params.then_if_empty:
            return probe
        return Emptied(self.params.blank_words, self._blank(self.if_empty), probe)

    def _branch(self, name: str, empty: str, label: str) -> Probe:
        if name in _STATUSES:
            return Constant(_STATUSES[name], label)
        return Emptied(self.params.blank_words, self._blank(empty), self._core(name))

    def _blank(self, status: str) -> Probe:
        return reduce(
            self._excused,
            reversed(tuple(each for each in self.params.excuses if each.status != status)),
            self._empty(status),
        )

    def _empty(self, status: str) -> Probe:
        return Constant(_STATUSES[status], "empty")

    def _excused(self, inner: Probe, excuse: Excuse) -> Probe:
        return Excused(excuse.clause, _STATUSES[excuse.status], excuse.outcome, inner)

    def _condition(self, specs: Mapping[str, "Spec"]) -> Condition:
        if not self.params.when.endswith(_MIXED):
            return Flag(self.params.when)
        key = self.params.when.removesuffix(_MIXED)
        if key not in specs or not specs[key].params.modes:
            raise CardError(
                f"Карточка {self.field} ссылается на {self.params.when}, "
                f"но у карточки {key} нет словаря modes"
            )
        return Mixed(key, Modes(specs[key].params.modes))

    def _core(self, check: str) -> Probe:
        params = self.params
        cores: Mapping[str, Callable[[], Probe]] = {
            "exact": lambda: self._grounded(Exact(params.parts, params.ignore)),
            "fuzzy": lambda: self._grounded(Fuzzy(params.synonyms)),
            "date_range": lambda: self._ordered(
                self._grounded(
                    Window(params.bounds, _STATUSES[params.end_after_term or "mismatch"])
                )
            ),
            "lte_limit": lambda: self._grounded(Ceiling(_STATUSES[params.foreign_currency])),
            "in_list": lambda: self._grounded(
                Conveyance(Modes(params.modes)) if params.modes else Fuzzy(params.synonyms)
            ),
            "semantic": lambda: self._grounded(
                Asking((params.exclusions,) if params.exclusions else (), self._rule())
            ),
            "filled": lambda: Parts(params.parts, self._filled()),
        }
        return cores[check]()

    def _filled(self) -> Probe:
        params = self.params
        if params.shape == "party":
            return Party(
                params.legal_forms,
                params.foreign_forms,
                {case: _STATUSES[status] for case, status in params.party.items()},
            )
        if params.premium_differs:
            return Premium(
                self.clause,
                Phrased(params.premium_words),
                Within(
                    {
                        "premium_differs": _STATUSES[params.premium_differs],
                        "premium_currency": _STATUSES[params.premium_foreign],
                    },
                    params.premium_slack,
                ),
                Constant(Match(), "filled"),
            )
        return Constant(Match(), "filled")

    def _rule(self) -> Rule:
        precision = self.params.precision
        if not precision.strict:
            return Plain(self.rule)
        return Chosen(
            Required(Flag(precision.demand), Flag(precision.waiver), Flag(precision.order)),
            self.rule,
            precision.strict,
            precision.loose,
        )

    def _grounded(self, measure: Measure) -> Probe:
        grounded = Grounded(self.clause, measure)
        if not self.params.absent:
            return grounded
        return Fork(
            Flag(self.clause),
            grounded,
            Marked("absent", self._branch(self.params.absent, self.if_empty, "absent")),
        )

    def _ordered(self, probe: Probe) -> Probe:
        if not self.params.end_before_start:
            return probe
        return Ordered(self.params.bounds, _STATUSES[self.params.end_before_start], probe)


def spec(path: Path) -> Spec:
    try:
        written = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise CardError(
            f"Карточка {path.name} не читается как YAML: {str(error).splitlines()[0]}"
        ) from error
    try:
        found = Spec.model_validate(written)
    except ValidationError as error:
        problem = error.errors()[0]
        raise CardError(
            f"Карточка {path.name} не соответствует схеме: "
            f"{'.'.join(str(part) for part in problem['loc']) or 'карточка'} — {problem['msg']}"
        ) from error
    if found.field != path.stem:
        raise CardError(f"Карточка {path.name} описывает поле {found.field}, а не {path.stem}")
    return found
