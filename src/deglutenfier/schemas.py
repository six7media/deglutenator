"""The shapes the AI must answer in, and the finished result."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Dish = Literal[
    "cookies", "cake", "muffins_quick_bread", "pancakes_waffles", "pie_pastry", "sauce_gravy_soup",
    "breaded_fried", "pasta_dish", "savory_main", "no_bake_dessert", "yeast_bread", "pizza", "fresh_pasta",
    "other",
]  # fmt: skip
Need = Literal[
    "flour_structure", "thickener", "breading", "pasta", "eggs", "dairy", "oats", "meat", "hidden_gluten"
]
Method = Literal["oven", "air_fryer", "stovetop", "slow_cooker", "none"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Analysis(Strict):
    """What the recipe is, and what its ingredients do."""

    is_recipe: bool
    title: str
    dish: Dish
    needs: list[Need]
    method: Method
    oven_fahrenheit: int
    egg_count: int
    eggs_are_the_structure: bool
    ingredients: list[str]


class Ingredient(Strict):
    text: str
    source_line: int
    changed: bool
    was: str
    why: str
    rules: list[str]


class Removed(Strict):
    source_line: int
    why: str
    rules: list[str]


class Step(Strict):
    text: str
    changed: bool
    why: str
    rules: list[str]


class Conversion(Strict):
    """The rewritten recipe."""

    can_convert: bool
    cannot_reason: str
    title: str
    makes: str
    method: Method
    fahrenheit: int
    time: str
    ingredients: list[Ingredient]
    removed: list[Removed]
    steps: list[Step]
    notes: list[str]

    def cited(self) -> set[str]:
        """The ids of every rule the recipe says it used."""
        groups = (
            [i.rules for i in self.ingredients] + [r.rules for r in self.removed] + [s.rules for s in self.steps]
        )
        return {rule for group in groups for rule in group}


class Transcript(Strict):
    is_recipe: bool
    text: str
    unsure: list[str]


class Result(BaseModel):
    """What the page shows: either a checked recipe or the reason there isn't one."""

    ok: bool
    vegan: bool
    recipe: Conversion | None = None
    message: str = ""
    problems: list[str] = []
    reminders: list[str] = []
    sources: dict[str, list[tuple[str, str]]] = {}
