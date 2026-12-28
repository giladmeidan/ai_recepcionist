"""The requirement catalog: what a vertical's template asks the Brain to know (SA-2,
SA-5; T203, D1 of the Phase 2 plan).

The template is data, `packages/domain-schemas/salon-template.json`, checked by these
models when it loads. It is read, never written, and never reaches a snapshot. What it
says about one Brain is `coverage.coverage`, computed every time and never stored.

ONE REQUIREMENT is one thing the receptionist should know:

- `tier`: `critical` (the owner's decision 2: publishing warns while one is missing) or
  `useful`.
- `group`: a category of the readiness meter, one of the template's `groups`.
- `state`: where it is filled: the onboarding step that asks it (product plan 8.1), or
  `settings`, the receptionist's settings screen, which the setup agent never asks.
- `depends_on`: requirements that must be answered, or said to be none, before this one
  is asked. A dependency that does not apply makes this one not apply either.
- `applies_if`: a named predicate (`Predicate`) or `field == value` on a one-row entry.
  There is no expression language on purpose: a new kind of condition is a line of code.
- `satisfied_by`: one field of a one-row entry (`location.city`), or a named check from
  the closed list `Check`, some with an argument (the weekday, the policy topic).
- `source_usually_answers`: a website or business documents usually has it, so the
  chapters that hold it (hours, services) come after policies when the owner has one
  (D2, `onboarding/chapters.py`).
- `hint` and `why`: text keys in the web app's messages (`apps/web/messages/*.json`):
  how the question goes, and the "why we ask" shown under it. Both locales must hold
  them (`text_key_problems`, run by a unit test).
- `panel` (T225): the answer panel the screen may draw under a question about it, if any
  (`PanelSpec`). The kinds and what each may hold are `PanelKind`'s; the labels and
  sentences of the options are text keys by convention (`panel_keys`).

- `topic` (T233, optional): the English line that tells the setup agent's model what the
  requirement is about (it replaces the dict `onboarding.prompts.TOPICS` for the v2
  path). A template that names one names every requirement's.
- `discovery` and `kind_group` (T233, optional, a template-level pair): the noun the v2
  prompts call the business ("a hair and beauty salon"), one short line of guidance per
  group, and the group each kind of entry belongs to (it replaces
  `onboarding.interview.GROUP_OF`). `v2_gaps` lists what a template lacks to drive the
  v2 setup agent; `salon_catalog()` refuses a salon template that lacks any.

A refused template names the requirement in the error.
"""

import functools
import json
import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from aibos_api.modules.brain.models import (
    OWNER_ONLY,
    EntryKind,
    LocationData,
    PolicyTopic,
    PreferencesData,
)
from aibos_api.modules.brain.service import TABLES

# .../apps/api/src/aibos_api/modules/brain/catalog.py -> the repository root.
_ROOT = Path(__file__).resolve().parents[6]
TEMPLATE_PATH = _ROOT / "packages/domain-schemas/salon-template.json"
SCHEMA_PATH = _ROOT / "packages/domain-schemas/salon-template.schema.json"

# The fields a requirement may name: those of the two one-row kinds, which have one
# value each. A list kind (services, hours ...) is read through a `Check`.
# The kinds a message of the owner can state a fact about (the setup agent's
# extraction): every kind but the receptionist's own configuration.
KINDS_OF_AN_ANSWER = tuple(k for k in EntryKind if k not in OWNER_ONLY)
ONE_ROW_FIELDS: dict[EntryKind, frozenset[str]] = {
    EntryKind.LOCATION: frozenset(LocationData.model_fields),
    EntryKind.PREFERENCES: frozenset(PreferencesData.model_fields),
}


class Tier(StrEnum):
    CRITICAL = "critical"
    USEFUL = "useful"


class AskedIn(StrEnum):
    """Where a requirement is filled. `discovery` is the one onboarding state that asks
    questions (`onboarding_sessions.state`, product plan 8.1, lower case). `settings` is
    not a state: the requirement is filled on the receptionist's settings screen and the
    setup agent never asks it (T223); coverage still counts it."""

    DISCOVERY = "discovery"
    SETTINGS = "settings"


