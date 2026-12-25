"""Reads kitchen amounts, so the app can check the AI's arithmetic."""

import re
from dataclasses import dataclass

SYMBOLS = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅓": " 1/3", "⅔": " 2/3", "⅛": " 1/8", "–": "-", "⁄": "/"}
NUMBER = re.compile(
    r"\s*(?:about |around )?(\d+(?:\.\d+)?)(?:\s*/\s*(\d+))?(?:\s+(\d+)\s*/\s*(\d+))?", re.IGNORECASE
)
# Each unit as a share of one base unit, so 3 tsp and 1 tbsp compare as equal.
UNITS: dict[str, dict[str, float]] = {
    "volume": {
        "tsp": 1,
        "teaspoon": 1,
        "tbsp": 3,
        "tablespoon": 3,
        "cup": 48,
        "pint": 96,
        "quart": 192,
        "stick": 24,
    },
    "weight": {"g": 1, "gram": 1, "kg": 1000, "oz": 28.35, "ounce": 28.35, "lb": 453.6, "pound": 453.6},
    "liquid": {"ml": 1, "l": 1000, "liter": 1000},
}


@dataclass(frozen=True)
class Amount:
    value: float
    kind: str  # volume, weight, liquid, or count for things such as "2 eggs"


def plain(text: str) -> str:
    """ "2½  Cups" becomes "2 1/2 cups"."""
    for symbol, words in SYMBOLS.items():
        text = text.replace(symbol, words)
    return re.sub(r"\s+", " ", text).strip().lower()


def read(text: str) -> Amount | None:
    """The amount a line starts with, or None when it doesn't start with one."""
    text = plain(text)
    match = NUMBER.match(text)
    if not match:
        return None
    value = float(match[1]) / (float(match[2]) or 1) if match[2] else float(match[1])
    if match[3] and float(match[4]):
        value += float(match[3]) / float(match[4])
    # A range such as "2 to 3 tbsp" counts as its lower end.
    rest = re.sub(r"^\s*(?:-|to)\s*\d+(?:\s*/\s*\d+)?(?:\s+\d+/\d+)?", "", text[match.end() :])
    unit = re.match(r"\s*-?([a-z]+)", rest)
    name = unit[1] if unit else ""
    for kind, sizes in UNITS.items():
        for form in (name, name.removesuffix("s")):
            if form in sizes:
                # "1 cup plus 2 tbsp" is one amount.
                more = re.match(r"\s*(?:plus|and|\+)\s*(?=\d)", rest[unit.end() :]) if unit else None
                extra = read(rest[unit.end() + more.end() :]) if unit and more else None
                added = extra.value if extra and extra.kind == kind else 0
                return Amount(value * sizes[form] + added, kind)
    return Amount(value, "count")
