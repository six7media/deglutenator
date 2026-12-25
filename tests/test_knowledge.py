from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from pydantic import ValidationError

from deglutenator.knowledge import Knowledge, Rule
from deglutenator.schemas import Dish
from deglutenator.wishes import Wishes

from .conftest import ROOT, analysis

HOUSE = """
rules:
  - id: house-rest
    dishes: [muffins_quick_bread]
    for: gluten
    do: Rest the batter for 25 minutes.
    why: Softer crumb.
    replaces: [rest-batter]
    tested: Twice.
"""


def test_a_published_rule_needs_two_sites() -> None:
    entry = {"id": "x", "dishes": ["cake"], "for": "gluten", "do": "d", "why": "w"}
    one = [{"name": "A", "url": "https://a.example/1"}, {"name": "A", "url": "https://www.a.example/2"}]
    with pytest.raises(ValidationError, match="two independent sources"):
        Rule.model_validate({**entry, "sources": one})


def test_vegan_and_method_rules_are_only_used_when_asked(knowledge: Knowledge) -> None:
    plain = {rule.id for rule in knowledge.pick(analysis(), False, "oven")}
    assert "blend-one-to-one" in plain and not plain & {"vegan-butter", "air-fryer"}
    both = {rule.id for rule in knowledge.pick(analysis(), True, "air_fryer")}
    assert {"vegan-butter", "air-fryer"} <= both


def test_vegan_meat_dishes_have_a_swap(knowledge: Knowledge) -> None:
    for dish, styles, rule in (
        ("savory_main", [], "vegan-tofu-stir-fry"), ("savory_main", [], "vegan-mushroom-stew"),
        ("breaded_fried", [], "vegan-tofu-cutlets"), ("savory_main", ["ground_meat"], "vegan-ground-meat"),
    ):  # fmt: skip
        meal = analysis(dish=dish, styles=styles, needs=["meat"], pan="")
        assert {rule, "vegan-no-seitan"} <= {found.id for found in knowledge.pick(meal, True, "oven")}
        assert rule not in {found.id for found in knowledge.pick(meal, False, "oven")}


def test_filled_rolls_get_their_own_method(knowledge: Knowledge) -> None:
    buns = knowledge.pick(analysis(dish="yeast_bread", styles=["filled_rolls"], pan=""), False, "oven")
    loaf = knowledge.pick(analysis(dish="yeast_bread", styles=["loaf"], pan=""), False, "oven")
    assert "filled-rolls" in {r.id for r in buns} and "bread-batter" not in {r.id for r in buns}
    assert "bread-batter" in {r.id for r in loaf} and "filled-rolls" not in {r.id for r in loaf}


def test_house_rules_come_first_and_replace_published_ones(tmp_path: Path) -> None:
    file = tmp_path / "mine.yml"
    file.write_text(HOUSE)
    picked = [rule.id for rule in Knowledge(ROOT / "knowledge", file).pick(analysis(), False, "oven")]
    assert picked[0] == "house-rest" and "rest-batter" not in picked


def test_uncovered_dishes_are_declined(knowledge: Knowledge) -> None:
    assert knowledge.covers("cake") and knowledge.covers("fresh_pasta") and not knowledge.covers("other")
    assert not knowledge.supports_method("cake", "slow_cooker")


def test_every_dish_but_other_has_a_method(knowledge: Knowledge) -> None:
    assert [dish for dish in get_args(Dish) if not knowledge.covers(dish)] == ["other"]


def test_the_test_recipes_are_valid(knowledge: Knowledge) -> None:
    recipes = yaml.safe_load((ROOT / "knowledge/test-recipes.yml").read_text())["recipes"]
    assert len(recipes) == 27 and all(r["name"] and r["text"] for r in recipes)
    known = {"name", "text", "expect", "vegan_expect", *Wishes.model_fields}
    for entry in recipes:
        assert set(entry) <= known
        wishes = Wishes(**{k: v for k, v in entry.items() if k in Wishes.model_fields})
        assert wishes.pan == "same" or knowledge.book.get(wishes.pan)


def test_a_cake_gets_the_method_for_its_kind(knowledge: Knowledge) -> None:
    def ids(**changes: Any) -> set[str]:
        return {rule.id for rule in knowledge.pick(analysis(dish="cake", **changes), False, "oven")}

    angel, layer = ids(styles=["angel_chiffon"]), ids(styles=["layer_cake"])
    assert "angel-food" in angel and not angel & {"rest-batter", "blend-one-to-one"}
    assert {"cake-whip-in-air", "rest-batter"} <= layer and "angel-food" not in layer


def test_pan_and_size_rules_wait_for_their_moment(knowledge: Knowledge) -> None:
    cake = analysis(dish="cake", styles=["bundt_pound"])
    plain = {rule.id for rule in knowledge.pick(cake, False, "oven")}
    assert not plain & {"pan-bundt", "pan-glass", "keep-the-depth"}
    picked = knowledge.pick(cake, False, "oven", resized=True, pan="bundt", material="glass")
    assert {"pan-bundt", "pan-glass", "keep-the-depth"} <= {rule.id for rule in picked}


def test_vegan_cooks_only_see_vegan_brands(knowledge: Knowledge) -> None:
    names = {b.name for shelf in knowledge.brands(analysis(dish="savory_main"), True) for b in shelf.picks}
    assert "San-J Tamari" in names and not any("Worcestershire" in name for name in names)
