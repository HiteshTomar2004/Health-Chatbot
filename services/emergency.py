import re


EMERGENCY_PATTERNS = [
    r"\bseizure\b",
    r"\bnot breathing\b",
    r"\bdifficulty breathing\b",
    r"\bcan't breathe\b",
    r"\bcannot breathe\b",
    r"\bchest pain(s)?\b",
    r"\bunconscious\b",
    r"\bfaint(ing)?\b",
    r"\bheavy bleeding\b",
    r"\bstroke\b",
    r"\bloss of consciousness\b",
    r"\bsevere pain\b",
    r"\bcollapse\b",
    r"\bdying\b",
    r"\bemergency\b",
    r"\burgent\b",
    r"\bneed (an )?ambulance\b",
    r"\bcall (an )?ambulance\b",
    r"\bneed help (now|immediately|urgent|urgently)\b",
]


def is_emergency_message(text: str) -> bool:
    """Return True when text contains a strong emergency red-flag phrase."""
    if not text:
        return False

    normalized_text = text.lower()
    for pattern in EMERGENCY_PATTERNS:
        if re.search(pattern, normalized_text):
            return True
    return False


def emergency_guidance_response() -> str:
    """Return a consistent emergency safety response."""
    return (
        "This may be an emergency. Please call emergency services "
        "(102/108/911) immediately or go to the nearest emergency room. "
        "If possible, stay with the patient and do not delay care."
    )
