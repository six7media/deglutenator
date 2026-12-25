import asyncio
from typing import Any

from pydantic import BaseModel

from deglutenator import engine
from deglutenator.knowledge import Knowledge
from deglutenator.schemas import Result
from deglutenator.wishes import Wishes

from .conftest import GOOD, MIX, analysis, item, recipe, step

USED = ((0, "2 cups"), (1, "2 eggs"), (2, "1/2 cup"))


class Fake:
    """Gives prepared answers in order and remembers what it was asked."""

    def __init__(self, *answers: BaseModel) -> None:
        self.answers = list(answers)
        self.asked: list[list[dict[str, str]]] = []
        self.told: list[str] = []

    async def ask(self, instructions: str, content: list[dict[str, str]], answer: type[Any]) -> Any:
        self.asked.append(content)
        self.told.append(instructions)
        got = self.answers.pop(0)
        assert isinstance(got, answer)
        return got


def run(knowledge: Knowledge, model: Fake, text: str = "Muffins", **wishes: Any) -> Result:
    return asyncio.run(engine.convert(model, knowledge, text, Wishes(**wishes)))


def test_a_checked_recipe_comes_back_with_its_sources(knowledge: Knowledge) -> None:
    result = run(knowledge, Fake(analysis(), recipe()))
    assert result.ok and result.sources["blend-one-to-one"][0][0] == "King Arthur Baking"


def test_a_failed_check_is_retried_once_with_the_problem(knowledge: Knowledge) -> None:
    bad = recipe(ingredients=[item("2 cups flour", 0), *GOOD[1:]])
    model = Fake(analysis(), bad, recipe())
    assert run(knowledge, model).ok
    assert "may contain gluten" in model.asked[2][-1]["text"]


def test_a_recipe_that_keeps_failing_is_never_shown(knowledge: Knowledge) -> None:
    bad = recipe(ingredients=[item("2 cups flour", 0), *GOOD[1:]])
    result = run(knowledge, Fake(analysis(), bad, bad))
    assert not result.ok and result.recipe is None and result.problems


def test_it_declines_instead_of_guessing(knowledge: Knowledge) -> None:
    assert "won't guess" in run(knowledge, Fake(analysis(dish="other"))).message
    assert "vegan" in run(knowledge, Fake(analysis(eggs_are_the_structure=True)), vegan=True).message
    assert "couldn't find a recipe" in run(knowledge, Fake(analysis(is_recipe=False))).message


def test_eggs_are_noticed_even_when_the_ai_forgets(knowledge: Knowledge) -> None:
    """Without this, the vegan egg rules never reach the AI and it turns the recipe down."""
    model = Fake(analysis(needs=["flour_structure"]), recipe(can_convert=False))
    run(knowledge, model, vegan=True)
    assert all(rule in model.asked[1][0]["text"] for rule in ("vegan-egg-binder", "vegan-butter"))


def test_text_problems_are_caught_before_any_request(knowledge: Knowledge) -> None:
    for text in ("  ", "x" * 12_001, "[unclear] cups flour"):
        assert not run(knowledge, Fake(), text=text).ok


def test_the_style_guide_reaches_the_ai(knowledge: Knowledge) -> None:
    model = Fake(analysis(), recipe())
    run(knowledge, model)
    assert "amount first" in knowledge.style and model.told[1].endswith(knowledge.style)


def test_a_method_that_cannot_work_is_swapped_and_explained(knowledge: Knowledge) -> None:
    result = run(knowledge, Fake(analysis(), recipe()), method="slow_cooker")
    assert result.ok and (result.changes[0].asked, result.changes[0].used) == ("a slow cooker", "the oven")


def test_an_impossible_pan_is_swapped_before_the_ai_writes(knowledge: Knowledge) -> None:
    model = Fake(analysis(), recipe())
    result = run(knowledge, model, pan="pizza-12")
    assert result.changes[0].asked == "12-inch pizza pan" and "muffin" in result.changes[0].used
    assert '"use": "a 12-cup muffin tin"' in model.asked[1][0]["text"]


