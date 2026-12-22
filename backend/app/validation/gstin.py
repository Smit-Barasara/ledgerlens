"""Pure Indian GSTIN validation per docs/PRD.md section 11."""

import re

GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

VALID_STATE_CODES: frozenset[str] = frozenset(
    {f"{code:02d}" for code in range(1, 25)}
    | {"25", "26", "27", "28"}
    | {f"{code:02d}" for code in range(29, 39)}
    | {"97"}
)

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normalise_gstin(raw: str) -> str:
    return "".join(raw.split()).upper()


def compute_gstin_check_char(first_14: str) -> str:
    total = 0
    for idx, ch in enumerate(first_14):
        value = _ALPHABET.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        product = value * factor
        total += product // 36 + product % 36
    check_value = (36 - total % 36) % 36
    return _ALPHABET[check_value]


def is_valid_gstin(raw: str) -> bool:
    gstin = normalise_gstin(raw)
    if not GSTIN_PATTERN.match(gstin):
        return False
    if gstin[:2] not in VALID_STATE_CODES:
        return False
    return gstin[14] == compute_gstin_check_char(gstin[:14])
