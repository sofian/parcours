"""Comparing texts the way people do when they look something up."""

import unicodedata

# Letters with no accent to take off, and the curly apostrophe.
PLAIN_LETTERS = str.maketrans({"œ": "oe", "æ": "ae", "ø": "o", "ł": "l", "ß": "ss", "đ": "d", "ð": "d", "þ": "th", "ı": "i", "’": "'"})


def fold(text: str | None) -> str:
    """`text` without case, accents or outer spaces: two texts with the
    same one are the same thing typed differently."""
    text = unicodedata.normalize("NFKD", (text or "").strip().lower().translate(PLAIN_LETTERS))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()
