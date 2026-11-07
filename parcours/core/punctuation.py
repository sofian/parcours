"""Typographic clean-up shared by view templates and citations."""

import re

# Markup and closing quotes that can sit between a title and the period a
# template or citation style puts after it.
_CLOSERS = r"(?:\*|_|”|’|»| »| »)"

# "Title.." — a lone end mark followed by a period (an ellipsis is left alone).
_BARE = re.compile(r"(?<!\.)([.?!])\.(?!\.)")
# "*Title.*." / "“Why?”." — the same, with markup or a closing quote between.
_WRAPPED = re.compile(rf"([.?!…])({_CLOSERS}+)\.(?!\.)")


def collapse_doubled_periods(text: str) -> str:
    """Drops a period added right after text that already ends with `.`,
    `?` or `!` (a title such as "for the sleepers in that quiet earth."),
    the way style guides do."""
    text = _WRAPPED.sub(r"\1\2", text)
    return _BARE.sub(r"\1", text)