def test_a_missing_amount_is_fixed_or_shown_with_a_warning(knowledge: Knowledge) -> None:
    vague = recipe(steps=[step("Mix everything."), step("Bake for 25 minutes.")])
    model = Fake(analysis(), vague, recipe())
    assert not run(knowledge, model).cautions and "how much" in model.asked[2][-1]["text"]
    shown = run(knowledge, Fake(analysis(), vague, vague))
    assert shown.ok and len(shown.cautions) == 3


def test_a_safe_first_version_beats_an_unsafe_second_one(knowledge: Knowledge) -> None:
    vague = recipe(title="First", steps=[step("Mix everything.")])
    unsafe = recipe(ingredients=[item("2 cups flour", 0), *GOOD[1:]])
    result = run(knowledge, Fake(analysis(), vague, unsafe))
    assert result.ok and result.recipe and result.recipe.title == "First"


def test_only_known_brands_are_named(knowledge: Knowledge) -> None:
    good = "Bob's Red Mill Gluten Free 1-to-1 Baking Flour"
    made = recipe(ingredients=[{**GOOD[0], "brand": good}, {**GOOD[1], "brand": "Acme Eggs"}, GOOD[2]])
    result = run(knowledge, Fake(analysis(), made))
    assert list(result.brands) == [good] and result.recipe and result.recipe.ingredients[1].brand == ""


def test_a_flour_weight_follows_the_brand(knowledge: Knowledge) -> None:
    """1 cup of Bob's weighs 148 g and 1 cup of King Arthur's 120 g, so one guess can't fit both."""
    bobs = "Bob's Red Mill Gluten Free 1-to-1 Baking Flour"
    light = item("2 cups (240 g) gluten-free flour blend with xanthan gum", 0, True, brand=bobs)
    steps = [step("Whisk 2 cups (240 g) flour blend, 2 eggs and 1/2 cup butter.", *USED), step("Bake 25 minutes.")]
    result = run(knowledge, Fake(analysis(), recipe(ingredients=[light, *GOOD[1:]], steps=steps)))
    assert result.recipe and "(296 g)" in result.recipe.ingredients[0].text
    assert "(296 g)" in result.recipe.steps[0].text
    split = {**light, "text": "1 cup plus 2 tbsp (166 g) gluten-free flour blend with xanthan gum"}
    made = recipe(ingredients=[split, *GOOD[1:]])
    result = run(knowledge, Fake(analysis(), made, made))
    assert result.recipe and "(166 g)" in result.recipe.ingredients[0].text


def test_a_wheat_starch_flour_brings_its_allergy_warning(knowledge: Knowledge) -> None:
    made = recipe(ingredients=[{**GOOD[0], "brand": "Caputo Fioreglut", "rules": []}, *GOOD[1:]])
    result = run(knowledge, Fake(analysis(dish="pizza", pan="", volume_cups=0), made))
    assert any("wheat allergy" in tip for tip in result.reminders)


def test_fancy_is_only_there_when_asked_for(knowledge: Knowledge) -> None:
    made = recipe(twist="Brown butter and miso.", tools=["Kitchen torch"])
    plain, fancy = Fake(analysis(), made.model_copy(deep=True)), Fake(analysis(), made)
    result = run(knowledge, plain)
    assert result.recipe and not result.recipe.twist and not result.recipe.tools
    assert "fancy-brown-butter" not in plain.asked[1][0]["text"] and knowledge.fancy not in plain.told[1]
    result = run(knowledge, fancy, fancy=True)
    assert result.recipe and result.recipe.tools and knowledge.fancy in fancy.told[1]
    assert "fancy-brown-butter" in fancy.asked[1][0]["text"]


def test_the_ai_can_add_its_own_swap_for_an_unknown_dish(knowledge: Knowledge) -> None:
    swap = {"asked": "a paper bag", "used": "a muffin tin", "why": "Paper burns."}
    model = Fake(analysis(), recipe(choices=[swap], steps=[MIX]))
    result = run(knowledge, model, pan="other", pan_other="a paper bag")
    assert result.changes[0].used == "a muffin tin" and "a paper bag" in model.asked[1][0]["text"]
