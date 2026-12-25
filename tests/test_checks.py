from typing import Any

import pytest

from deglutenator import amounts, checks
from deglutenator.knowledge import Knowledge
from deglutenator.pans import Plan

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


@pytest.mark.parametrize(
    ("text", "value", "kind"),
    [
        ("2 1/2 cups (350 g) flour", 120, "volume"),
        ("1½ tbsp sugar", 4.5, "volume"),
        ("1/4 tsp salt", 0.25, "volume"),
        ("2 to 3 tbsp water", 6, "volume"),
        ("1 1/2 lb beef", 680.4, "weight"),
        ("8 oz pasta", 226.8, "weight"),
        ("3 large eggs", 3, "count"),
    ],
)
def test_amounts_are_read(text: str, value: float, kind: str) -> None:
    got = amounts.read(text)
    assert got and got.kind == kind and got.value == pytest.approx(value)


def test_lines_without_an_amount_are_left_alone() -> None:
    assert amounts.read("Salt, to taste") is None


def test_steps_must_carry_amounts_that_add_up() -> None:
    assert checks.step_slips(recipe()) == []
    butter = step("Beat in 1/4 cup butter.", (2, "1/4 cup"))
    mix = step("Whisk 2 cups flour and 2 eggs.", (0, "2 cups"), (1, "2 eggs"))
    assert "add up" in checks.step_slips(recipe(steps=[mix, butter]))[0]
    assert checks.step_slips(recipe(steps=[mix, butter, butter])) == []
    assert "No step says" in checks.step_slips(recipe(steps=[mix]))[0]
    hidden = step("Beat in the butter.", (2, "1/2 cup"))
    assert "should say" in checks.step_slips(recipe(steps=[mix, hidden]))[0]


def test_a_resized_recipe_is_measured_against_the_original() -> None:
    double = Plan(scale=2, servings=24, pieces=24)
    slips = " ".join(checks.size_slips(recipe(), analysis(), double))
    assert "1/2 cup butter, melted" in slips and "24 pieces" in slips
    bigger = [item("4 cups gluten-free flour blend", 0, True), item("4 eggs", 1), item("1 cup butter", 2)]
    assert checks.size_slips(recipe(ingredients=bigger, servings=24, pieces=24), analysis(), double) == []


def test_a_split_amount_is_one_amount() -> None:
    cup = amounts.read("1 cup")
    assert cup and cup.value == 48
    for text, spoons in (("1 cup plus 2 tbsp (166 g) flour", 54), ("2 tbsp flaxseed plus 6 tbsp water", 6)):
        got = amounts.read(text)
        assert got and got.value == spoons