class Check(StrEnum):
    """The closed list of what a requirement can be satisfied by, beyond one field.
    `coverage` holds the meaning of each."""

    HAS_SERVICE = "has_service"
    EVERY_SERVICE_PRICED = "every_service_priced"
    EVERY_SERVICE_HAS_DURATION = "every_service_has_duration"
    HAS_EMPLOYEE = "has_employee"
    EVERY_EMPLOYEE_HAS_SPECIALTIES = "every_employee_has_specialties"
    HAS_FAQ = "has_faq"
    WEEKDAY_KNOWN = "weekday_known"  # arg: 0 (Sunday) to 6
    HAS_POLICY = "has_policy"  # arg: a policy topic


class PanelKind(StrEnum):
    """The closed set of answer panels (`docs/plan/setup-ux-plan.md` 5.1). `week` and
    `services` are drawn from the Brain by code; the other three hold the catalog's
    options."""

    CHOICE = "choice"
    CHOICE_DETAIL = "choice_detail"
    MULTI = "multi"
    WEEK = "week"
    SERVICES = "services"


class DetailKind(StrEnum):
    """What the owner types into an option's field: a whole number of shekels or of
    hours. There is no text detail: a policy's words are the owner's own."""

    SHEKELS = "shekels"
    HOURS = "hours"


class Predicate(StrEnum):
    """The closed list of named conditions for `applies_if`."""

    HAS_SERVICE = "has_service"
    HAS_EMPLOYEE = "has_employee"


def split_field(path: str) -> tuple[EntryKind, str]:
    """`location.city` as its kind and field. Raises ValueError for anything else."""
    kind, _, name = path.partition(".")
    try:
        entry_kind = EntryKind(kind)
    except ValueError:
        raise ValueError(f'"{path}" is not a known field') from None
    if name not in ONE_ROW_FIELDS.get(entry_kind, frozenset()):
        raise ValueError(f'"{path}" is not a field of a one-row entry')
    return entry_kind, name


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


TextKey = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
]
RequirementId = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
]
GroupId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class FieldIs(_Model):
    """Satisfied when the field of the one-row entry has a value."""

    field: str


class CheckIs(_Model):
    check: Check
    arg: int | str | None = None


class PredicateIs(_Model):
    predicate: Predicate


class FieldEquals(_Model):
    """Applies when the one-row entry exists and its field, in JSON form, equals
    `equals`. No entry: it does not apply."""

    field: str
    equals: str | int | bool


OptionId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
# `multi` leaves room for the model's extra options (at most `MAX_EXTRAS`).
MAX_EXTRAS = 3
MAX_MULTI = 8


class PanelOption(_Model):
    id: OptionId
    detail: DetailKind | None = None


class PanelSpec(_Model):
    """Which panel a requirement may have and the options the catalog gives it. `week`
    and `services` hold no options (code fills them from the Brain)."""

    kind: PanelKind
    options: tuple[PanelOption, ...] = ()
    extras: bool = False

    @model_validator(mode="after")
    def _shape(self) -> "PanelSpec":
        count = len(self.options)
        ids = [o.id for o in self.options]
        if len(set(ids)) != len(ids):
            raise ValueError("an option is listed more than once")
        if self.extras and self.kind != PanelKind.MULTI:
            raise ValueError("only a multi panel may take extra options")
        details = [o for o in self.options if o.detail is not None]
        if details and self.kind != PanelKind.CHOICE_DETAIL:
            raise ValueError("only a choice_detail panel may have a detail field")
        match self.kind:
            case PanelKind.WEEK | PanelKind.SERVICES:
                if count:
                    raise ValueError(f"a {self.kind} panel has no options")
            case PanelKind.CHOICE | PanelKind.CHOICE_DETAIL:
                if not 2 <= count <= 5:
                    raise ValueError(f"a {self.kind} panel has 2 to 5 options")
                if self.kind == PanelKind.CHOICE_DETAIL and not details:
                    raise ValueError("a choice_detail panel needs a detail field")
            case PanelKind.MULTI:
                room = MAX_MULTI - (MAX_EXTRAS if self.extras else 0)
                if not 2 <= count <= room:
                    raise ValueError(
                        f"a multi panel has 2 to {room} options"
                        + (" (room is kept for the extras)" if self.extras else "")
                    )
        return self


class Group(_Model):
    id: GroupId
    label: TextKey


