from typing import Any

import pytest

from deglutenator import checks
from deglutenator.knowledge import Knowledge

from .conftest import GOOD, analysis, item, recipe, step

RULES = {"blend-one-to-one"}


def found(knowledge: Knowledge, vegan: bool = False, method: str = "oven", **changes: Any) -> str:
    made = recipe(method=method, **changes)
    return "\n".join(checks.problems(made, analysis(), knowledge.checks, vegan, method, RULES))


def test_a_good_recipe_passes(knowledge: Knowledge) -> None:
    assert found(knowledge) == ""


@pytest.mark.parametrize(
    "text",
    [
        "1 cup all-purpose flour",
        "2 tbsp soy sauce",
        "1 cup panko",
        "12 oz stout beer",
        "1 cup rolled oats",
        "1 tbsp malt vinegar",
        "1 cup barley",
        "8 oz spaghetti",
        "1 cup not gluten-free flour",
        "2 cups gluten-free flour, plus flour for dusting",
        "4 flour tortillas",
        "1 cup bread crumbs",
        "2 cups Flour",
    ],
)
def test_gluten_is_caught(knowledge: Knowledge, text: str) -> None:
    assert "gluten" in found(knowledge, ingredients=[*GOOD, item(text)])


@pytest.mark.parametrize(
    "text",
    [
        "1 cup gluten-free rolled oats",
        "2 tbsp gluten-free tamari",
        "1 cup rice flour",
        "8 oz gluten-free spaghetti",
        "1/2 cup buckwheat flour",
        "2 tbsp cornstarch",
        "1 cup gluten-free panko",
        "4 corn tortillas",
        "1 cup oat milk",
    ],
)
def test_safe_ingredients_pass(knowledge: Knowledge, text: str) -> None:
    ignored = "oat milk" in text
    result = found(knowledge, ingredients=[*GOOD, item(text)])
    assert ("oat" in result) if ignored else result == ""


@pytest.mark.parametrize(
    "text",
    [
        "2 eggs",
        "1 cup milk",
        "1/2 cup butter",
        "1 tbsp honey",
        "1 cup heavy cream",
        "2 cups chicken broth",
        "1 tbsp worcestershire sauce",
        "1 cup milk chocolate and almonds",
        "1 cup parmesan",
        "2 egg yolks",
    ],
)
def test_animal_products_are_caught_when_vegan(knowledge: Knowledge, text: str) -> None:
    assert "animal" in found(knowledge, vegan=True, ingredients=[GOOD[0], item(text)])


@pytest.mark.parametrize(
    "text",
    [
        "1 cup unsweetened soy milk",
        "1/2 cup vegan butter",
        "2 tbsp peanut butter",
        "1 eggplant",
        "1 cup coconut cream",
        "1/2 tsp cream of tartar",
        "1 cup butternut squash",
        "6 tbsp aquafaba",
    ],
)
def test_vegan_ingredients_pass(knowledge: Knowledge, text: str) -> None:
    assert "animal" not in found(knowledge, vegan=True, ingredients=[GOOD[0], item(text)])


def test_steps_cannot_bring_gluten_back(knowledge: Knowledge) -> None:
    assert "soy sauce" in found(knowledge, steps=[step("Stir in the soy sauce.")])
    assert found(knowledge, steps=[step("Drop the cookies onto a cookie sheet with the flour.")]) == ""


def test_every_original_ingredient_is_accounted_for(knowledge: Knowledge) -> None:
    assert '"1/2 cup butter" from the original is missing' in found(knowledge, ingredients=GOOD[:2])


def test_unknown_rules_and_odd_numbers_are_caught(knowledge: Knowledge) -> None:
    assert "wasn't one of the rules" in found(
        knowledge, ingredients=[*GOOD, item("1 tsp salt", rules=["made-up"])]
    )
    assert "believable" in found(knowledge, fahrenheit=900)
    assert "air fryer" in found(knowledge, method="air_fryer", fahrenheit=390)
    assert found(knowledge, method="air_fryer", fahrenheit=350) == ""


def test_xanthan_gum_is_bounded(knowledge: Knowledge) -> None:
    assert "twice" in found(knowledge, ingredients=[*GOOD, item("1/2 tsp xanthan gum")])
    plain = [item("2 cups gluten-free flour blend", 0), *GOOD[1:]]
    assert "too much" in found(knowledge, ingredients=[*plain, item("2 tbsp xanthan gum")])
    assert found(knowledge, ingredients=[*plain, item("1 1/2 tsp xanthan gum")]) == ""


def test_reminders_cover_labels_and_safe_temperatures(knowledge: Knowledge) -> None:
    tips = " ".join(
        checks.reminders(recipe(ingredients=[item("1 lb chicken"), item("1 tsp baking powder")]), knowledge.checks)
    )
    assert "165°F" in tips and "baking powder" in tips
