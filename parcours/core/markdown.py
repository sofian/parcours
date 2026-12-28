"""Composes a profile as one plain Markdown file, for `parco build
--format markdown`: headings per section, one self-contained line per
entry, easy for an AI model to read whole or in chunks (see SPECS.md,
"Output formats"). Core layer: returns the text, never writes it."""

import datetime
import re
from pathlib import Path

from .build import resolve_sections
from .identity import load_identity, resolve_identity
from .profiles import Profile
from .text_format import format_entry_line, strip_markup

# Not `str.split()`, which would also eat French non-breaking spaces.
_LINE_BREAKS = re.compile(r"\s*[\r\n]+\s*")
# What a blank row can still get from its template and sentence ending ("****.").
_LEFTOVERS = re.compile(r"[\s*_.,;:–—-]+")


def _one_line(text: str) -> str:
    return _LINE_BREAKS.sub(" ", text).strip()


def _bullets(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)


def _header_blocks(cv: dict, profile: Profile, generated_on: datetime.date) -> list[str]:
    """Name, headline, contact details, then the output name and date. No
    words of its own, so nothing here needs translating."""
    blocks = [f"# {cv['name']}"]
    if cv.get("headline"):
        blocks.append(_one_line(cv["headline"]))
    contacts = [str(cv[key]) for key in ("email", "phone", "website") if cv.get(key)]
    if contacts:
        blocks.append(_bullets(contacts))
    blocks.append(f"`{profile.output}` · {generated_on.isoformat()}")
    return blocks


def _section_blocks(title: str, entries: list[dict], language: str) -> list[str]:
    blocks = [f"## {title}"]
    lines: list[str] = []

    def flush():
        if lines:
            blocks.append(_bullets(lines))
            lines.clear()

    for entry in entries:
        if entry.get("subsection"):
            flush()
            blocks.append(f"### {strip_markup(entry['name'])}")
            continue
        line = _one_line(entry["citation"] if "citation" in entry else format_entry_line(entry, language))
        if line and not _LEFTOVERS.fullmatch(line):
            lines.append(line)
    flush()
    return blocks


def build_markdown(data_dir: Path, profile: Profile, generated_on: datetime.date) -> str:
    """The whole CV as Markdown: the same entries in the same order as the
    RenderCV formats, all of the profile's settings applied."""
    language = profile.meta["language"]
    identity = load_identity(data_dir / "identity.yaml")
    cv = resolve_identity(identity, profile.meta["identity_variant"], language)

    blocks = _header_blocks(cv, profile, generated_on)
    for title, entries in resolve_sections(data_dir, profile, citation_entries=True):
        blocks += _section_blocks(title, entries, language)
    return "\n\n".join(blocks) + "\n"
