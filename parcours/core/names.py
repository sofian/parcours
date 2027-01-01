"""`person_list` field parsing. A `person_list` field always holds
`"Last, First; Last, First"` — semicolon-separated people, each
`Last, First`, or a single name with no comma for someone who goes by
one name (`MC Dousey`) — so a citation-formatting step can sort by last name
instead of just displaying the string as typed (see SPECS.md,
"Category schemas (drafts)")."""

import re
from dataclasses import dataclass

_PERSON_PATTERN = re.compile(r"^(?P<last>[^,]+),\s*(?P<first>[^,]+)$")


class InvalidPersonListError(Exception):
    """Raised when a value isn't a valid `"Last, First; Last, First"`
    person list."""


@dataclass
class PersonName:
    last: str
    first: str  # blank for a one-name person

    @property
    def display(self) -> str:
        """"First Last", or just the name for a one-name person."""
        return f"{self.first} {self.last}" if self.first else self.last


def parse_person_list(value: str, single_names: bool = True) -> list[PersonName]:
    """`single_names=False` rejects comma-less entries instead of reading
    them as one-name people, for sources where "Jane Smith" is far more
    likely an unsplit full name (the CCV import)."""
    people = []
    for chunk in value.split(";"):
        chunk = chunk.strip()
        if not chunk:
            raise InvalidPersonListError(
                f"Empty entry in person list: {value!r}"
            )
        if single_names and "," not in chunk:
            people.append(PersonName(last=chunk, first=""))
            continue
        match = _PERSON_PATTERN.match(chunk)
        if not match:
            raise InvalidPersonListError(
                f"Not a valid 'Last, First' entry: {chunk!r} (in {value!r})"
            )
        last = match.group("last").strip()
        first = match.group("first").strip()
        if not last or not first:
            raise InvalidPersonListError(
                f"Not a valid 'Last, First' entry: {chunk!r} (in {value!r})"
            )
        people.append(PersonName(last=last, first=first))
    return people


@dataclass
class NameOption:
    """One way to store a typed name."""
    value: str
    family: str | None  # None: kept exactly as written


def name_options(text: str) -> list[NameOption]:
    """The ways to read one typed name, the likeliest first. A name with a
    comma or of a single word has only one; "Rosa Sample" could put its
    family name last, or be written as is (a stage name, a name whose
    family name comes first)."""
    text = " ".join(text.split())
    if not text:
        return []
    if ";" in text:
        raise InvalidPersonListError(f"One name at a time, without ';': {text!r}")
    if "," in text:
        [person] = parse_person_list(text)
        return [NameOption(f"{person.last}, {person.first}", person.last)]
    words = text.split()
    splits = [(" ".join(words[i:]), " ".join(words[:i])) for i in range(len(words) - 1, 0, -1)]
    return [NameOption(f"{last}, {first}", last) for last, first in splits] + [NameOption(text, None)]
