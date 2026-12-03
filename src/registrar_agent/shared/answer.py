"""Final clean-up of reply text: answers, not apologies."""

import re

# Whole apology sentences ("I apologize for the confusion.") and apology
# openers ("I'm sorry, but ...", "Unfortunately, ...") anywhere in the text.
_APOLOGY_SENTENCE = re.compile(
    r"(?:(?<=^)|(?<=[.!?]\s)|(?<=\n))\s*(?:I(?:'m| am)\s+(?:so\s+|very\s+|really\s+)?sorry|"
    r"Sorry|I\s+apologi[sz]e|(?:My\s+)?apologies)\b[^.!?\n]*(?:for|about)\b[^.!?\n]*[.!?]\s*",
    re.I)
_APOLOGY_OPENER = re.compile(
    r"(?:(?<=^)|(?<=[.!?]\s)|(?<=\n))\s*(?:(?:I(?:'m| am)\s+(?:so\s+|very\s+|really\s+)?sorry|"
    r"Sorry|I\s+apologi[sz]e|(?:My\s+)?apologies)(?:,|\.|!)?\s*(?:but\s*,?\s*)?|"
    r"Unfortunately,?\s+)",
    re.I)


def without_apologies(text: str) -> str:
    """Remove apology phrases while keeping the facts around them."""
    if not text:
        return text
    cleaned = _APOLOGY_SENTENCE.sub("", text)
    cleaned = _APOLOGY_OPENER.sub(" ", cleaned)
    # Capitalise sentence starts that lost their opener ("but you can ..." -> "You can ...").
    cleaned = re.sub(r"(^|[.!?]\s+|\n)\s*([a-z])", lambda m: m.group(1) + m.group(2).upper(),
                     cleaned.strip())
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip() or text.strip()
