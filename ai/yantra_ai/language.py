"""Understands short English requests without a network or a model.

It knows a limited vocabulary, and says so: a word it does not know leads to a question, never to
a guess. "Find the red box and place it on the second shelf" and "put all blue things on the tray,
then go home" are typical of what it handles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise

from .intent import Choice, Context, Intent, NotUnderstood, can_do
from .scene import TABLE, Item, Scene
from .vision import COLOURS

SHAPES = {"block": "block", "cube": "block", "brick": "block", "box": "box", "package": "box", "parcel": "box", "carton": "box", "crate": "box",
          "cylinder": "cylinder", "can": "cylinder", "tin": "cylinder", "bottle": "cylinder", "tube": "cylinder"}
ANYTHING = {"object", "item", "thing", "piece", "part", "one", "everything", "anything", "stuff"}
COLOUR_WORDS = {**{c: c for c in COLOURS}, "violet": "purple", "crimson": "red", "scarlet": "red", "navy": "blue"}
EVERY = {"all", "every", "each", "both", "everything"}
PRONOUNS = {"it", "them", "that", "this", "those", "these"}
PICK = {"pick", "grab", "get", "take", "fetch", "lift", "grasp", "collect"}
PLACE = {"put", "place", "move", "bring", "set", "carry", "transfer", "deliver", "drop", "store", "sort"}
FIND = {"find", "locate", "search", "look", "where"}
GO = {"go", "drive", "navigate", "travel", "head", "come", "return"}
NUMBERS = {"first": 1, "1st": 1, "one": 1, "1": 1, "second": 2, "2nd": 2, "two": 2, "2": 2, "third": 3, "3rd": 3, "three": 3, "3": 3, "fourth": 4, "4th": 4, "four": 4, "4": 4}
SIZES = {"small": 0, "smallest": 0, "little": 0, "big": -1, "biggest": -1, "large": -1, "largest": -1}
SIDES = {"left": 0, "leftmost": 0, "right": -1, "rightmost": -1}
FILLER = set(["a", "an", "and", "the", "please", "kindly", "now", "just", "some", "could", "can", "would", "will", "you", "we", "i", "want", "need", "like", "have", "robot", "arm", "hey", "hi", "ok", "okay", "then", "up", "over", "there", "here", "for", "me", "my", "our", "is", "are", "be", "on", "onto", "in", "into", "at", "inside", "of", "off", "out", "down", "so", "also", "to", "from", "with", "do", "does", "your", "again", "back", "its", "number", "position", "place", "places", "which", "what", "see", "tell", "show", "me", "after", "that", "until", "coloured", "colored", "colour", "color"])
NEGATIVE = {"not", "don't", "dont", "never", "without", "except", "but", "no", "avoid", "instead", "unless"}
STOP = {"stop", "halt", "cancel", "abort", "freeze"}


def is_stop(text: str) -> bool:
    """A request to stop is acted on at once and never interpreted. "The bus stop" is a place."""
    said = words(text)
    return any(w in STOP and not {"the", "a"} & set(said[max(0, i - 2):i]) for i, w in enumerate(said))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'"))


def singular(word: str) -> str:
    for form in (word, word.removesuffix("s"), word.removesuffix("es"), word.removesuffix("ves") + "f"):
        if form in SHAPES or form in ANYTHING:
            return form
    return word


@dataclass
class Clause:
    verb: str = ""  # pick, place, find, go, or an action without arguments
    items: list[Item] = field(default_factory=list)
    pronoun: bool = False
    place: str | None = None
    mentions: bool = False  # an object was described


@dataclass
class Phrase:
    """One description of an object: "the small red box", or the "red" in "red and blue boxes"."""

    colour: str | None = None
    shape: str | None = None
    size: str | None = None
    side: str | None = None
    noun: bool = False
    every: bool = False

    def said(self) -> bool:
        return self != Phrase()


class Interpreter:
    def __init__(self, context: Context) -> None:
        self.context, self.scene = context, context.scene

    def interpret(self, text: str) -> Intent:
        said = words(text)
        if not said:
            raise NotUnderstood("Please say what to do.")
        if negatives := [w for w in said if w in NEGATIVE]:
            return Intent(question=f'"{negatives[0]}" makes the request hard to read safely. Please say only what should be done.')
        try:
            clauses = [self.clause(c) for c in self.split(text)]
            return self.steps(clauses, text)
        except NotUnderstood as exc:
            return Intent(question=str(exc))

    # --- Sentences ---

    def split(self, text: str) -> list[list[str]]:
        """Clauses, each with its own verb: "put A here and B there" becomes two."""
        out = []
        for said in self.by_verb(text):
            while True:
                at = next((i for i, w in enumerate(said) if w == "and" and self.has_place(said[:i]) and self.has_place(said[i + 1:])), None)
                if at is None or not set(said[:at]) & (PLACE | PICK):
                    break
                out.append(said[:at])
                said = [next(w for w in said if w in PLACE | PICK), *said[at + 1:]]
            out.append(said)
        return out

    def has_place(self, said: list[str]) -> bool:
        try:
            return any(self.place_at(said, [False] * len(said), i) for i in range(len(said)))
        except NotUnderstood:  # several fit
            return True

    @staticmethod
    def by_verb(text: str) -> list[list[str]]:
        out: list[list[str]] = []
        verbs = PICK | PLACE | FIND | GO | {"open", "close", "blink", "identify", "dock", "charge", "park", "wave", "stand"}
        for part in re.split(r"[.;!?]|\bthen\b|\bafter that\b|\bafterwards\b|\bfinally\b|\bnext\b", text.lower().replace(",", " and ")):
            current: list[str] = []
            for w in words(part):
                if w in verbs and current and set(current) & verbs and current[-1] in ("and", "to") and not (w == "place" and current[-1] == "to"):
                    out.append(current)
                    current = []
                current.append(w)
            if [w for w in current if w not in ("and", "to")]:
                out.append(current)
        return out

    def clause(self, said: list[str]) -> Clause:
        c = Clause()
        used = [w in FILLER for w in said]
        here = set(said)
        if here & {"home", "rest", "park"} and not here & (PICK | PLACE - {"move"}):
            c.verb = "go_home"
            self.take(said, used, {"home", "rest", "park", "resting"} | GO | {"move"})
        elif here & {"open", "close"}:
            c.verb = "open_gripper" if "open" in here else "close_gripper"
            self.take(said, used, {"open", "close", "gripper", "hand", "fingers"})
        elif here & {"blink", "identify", "flash"}:
            c.verb = "identify"
            self.take(said, used, {"blink", "identify", "flash", "yourself", "led", "light", "board"})
        elif here & {"wave", "stand"} and here & self.context.actions.keys():
            c.verb = "wave" if "wave" in here else "stand"
            self.take(said, used, {"wave", "hand", "hello"} if c.verb == "wave" else {"stand", "upright", "straight", "still"})
        elif here & {"dock", "charge", "recharge"} and "dock" in self.scene.places:
            c.verb, c.place = "go", "dock"
            self.take(said, used, {"dock", "charge", "recharge", "charger", "charging", "station"} | GO)
        elif here & {"temperature", "battery", "voltage", "status", "hot", "warm", "sensors", "sensor", "charged"}:
            c.verb = "sense"
            self.take(said, used, {"temperature", "battery", "voltage", "status", "hot", "warm", "sensors", "sensor", "charged", "how", "level", "read", "supply"})
        else:
            for name, group in (("place", PLACE), ("pick", PICK), ("find", FIND), ("go", GO)):
                if here & group:
                    c.verb = name if not (name == "place" and here & {"move"} and "navigate" in self.context.actions) else "go"
                    self.take(said, used, group | {"for"})
                    break
        if c.verb in ("pick", "place") and "pick_and_place" not in self.context.actions:
            raise NotUnderstood(f"This robot cannot carry objects. {self.vocabulary()}")
        source = self.source(said, used)
        c.place = c.place or self.destination(said, used)
        if "pick_and_place" in self.context.actions:
            self.objects(said, used, c, source)
        if unknown := [w for w, u in zip(said, used, strict=True) if not u]:
            if not c.verb and set(said) & {"what", "see", "describe", "list", "objects", "scene"}:
                c.verb = "find"
            else:
                raise NotUnderstood(f"I do not know the word{'s' if len(unknown) > 1 else ''} {', '.join(repr(w) for w in unknown[:4])}. {self.vocabulary()}")
        if not c.verb and here & {"what", "see", "show", "tell"}:
            c.verb = "find"
        return c

    def vocabulary(self) -> str:
        known = f"This robot can: {can_do(self.context)}."
        return known + (f" Places: {', '.join(p.label for p in self.scene.places.values())}." if self.scene.places else "")

    @staticmethod
    def take(said: list[str], used: list[bool], known: set[str]) -> None:
        for i, w in enumerate(said):
            used[i] = used[i] or w in known

    # --- Places ---

    def source(self, said: list[str], used: list[bool]) -> str | None:
        """``from the first shelf`` restricts which objects are meant."""
        if "from" not in said:
            return None
        i = said.index("from")
        found = self.place_at(said, used, i + 1)
        if found is None and "table" in said[i + 1:i + 3]:
            used[said.index("table", i)] = True
            return TABLE
        return found

    def destination(self, said: list[str], used: list[bool]) -> str | None:
        found = []
        i = 0
        while i < len(said):
            if not used[i] or said[i] in NUMBERS:
                at = self.place_at(said, used, i)
                if at:
                    found.append(at)
            i += 1
        if len(set(found)) > 1:
            raise NotUnderstood(f"I see several places here: {', '.join(self.scene.places[p].label for p in dict.fromkeys(found))}. Which one is the destination?")
        return found[0] if found else None

    def place_at(self, said: list[str], used: list[bool], start: int) -> str | None:
        """The place named by the words that begin at ``start``."""
        i = start
        while i < len(said) and said[i] in ("the", "a", "to", "my", "our"):
            i += 1
        for length in (4, 3, 2, 1):
            phrase = said[i:i + length]
            if len(phrase) < length:
                continue
            matches = [p for p in self.scene.places.values() if self.names(p.id, phrase)]
            if len(matches) == 1:
                used[i:i + length] = [True] * length
                return matches[0].id
            if len(matches) > 1 and length == 1:
                raise NotUnderstood(f"Which one do you mean: {', '.join(p.label for p in matches)}?")
        return None

    def names(self, place: str, phrase: list[str]) -> bool:
        p = self.scene.places[place]
        label, ident = words(p.label), re.split(r"[_\-\s]+", place.lower())
        if phrase in (label, ident):
            return True
        head, number = ident[0], int(ident[1]) if len(ident) == 2 and ident[1].isdigit() else None
        group = [q for q in self.scene.places.values() if re.split(r"[_\-\s]+", q.id.lower())[0] == head]
        rest = [w for w in phrase if w not in (head, "number", "no")]
        if head not in phrase:  # one distinctive word of the label is enough
            return len(phrase) == 1 and phrase[0] in label and phrase[0] not in FILLER | set(NUMBERS) and sum(phrase[0] in words(q.label) for q in self.scene.places.values()) == 1
        if not rest:
            return True
        if len(rest) == 1 and number is not None:
            if rest[0] in ("top", "upper", "highest"):
                return p.position[2] == max(q.position[2] for q in group)
            if rest[0] in ("bottom", "lower", "lowest"):
                return p.position[2] == min(q.position[2] for q in group)
            return NUMBERS.get(rest[0]) == number
        return False

    # --- Objects ---

    def objects(self, said: list[str], used: list[bool], c: Clause, source: str | None) -> None:
        phrases = [Phrase()]
        apart = False  # "it and the red box" means two things
        for i, raw in enumerate(said):
            w, p = singular(raw), phrases[-1]
            if raw == "and" and p.said():
                phrases.append(Phrase())
                continue
            if w in COLOUR_WORDS:
                if p.colour and p.colour != COLOUR_WORDS[w]:
                    raise NotUnderstood(f"Do you mean {p.colour} or {COLOUR_WORDS[w]}?")
                p.colour = COLOUR_WORDS[w]
            elif w in SHAPES and not p.shape and not (raw == "can" and (i == 0 or said[i - 1] in ("you", "and") or said[i + 1:i + 2] == ["you"])):
                p.shape, p.noun = SHAPES[w], True
            elif w in SIZES:
                p.size = w
            elif w in SIDES:
                p.side = w
            elif w in ANYTHING and not used[i]:
                p.noun = True
            elif raw in PRONOUNS:
                c.pronoun = True
                apart = apart or (raw in ("it", "them") and (not phrases[0].said() or said[i - 1] == "and"))
            elif raw not in EVERY:
                continue
            p.every = p.every or raw in EVERY or (p.noun and raw != w)  # "the boxes" are all of them
            used[i] = True
        phrases = [p for p in phrases if p.said()]
        if not phrases:
            return
        if apart:
            raise NotUnderstood('Please name every object instead of saying "it".')
        for p, following in reversed(list(pairwise(phrases))):  # "the red and blue boxes"
            if not p.noun:
                p.shape, p.noun = following.shape, following.noun
                p.every = following.every = p.every or following.every
        c.mentions, c.pronoun = True, False
        c.items = list({i.number: i for p in phrases for i in self.matching(p, source, c.verb)}.values())

    def matching(self, p: Phrase, source: str | None, verb: str) -> list[Item]:
        wanted = " ".join(filter(None, (p.colour, p.shape or "object")))
        here = [i for i in self.scene.items if (p.colour is None or i.seen.colour == p.colour) and (source is None or i.place == source)]
        fits = [i for i in here if p.shape is None or i.seen.shape == p.shape] or [i for i in here if {i.seen.shape, p.shape} == {"block", "box"}]  # people mix these two up
        if not fits:
            raise NotUnderstood(f"I cannot see a {wanted}{'' if source is None else ' there'}. {self.scene.text()}")
        if p.size and len(fits) > 1:
            fits = [sorted(fits, key=lambda i: i.seen.size[0] * i.seen.size[1] * i.seen.size[2])[SIZES[p.size]]]
        if p.side and len(fits) > 1:
            fits = [sorted(fits, key=lambda i: float(i.seen.position[0]))[SIDES[p.side]]]
        if len(fits) > 1 and not p.every and verb != "find":
            raise NotUnderstood(f"Which {wanted} do you mean: {', '.join(f'{i.label} {self.scene.where(i)}' for i in fits)}?")
        return fits

    # --- From clauses to steps ---

    def steps(self, clauses: list[Clause], text: str) -> Intent:
        out: list[Choice] = []
        answers: list[str] = []
        last: list[Item] = []
        i = 0
        while i < len(clauses):
            c = clauses[i]
            following = clauses[i + 1] if i + 1 < len(clauses) else None
            if c.pronoun and not c.items:
                if not last:
                    raise NotUnderstood("Which object do you mean?")
                c.items = last
            last = c.items or last
            if c.verb in ("pick", "find") and c.place is None and following and following.verb == "place" and (following.pronoun or not following.mentions):
                following.pronoun = True
            elif c.verb in ("pick", "place"):
                if not c.items:
                    raise NotUnderstood("Which object do you mean? " + self.scene.text())
                if c.place is None:
                    raise NotUnderstood(f"Where should the {c.items[0].label} go? Places: {', '.join(p.label for p in self.scene.places.values())}.")
                moving = [i for i in c.items if i.place != c.place]
                if not moving:
                    answers.append(f"The {c.items[0].label} is already there.")
                if twice := [i for i in moving if any(o.object == i.number for o in out)]:
                    raise NotUnderstood(f"The {twice[0].label} would be moved twice. Please say only where it should end up.")
                out += [Choice("pick_and_place", i.number, c.place) for i in moving]
            elif c.verb == "find":
                answers.append(self.found(c))
            elif c.verb == "sense":
                answers.append(self.sensed())
            elif c.verb == "go":
                if c.place is None or "navigate" not in self.context.actions:
                    raise NotUnderstood(f"Where to? {self.vocabulary()}")
                out.append(Choice("navigate", None, c.place))
            elif c.verb in self.context.actions:
                out.append(Choice(c.verb))
            else:
                raise NotUnderstood(f"I did not understand {text.strip()!r}. {self.vocabulary()}")
            i += 1
        return Intent(out, "", " ".join(answers) if not out else "")

    def found(self, c: Clause) -> str:
        if not c.items:
            return self.scene.text()
        return " ".join(f"The {i.label} is {self.scene.where(i)}, at x {i.seen.position[0]:.3f}, y {i.seen.position[1]:.3f}, z {i.seen.position[2]:.3f} m." for i in c.items)

    def sensed(self) -> str:
        if not self.context.sensors:
            return "This robot has no sensors that report a value."
        return "; ".join(f"{name}: {s['value']} {s['unit'] if s['unit'] != '1' else ''}".strip() + (f" ({s['quality']})" if s.get("quality") else "") for name, s in self.context.sensors.items() if "value" in s) + "."


def interpret(text: str, context: Context) -> Intent:
    return Interpreter(context).interpret(text)


__all__ = ["Interpreter", "Scene", "interpret", "is_stop"]