# One English line for the model, never a text key and never shown to the owner.
Topic = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=3, max_length=200, pattern=r"^[^\n\r<>]+$"
    ),
]
# A Hebrew word or phrase (T234 fix pass): words of a requirement's topic or a way of
# declining, as an owner says them. Letters and single spaces only.
HebrewWords = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=2,
        max_length=40,
        pattern=r"^[א-ת]+(?: [א-ת]+)*$",
    ),
]
Guidance = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=3, max_length=300, pattern=r"^[^\n\r<>]+$"
    ),
]


class Discovery(_Model):
    """What the v2 setup prompts say about the vertical, from the template: the noun for
    the business and one line of guidance for each group."""

    business_noun: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=80)
    ]
    guidance: dict[GroupId, Guidance] = Field(default_factory=dict)
    # T234 fix pass: the Hebrew words that decline or put off a topic ("בלי", "לא רוצה",
    # "עוד לא החלטנו", "אחר כך"...). A set-aside is kept only when its quote holds one
    # AND a `topic_words` entry of its own requirement (`said.set_aside`).
    decline_markers: tuple[HebrewWords, ...] = ()


# One short line of the owner's language that the confirmation line or a code sentence
# is built from (T235): a label, a weekday, a source word. No line break, no markup and
# no question mark: the line's one "?" is the ask word's (`ConfirmWords._one_question`).
ConfirmText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\n\r<>?؟]+$"
    ),
]
# A sentence of code with a place for what it speaks of: `{}`, once.
ConfirmSentence = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=3, max_length=200, pattern=r"^[^\n\r<>]+$"
    ),
]
ConfirmValue = str | bool | None


class ConfirmableKind(_Model):
    """One kind of entry whose suggestion a bare "yes" may approve (T235, rule C), and
    the fields that make it up: a suggestion that states any other field is decided on
    the review screen. `only` narrows a field to the values a yes may approve (a
    price that is "fixed", a day that is not closed, a day with no break: null).
    `subject` names a kind that has no key of its own (the one-row location); the
    others are named by the suggestion's own name or weekday."""

    kind: EntryKind
    fields: Annotated[tuple[str, ...], Field(min_length=1)]
    only: dict[str, Annotated[tuple[ConfirmValue, ...], Field(min_length=1)]] = Field(
        default_factory=dict
    )
    subject: ConfirmText | None = None


class ConfirmField(_Model):
    """How a field is shown in the line: its `label` and `format` (`text`, `money` or
    `minutes`), or `silent`: never shown, and it may not change a value the Brain
    already holds."""

    label: ConfirmText | None = None
    format: Literal["text", "money", "minutes"] = "text"
    silent: bool = False

    @model_validator(mode="after")
    def _label_or_silent(self) -> "ConfirmField":
        if self.silent == (self.label is not None):
            raise ValueError("a field has a label, or is silent, not both")
        return self


class ConfirmWords(_Model):
    """The owner's-language words of rule C's line and its code sentences. Data
    of the template, so the engine holds no salon word and the API (which cannot read
    the web's messages) can store the line as the reply's text."""

    fields: dict[str, ConfirmField]
    weekdays: Annotated[tuple[ConfirmText, ...], Field(min_length=7, max_length=7)]
    # the three places a suggestion can come from, as the line says it
    sources: dict[str, ConfirmText]
    money: ConfirmSentence  # "{} ₪"
    minutes: ConfirmSentence  # "{} דקות"
    now: ConfirmText
    after: ConfirmText
    ask: ConfirmSentence  # the line's one question
    # The sentence before the line on an offer turn: code's, never the model's (T235 S1:
    # a model sentence could invert what "yes" means). No question, no number.
    lead_in: ConfirmSentence
    approved: ConfirmSentence  # "אושר: {}."
    not_applied: ConfirmSentence
    offer_declined: ConfirmSentence
    # A day was not copied because another value waits for the day it copies (T236
    # A4): "{day}" and "{like}" are the two days' names. Code's, never the model's.
    not_copied: ConfirmSentence

    @model_validator(mode="after")
    def _one_question(self) -> "ConfirmWords":
        if self.ask.count("?") + self.ask.count("؟") != 1 or not self.ask.endswith(
            ("?", "؟")
        ):
            raise ValueError("ask holds exactly one question mark, at its end")
        for name in (
            "approved",
            "not_applied",
            "offer_declined",
            "lead_in",
            "not_copied",
        ):
            text = getattr(self, name)
            if "?" in text or "؟" in text:
                raise ValueError(f"{name} asks nothing: no question mark")
        if any(c.isdecimal() for c in self.lead_in) or "{}" in self.lead_in:
            raise ValueError("lead_in holds no number and no place for a value")
        if re.search(r"[*_`#>]", self.lead_in):
            raise ValueError("lead_in holds no markup")
        rest = self.not_copied.replace("{day}", "").replace("{like}", "")
        both = "{day}" in self.not_copied and "{like}" in self.not_copied
        if not both or "{" in rest or "}" in rest:
            raise ValueError("not_copied names both days: {day} and {like}")
        for name in ("money", "minutes", "approved"):
            if getattr(self, name).count("{}") != 1:
                raise ValueError(f"{name} holds one place for the value: {{}}")
        return self


