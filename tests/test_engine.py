import asyncio
from typing import Any

from pydantic import BaseModel

from deglutenator import engine
from deglutenator.knowledge import Knowledge
from deglutenator.schemas import Result

from .conftest import GOOD, analysis, item, recipe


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


def run(
    knowledge: Knowledge, model: Fake, vegan: bool = False, method: str = "same", text: str = "Muffins"
) -> Result:
    return asyncio.run(engine.convert(model, knowledge, text, vegan, method))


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
    assert "won't guess" in run(knowledge, Fake(analysis(dish="yeast_bread"))).message
    assert "vegan" in run(knowledge, Fake(analysis(eggs_are_the_structure=True)), vegan=True).message
    assert "cooking method" in run(knowledge, Fake(analysis()), method="slow_cooker").message
    assert "couldn't find a recipe" in run(knowledge, Fake(analysis(is_recipe=False))).message


def test_text_problems_are_caught_before_any_request(knowledge: Knowledge) -> None:
    for text in ("  ", "x" * 12_001, "[unclear] cups flour"):
        assert not run(knowledge, Fake(), text=text).ok


def test_the_style_guide_reaches_the_ai(knowledge: Knowledge) -> None:
    model = Fake(analysis(), recipe())
    run(knowledge, model)
    assert "amount first" in knowledge.style and model.told[1].endswith(knowledge.style)
