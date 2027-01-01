"""The shapes the AI must answer in, and the finished result."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Dish = Literal[
    "cookies", "brownies_bars", "cake", "cheesecake_custard", "muffins_quick_bread", "biscuits_scones",
    "pancakes_waffles", "pie_pastry", "choux", "crumble_cobbler", "sauce_gravy_soup", "breaded_fried",
    "battered_fried", "pasta_dish", "casserole", "savory_main", "no_bake_dessert", "yeast_bread", "pizza",
    "fresh_pasta", "other",
]  # fmt: skip
# The finer kind of dish, so a rule can fit angel food cake and not layer cake.
Style = Literal[
    "layer_cake", "bundt_pound", "angel_chiffon", "sponge", "cupcakes", "sheet_cake",
    "drop_cookie", "rolled_cookie", "single_crust", "double_crust",
    "creamy", "cheesy", "layered", "make_ahead", "ground_meat", "steak_roast",
    "loaf", "rolls", "filled_rolls", "egg_pasta", "filled_pasta",
]  # fmt: skip
Need = Literal[
    "flour_structure", "thickener", "breading", "pasta", "eggs", "dairy", "oats", "meat", "hidden_gluten"
]
Method = Literal["oven", "air_fryer", "stovetop", "slow_cooker", "none"]

# What to put in each field of an Analysis, for whichever AI fills it in.
MEANINGS = {
    "dish": """\
the closest category. Bread and rolls raised with yeast are yeast_bread. Homemade noodles are
  fresh_pasta. Anything baked in a dish with a sauce or custard is casserole. Food dipped in wet batter and fried
  is battered_fried, and crumb or flour coatings are breaded_fried. Cornbread and baked doughnuts are
  muffins_quick_bread. Yeast doughnuts, croissants and laminated doughs are other. A savory dish that fits nothing
  else is savory_main.""",
    "styles": """\
every finer kind that clearly applies, or an empty list. make_ahead only when the recipe is meant to be
  frozen. filled_rolls for a yeast dough rolled around a filling, such as cinnamon rolls. single_crust when a pie
  or tart has no top crust.""",
    "needs": """\
what matters in this recipe. flour_structure when wheat flour builds the baked item, thickener when it
  only thickens a liquid, breading when it coats food, pasta for dried pasta, hidden_gluten for soy sauce, malt,
  beer and similar. eggs, dairy, meat (fish too) and oats whenever the recipe has any.""",
    "method": "the main way it is cooked. oven_fahrenheit: the oven temperature in °F, or 0.",
    "eggs_are_the_structure": """\
true for angel food cake, souffle, custard, quiche, meringue, choux, fresh egg pasta and
  similar.""",
    "ingredients": "every ingredient line, in order, one item each, copied as written.",
    "servings": """\
how many people it feeds. pieces: how many countable pieces it makes, such as 12 muffins or 1 loaf, or
  0 when it is portioned from a dish. piece_name: the plural name of those pieces. Estimate anything it doesn't
  say.""",
    "pan": 'the id from PANS closest to the pan the recipe uses, or "" when there is none or nothing is close.',
    "pan_count": "how many of that pan the recipe uses at once, such as 2 for a two-layer cake. Otherwise 1.",
    "volume_cups": """\
the total volume, in US cups, of the batter, dough or filling that goes into the pans or pot, before
  cooking. Work it out from the ingredients.""",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Analysis(Strict):
    """What the recipe is, and what its ingredients do."""

    is_recipe: bool
    title: str
    dish: Dish
    styles: list[Style]
    needs: list[Need]
    method: Method
    oven_fahrenheit: int
    egg_count: int
    eggs_are_the_structure: bool
    ingredients: list[str]
    servings: int
    pieces: int
    piece_name: str
    pan: str
    pan_count: int
    volume_cups: float


class Ingredient(Strict):
    text: str
    source_line: int
    changed: bool
    was: str
    why: str
    rules: list[str]
    brand: str


class Removed(Strict):
    source_line: int
    why: str
    rules: list[str]


class Use(Strict):
    """How much of one listed ingredient a step uses."""

    ingredient: int
    amount: str


class Step(Strict):
    text: str
    uses: list[Use]
    changed: bool
    why: str
    rules: list[str]


class Choice(Strict):
    """Something the cook asked for that had to change."""

    asked: str
    used: str
    why: str


class Conversion(Strict):
    """The rewritten recipe."""

    can_convert: bool
    cannot_reason: str
    title: str
    makes: str
    servings: int
    pieces: int
    pan: str
    twist: str
    tools: list[str]
    choices: list[Choice]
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
    fancy: bool = False
    recipe: Conversion | None = None
    message: str = ""
    problems: list[str] = []
    reminders: list[str] = []
    sources: dict[str, list[tuple[str, str]]] = {}
    changes: list[Choice] = []
    size_notes: list[str] = []
    cautions: list[str] = []
    brands: dict[str, str] = {}