class Requirement(_Model):
    id: RequirementId
    tier: Tier
    group: GroupId
    state: AskedIn
    depends_on: tuple[RequirementId, ...] = ()
    applies_if: PredicateIs | FieldEquals | None = None
    satisfied_by: FieldIs | CheckIs
    source_usually_answers: bool
    hint: TextKey
    why: TextKey
    topic: Topic | None = None
    # T234 fix pass: the Hebrew words an owner uses for this requirement's topic
    # ("מייל", "שישי"). A set-aside of it must quote one (prefix letters allowed).
    topic_words: tuple[HebrewWords, ...] = ()
    panel: PanelSpec | None = None

    @model_validator(mode="after")
    def _known_names(self) -> "Requirement":
        if isinstance(self.satisfied_by, FieldIs):
            split_field(self.satisfied_by.field)
        else:
            _check_arg(self.satisfied_by)
        if isinstance(self.applies_if, FieldEquals):
            split_field(self.applies_if.field)
        self._panel_fits()
        return self

    def _panel_fits(self) -> None:
        """`week` is the only kind of an hours requirement and is always there;
        `services` is only for a services requirement."""
        kind = None if self.panel is None else self.panel.kind
        if self.id.startswith("hours."):
            if kind != PanelKind.WEEK:
                raise ValueError("an hours requirement has a week panel, always")
        elif kind == PanelKind.WEEK:
            raise ValueError("only an hours requirement may have a week panel")
        if kind == PanelKind.SERVICES and not self.id.startswith("services."):
            raise ValueError("only a services requirement may have a services panel")


def panel_keys(requirement: Requirement) -> list[str]:
    """The text keys a requirement's panel draws, by convention (T225 P2):
    `Catalog.<id>.panel.<option>.label`, plus `.sentence` for the two kinds that send
    one per option, `.detail` for an option with a field; a `multi` has one
    `Catalog.<id>.panel.sentence`. `week` and `services` use the screen's own."""
    panel = requirement.panel
    if panel is None:
        return []
    base = f"Catalog.{requirement.id}.panel"
    keys: list[str] = []
    for option in panel.options:
        keys.append(f"{base}.{option.id}.label")
        if panel.kind in (PanelKind.CHOICE, PanelKind.CHOICE_DETAIL):
            keys.append(f"{base}.{option.id}.sentence")
        if option.detail is not None:
            keys.append(f"{base}.{option.id}.detail")
    if panel.kind == PanelKind.MULTI:
        keys.append(f"{base}.sentence")
    return keys


def _check_arg(check: CheckIs) -> None:
    arg = check.arg
    if check.check == Check.WEEKDAY_KNOWN:
        if not isinstance(arg, int) or isinstance(arg, bool) or not 0 <= arg <= 6:
            raise ValueError(f"{check.check} takes a weekday, 0 to 6")
    elif check.check == Check.HAS_POLICY:
        if not isinstance(arg, str) or arg not in {t.value for t in PolicyTopic}:
            raise ValueError(f"{check.check} takes a known policy topic")
    elif arg is not None:
        raise ValueError(f"{check.check} takes no argument")


