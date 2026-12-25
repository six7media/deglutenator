from pathlib import Path
from typing import Any

import pytest

from deglutenator.knowledge import Knowledge
from deglutenator.schemas import Analysis, Conversion

ROOT = Path(__file__).parent.parent


@pytest.fixture
def knowledge() -> Knowledge:
    return Knowledge(ROOT / "knowledge")


def analysis(**changes: Any) -> Analysis:
    base: dict[str, Any] = {
        "is_recipe": True,
        "title": "Muffins",
        "dish": "muffins_quick_bread",
        "needs": ["flour_structure", "eggs", "dairy"],
        "method": "oven",
        "oven_fahrenheit": 375,
        "egg_count": 2,
        "eggs_are_the_structure": False,
        "ingredients": ["2 cups flour", "2 eggs", "1/2 cup butter"],
    }
    return Analysis.model_validate({**base, **changes})


def item(text: str, line: int = -1, changed: bool = False, **more: Any) -> dict[str, Any]:
    return {"text": text, "source_line": line, "changed": changed, "was": "", "why": "", "rules": [], **more}


def step(text: str) -> dict[str, Any]:
    return {"text": text, "changed": False, "why": "", "rules": []}


GOOD = [
    item("2 cups (280 g) gluten-free flour blend with xanthan gum", 0, True, rules=["blend-one-to-one"]),
    item("2 eggs", 1),
    item("1/2 cup butter, melted", 2),
]


def recipe(**changes: Any) -> Conversion:
    base: dict[str, Any] = {
        "can_convert": True,
        "cannot_reason": "",
        "title": "Muffins",
        "makes": "12",
        "method": "oven",
        "fahrenheit": 375,
        "time": "25 minutes",
        "ingredients": GOOD,
        "removed": [],
        "steps": [step("Mix the flour, eggs and butter."), step("Bake for 25 minutes.")],
        "notes": [],
    }
    return Conversion.model_validate({**base, **changes})
