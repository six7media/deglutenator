from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from deglutenfier.knowledge import Knowledge, Rule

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


def test_house_rules_come_first_and_replace_published_ones(tmp_path: Path) -> None:
    file = tmp_path / "mine.yml"
    file.write_text(HOUSE)
    picked = [rule.id for rule in Knowledge(ROOT / "knowledge", file).pick(analysis(), False, "oven")]
    assert picked[0] == "house-rest" and "rest-batter" not in picked


def test_uncovered_dishes_are_declined(knowledge: Knowledge) -> None:
    assert knowledge.covers("cake") and not knowledge.covers("yeast_bread")
    assert not knowledge.supports_method("cake", "slow_cooker")


def test_there_are_twenty_test_recipes() -> None:
    recipes = yaml.safe_load((ROOT / "knowledge/test-recipes.yml").read_text())["recipes"]
    assert len(recipes) == 20 and all(r["name"] and r["text"] for r in recipes)