class Catalog(_Model):
    """A vertical's template. Requirements keep their order: it breaks ties between
    candidates of the same rank, and it is the order of every list `coverage` makes."""

    vertical: str
    version: Annotated[int, Field(ge=1)]
    groups: Annotated[tuple[Group, ...], Field(min_length=1)]
    discovery: Discovery | None = None
    kind_group: dict[EntryKind, GroupId] = Field(default_factory=dict)
    # T235, rule C: the suggestions a bare "yes" may approve, and the words of the line
    # that asks it (optional on the model; `v2_gaps` names them for a template that
    # drives the v2 setup agent).
    confirmable: tuple[ConfirmableKind, ...] = ()
    confirm: ConfirmWords | None = None
    requirements: Annotated[tuple[Requirement, ...], Field(min_length=1)]

    @model_validator(mode="before")
    @classmethod
    def _each_names_its_id(cls, data: Any) -> Any:
        """Each requirement on its own first, so a refusal names its id, not only
        its place in the list."""
        if not isinstance(data, Mapping) or not isinstance(
            data.get("requirements"), list
        ):
            return data
        checked: list[Any] = []
        for raw in data["requirements"]:
            try:
                checked.append(Requirement.model_validate(raw))
            except ValidationError as error:
                rid = raw.get("id") if isinstance(raw, Mapping) else None
                problems = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc']) or 'requirement'}: {e['msg']}"
                    for e in error.errors()
                )
                raise ValueError(f'requirement "{rid}": {problems}') from None
        return {**data, "requirements": checked}

    @model_validator(mode="after")
    def _consistent(self) -> "Catalog":
        groups = [g.id for g in self.groups]
        if len(set(groups)) != len(groups):
            raise ValueError("a group is listed more than once")
        seen: set[str] = set()
        for r in self.requirements:
            if r.id in seen:
                raise ValueError(f'requirement "{r.id}" is listed more than once')
            seen.add(r.id)
            if r.group not in groups:
                raise ValueError(f'requirement "{r.id}": unknown group "{r.group}"')
        for r in self.requirements:
            for dependency in r.depends_on:
                if dependency not in seen:
                    raise ValueError(
                        f'requirement "{r.id}": depends on unknown "{dependency}"'
                    )
        cycle = _cycle(self.requirements)
        if cycle:
            raise ValueError("depends_on makes a cycle: " + " -> ".join(cycle))
        self._discovery_fits(groups)
        self._confirm_fits()
        return self

    def _discovery_fits(self, groups: Sequence[str]) -> None:
        """The T233 fields, when the template has them: a topic on every requirement or
        on none, a guidance line only for a group that exists, and a `kind_group` that
        maps every kind an owner's words can be about to a group that exists."""
        topics = [r.topic is not None for r in self.requirements]
        if any(topics) and not all(topics):
            lacking = next(r.id for r in self.requirements if r.topic is None)
            raise ValueError(f'requirement "{lacking}": has no topic, the others do')
        if self.discovery is not None:
            for group in self.discovery.guidance:
                if group not in groups:
                    raise ValueError(f'discovery: guidance for unknown group "{group}"')
        if self.kind_group:
            for kind, group in self.kind_group.items():
                if group not in groups:
                    raise ValueError(
                        f'kind_group: "{kind}" is in unknown group "{group}"'
                    )
            missing = sorted(
                k.value for k in KINDS_OF_AN_ANSWER if k not in self.kind_group
            )
            if missing:
                raise ValueError(f"kind_group: no group for {', '.join(missing)}")

    def _confirm_fits(self) -> None:
        """T235: a kind listed once, its fields real fields of that kind, a way to say
        each of them (`confirm.fields`), and `only` naming listed fields. With words and
        no kind, or the other way round, the template is half of the feature."""
        kinds = [c.kind for c in self.confirmable]
        if len(set(kinds)) != len(kinds):
            raise ValueError("confirmable: a kind is listed more than once")
        if self.confirmable and self.confirm is None:
            raise ValueError("confirmable: the template has no confirm words")
        for one in self.confirmable:
            if one.kind not in TABLES:
                raise ValueError(f'confirmable: "{one.kind}" has no table')
            real = set(TABLES[one.kind].data.model_fields)
            for name in one.fields:
                if name not in real:
                    raise ValueError(f'confirmable: "{one.kind}" has no field "{name}"')
                if self.confirm is not None and name not in self.confirm.fields:
                    raise ValueError(f'confirm: no words for the field "{name}"')
            for name in one.only:
                if name not in one.fields:
                    raise ValueError(f'confirmable: "only" names unlisted "{name}"')
        if self.confirm is not None:
            if set(self.confirm.sources) != {"interview", "website", "file"}:
                raise ValueError("confirm: sources are interview, website and file")
            used = {name for one in self.confirmable for name in one.fields}
            for name in self.confirm.fields:
                if name not in used:
                    raise ValueError(f'confirm: words for the unlisted field "{name}"')

    def requirement(self, rid: str) -> Requirement:
        return next(r for r in self.requirements if r.id == rid)

    def confirmable_kind(self, kind: EntryKind) -> ConfirmableKind | None:
        """What a yes may approve of this kind of entry; None: nothing."""
        return next((c for c in self.confirmable if c.kind == kind), None)

    def topic_of(self, rid: str) -> str:
        """The model's English line for a requirement; the id itself when the template
        has no topics (v1's `TOPICS` is then the one to read)."""
        return self.requirement(rid).topic or rid

    def group_of_kind(self, kind: EntryKind) -> str:
        """The group an entry kind belongs to (`kind_group`)."""
        return self.kind_group[kind]

    def panel_of(self, rid: str) -> PanelSpec | None:
        """The answer panel of a requirement; None when it has none or is unknown."""
        return next((r.panel for r in self.requirements if r.id == rid), None)


