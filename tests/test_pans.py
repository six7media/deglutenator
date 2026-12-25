from typing import Any

import pytest

from deglutenator.knowledge import METHODS, Knowledge
from deglutenator.pans import Plan
from deglutenator.wishes import Wishes

from .conftest import analysis


def plan(knowledge: Knowledge, method: str = "oven", wishes: dict[str, Any] | None = None, **recipe: Any) -> Plan:
    return knowledge.book.plan(analysis(**recipe), Wishes(**(wishes or {})), method)


CAKE: dict[str, Any] = {
    "dish": "cake", "styles": ["layer_cake"], "servings": 12, "pieces": 0, "piece_name": "", "pan": "round-9",
    "pan_count": 2, "volume_cups": 5, "egg_count": 3,
}  # fmt: skip


def test_nothing_changes_when_nothing_is_asked(knowledge: Knowledge) -> None:
    got = plan(knowledge)
    assert (got.scale, got.batches, got.pan, got.changes, got.notes) == (1, 1, "muffin-12", [], [])


def test_servings_and_pieces_set_the_scale(knowledge: Knowledge) -> None:
    assert plan(knowledge, wishes={"size": "pieces", "count": 18}).scale == 1.5
    got = plan(knowledge, wishes={"size": "servings", "count": 6}, **CAKE)
    assert got.scale == 0.5 and got.servings == 6


def test_a_huge_order_becomes_batches(knowledge: Knowledge) -> None:
    got = plan(knowledge, wishes={"size": "pieces", "count": 72})
    assert (got.batches, got.pieces, got.changes) == (2, 36, []) and "2 times" in got.notes[0]


def test_an_impossible_size_gets_the_nearest_one_that_works(knowledge: Knowledge) -> None:
    big = plan(knowledge, wishes={"size": "servings", "count": 900})
    assert big.batches == 8 and big.changes[0].asked == "900 servings" and "288" in big.changes[0].used
    tiny = plan(knowledge, wishes={"size": "pieces", "count": 1})
    assert tiny.scale == 0.25 and "half an egg" not in tiny.changes[0].why
    one_egg = plan(knowledge, wishes={"size": "pieces", "count": 1}, egg_count=1)
    assert one_egg.scale == 0.5 and "half an egg" in one_egg.changes[0].why


def test_pieces_of_a_casserole_become_servings(knowledge: Knowledge) -> None:
    got = plan(knowledge, wishes={"size": "pieces", "count": 24}, **CAKE)
    assert got.scale == 2 and got.changes[0].used == "24 servings"


def test_pieces_of_a_whole_cake_mean_slices(knowledge: Knowledge) -> None:
    whole = {**CAKE, "pieces": 1, "piece_name": "cakes"}
    got = plan(knowledge, wishes={"size": "pieces", "count": 24}, **whole)
    assert (got.scale, got.batches) == (2, 1) and "slices" in got.changes[0].why
    assert plan(knowledge, wishes={"size": "pieces", "count": 2}, **whole).changes == []


def test_a_cake_can_become_mini_cupcakes(knowledge: Knowledge) -> None:
    """Two 9-inch layers make about 72 minis, so 48 is about two-thirds of the recipe, not 48 cakes."""
    whole = {**CAKE, "pieces": 1, "piece_name": "cakes"}
    got = plan(knowledge, wishes={"size": "pieces", "count": 48, "pan": "mini-24"}, **whole)
    assert 0.6 < got.scale < 0.75 and (got.batches, got.changes) == (1, [])
    assert (got.pieces, got.piece_name, got.pan_text) == (48, "mini cupcakes", "two 24-cup mini muffin tins")
    all_of_it = plan(knowledge, wishes={"pan": "mini-24"}, **whole)
    assert 66 <= all_of_it.pieces <= 78 and all_of_it.pan_text.startswith("three")


def test_muffins_in_the_air_fryer_stay_muffins(knowledge: Knowledge) -> None:
    got = plan(knowledge, "air_fryer")
    assert (got.pan, got.pieces, got.piece_name) == ("air-cups", 12, "muffins")
    assert got.changes[0].asked == "the recipe's 12-cup muffin tin" and "2 rounds" in got.notes[0]


def test_a_smaller_batch_keeps_its_depth(knowledge: Knowledge) -> None:
    mac: dict[str, Any] = {
        "dish": "casserole",
        "servings": 6,
        "pieces": 0,
        "pan": "rect-13",
        "volume_cups": 12,
        "egg_count": 0,
    }
    got = plan(knowledge, wishes={"size": "half"}, **mac)
    assert got.pan == "square-8" and not got.changes and "as deep as the original" in got.notes[0]
    assert plan(knowledge, wishes={"size": "half"}, **CAKE).pan_text == "a 9-inch round cake pan"


