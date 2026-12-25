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
        "styles": [],
        "needs": ["flour_structure", "eggs", "dairy"],
        "method": "oven",
        "oven_fahrenheit": 375,
        "egg_count": 2,
        "eggs_are_the_structure": False,
        "ingredients": ["2 cups flour", "2 eggs", "1/2 cup butter"],
        "servings": 12,
        "pieces": 12,
        "piece_name": "muffins",
        "pan": "muffin-12",
        "pan_count": 1,
        "volume_cups": 4,
    }
    return Analysis.model_validate({**base, **changes})


def item(text: str, line: int = -1, changed: bool = False, **more: Any) -> dict[str, Any]:
    return {
        "text": text,
        "source_line": line,
        "changed": changed,
        "was": "",
        "why": "",
        "rules": [],
        "brand": "",
        **more,
    }


def step(text: str, *uses: tuple[int, str]) -> dict[str, Any]:
    used = [{"ingredient": index, "amount": amount} for index, amount in uses]
    return {"text": text, "uses": used, "changed": False, "why": "", "rules": []}


MIX = step("Whisk 2 cups flour blend, 2 eggs and 1/2 cup butter.", (0, "2 cups"), (1, "2 eggs"), (2, "1/2 cup"))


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
        "makes": "12 muffins",
        "servings": 12,
        "pieces": 12,
        "pan": "a 12-cup muffin tin",
        "twist": "",
        "tools": [],
        "choices": [],
        "method": "oven",
        "fahrenheit": 375,
        "time": "25 minutes",
        "ingredients": GOOD,
        "removed": [],
        "steps": [MIX, step("Bake for 25 minutes.")],
        "notes": [],
    }
    return Conversion.model_validate({**base, **changes})