def _cycle(requirements: Sequence[Requirement]) -> list[str]:
    """One cycle of `depends_on` as the ids along it, the first repeated at the end;
    empty when there is none."""
    edges = {r.id: r.depends_on for r in requirements}
    done: set[str] = set()

    def walk(rid: str, path: list[str]) -> list[str]:
        if rid in path:
            return [*path[path.index(rid) :], rid]
        if rid in done:
            return []
        for dependency in edges[rid]:
            found = walk(dependency, [*path, rid])
            if found:
                return found
        done.add(rid)
        return []

    for rid in edges:
        found = walk(rid, [])
        if found:
            return found
    return []


def load_catalog(path: Path) -> Catalog:
    """The template file, checked. A bad file raises the model's `ValidationError`."""
    return Catalog.model_validate(json.loads(path.read_text(encoding="utf-8")))


def v2_gaps(catalog: Catalog) -> list[str]:
    """What a template lacks to drive the v2 setup agent: its `discovery` block, its
    `kind_group`, a topic and its Hebrew topic words on each requirement the interview
    asks (none: whole), the decline markers, and (T235) what a yes may approve
    (`confirmable`) with the words of its line (`confirm`)."""
    gaps: list[str] = []
    if catalog.discovery is None:
        gaps.append("discovery")
    if not catalog.kind_group:
        gaps.append("kind_group")
    if catalog.discovery is not None and not catalog.discovery.decline_markers:
        gaps.append("decline_markers")
    gaps += [
        f'topic of "{r.id}"'
        for r in catalog.requirements
        if r.topic is None and r.state == AskedIn.DISCOVERY
    ]
    gaps += [
        f'topic_words of "{r.id}"'
        for r in catalog.requirements
        if not r.topic_words and r.state == AskedIn.DISCOVERY
    ]
    if not catalog.confirmable:
        gaps.append("confirmable")
    if catalog.confirm is None:
        gaps.append("confirm")
    return gaps


@functools.cache
def salon_catalog() -> Catalog:
    catalog = load_catalog(TEMPLATE_PATH)
    gaps = v2_gaps(catalog)
    if gaps:
        raise ValueError(f"{TEMPLATE_PATH.name} lacks: {', '.join(gaps)}")
    return catalog


def _has_key(messages: Mapping[str, Any], key: str) -> bool:
    node: Any = messages
    for part in key.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return False
        node = node[part]
    return isinstance(node, str) and node.strip() != ""


def text_key_problems(
    catalog: Catalog, messages: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Every text key of the catalog that a locale's messages lack, as a sentence that
    names the group or the requirement, the key and the locale. Groups first, then
    requirements, each in catalog order."""
    wanted: list[tuple[str, str]] = [
        (f'group "{g.id}"', g.label) for g in catalog.groups
    ]
    for r in catalog.requirements:
        wanted += [
            (f'requirement "{r.id}"', key) for key in (r.hint, r.why, *panel_keys(r))
        ]
    return [
        f'{owner}: key "{key}" is missing in "{locale}"'
        for owner, key in wanted
        for locale, catalogue in messages.items()
        if not _has_key(catalogue, key)
    ]


def render_schema() -> str:
    """The committed JSON Schema of a template; the models are the source."""
    schema = Catalog.model_json_schema()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