def test_a_half_cheesecake_gets_a_smaller_springform(knowledge: Knowledge) -> None:
    whole = {**CAKE, "dish": "cheesecake_custard", "styles": [], "pan": "springform-9", "pan_count": 1}
    assert plan(knowledge, wishes={"size": "half"}, **{**whole, "volume_cups": 7.5}).pan == "springform-7"


def test_a_big_crisp_cooks_in_rounds_in_the_air_fryer(knowledge: Knowledge) -> None:
    crisp = {**CAKE, "dish": "crumble_cobbler", "styles": [], "pan": "square-8", "pan_count": 1, "volume_cups": 8}
    got = plan(knowledge, "air_fryer", **crisp)
    assert got.pan == "air-7" and "2 rounds" in got.notes[0]


def test_the_recipes_own_pans_are_trusted(knowledge: Knowledge) -> None:
    """A mounded pie holds more than its plate, and that isn't a reason to bake two."""
    pie: dict[str, Any] = {
        "dish": "pie_pastry",
        "servings": 8,
        "pieces": 1,
        "piece_name": "pies",
        "pan": "pie-9",
        "volume_cups": 8,
    }
    got = plan(knowledge, **pie)
    assert (got.pan_text, got.notes, got.changes) == ("a 9-inch pie plate", [], [])
    assert plan(knowledge, **CAKE).pan_text == "two 9-inch round cake pans"


def test_a_double_cake_gets_more_pans(knowledge: Knowledge) -> None:
    got = plan(knowledge, wishes={"size": "double"}, **CAKE)
    assert got.pan_text == "four 9-inch round cake pans" and "overflow" in got.notes[0]


@pytest.mark.parametrize(
    ("pan", "method", "recipe", "reason"),
    [
        ("pizza-12", "oven", CAKE, "wrong shape"),
        ("rect-13", "air_fryer", CAKE, "air fryers"),
        ("bundt", "oven", {**CAKE, "styles": ["angel_chiffon"], "volume_cups": 9}, "tube pan"),
        ("ramekin", "oven", {**CAKE, "volume_cups": 12}, "more than an oven holds"),
        ("rect-13", "oven", {**CAKE, "volume_cups": 2}, "too thin"),
        ("bundt", "stovetop", {**CAKE, "dish": "sauce_gravy_soup", "styles": []}, "stovetop"),
    ],
)
def test_a_bad_dish_is_swapped_for_one_that_fits(
    knowledge: Knowledge, pan: str, method: str, recipe: dict[str, Any], reason: str
) -> None:
    got = plan(knowledge, method, {"pan": pan}, **recipe)
    assert reason in got.changes[0].why and got.pan and got.pan != pan
    chosen = knowledge.book.get(got.pan)
    assert chosen and method in chosen.methods and (recipe["dish"] in chosen.dishes)


def test_every_dish_and_pan_ends_in_a_pan_that_suits(knowledge: Knowledge) -> None:
    """No mix of choices may end in a pan that is wrong for the dish."""
    for pan in knowledge.book.pans:
        for dish in knowledge.book.fill:
            for method in ("oven", "stovetop", "air_fryer"):
                for cups in (1, 5, 12, 25):
                    recipe = {**CAKE, "dish": dish, "styles": [], "volume_cups": cups}
                    got = plan(knowledge, method, {"pan": pan.id}, **recipe)
                    chosen = knowledge.book.get(got.pan)
                    assert chosen is None or (dish in chosen.dishes and method in chosen.methods)
                    assert chosen is not None or got.changes


def test_glass_is_refused_where_it_would_crack_or_stay_pale(knowledge: Knowledge) -> None:
    got = plan(knowledge, wishes={"material": "glass"}, dish="pizza", pan="pizza-12", volume_cups=0)
    assert got.material == "light_metal" and got.changes[0].asked == "glass or ceramic"
    assert plan(knowledge, wishes={"material": "glass"}, **CAKE).material == "glass"


def test_a_slow_cooker_needs_no_pan(knowledge: Knowledge) -> None:
    got = plan(knowledge, "slow_cooker", {"pan": "bundt"}, dish="savory_main", pan="")
    assert got.changes[0].used == "the slow cooker" and not got.pan


def test_odd_form_values_fall_back_to_the_recipe() -> None:
    form = {
        "size": "servings",
        "count": "-4",
        "pan": "../x",
        "material": "gold",
        "method": "grill",
        "fancy": "yes",
    }
    assert Wishes.from_form(form, METHODS, {"bundt"}) == Wishes()
    kept = Wishes.from_form(
        {"size": "pieces", "count": "24", "pan": "other", "pan_other": " a  heart tin "}, METHODS, set()
    )
    assert (kept.count, kept.pan_other) == (24, "a heart tin")
