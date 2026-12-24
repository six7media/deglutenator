"""Loads the knowledge base and picks the rules that fit a recipe. Nothing here writes to it."""

from pathlib import Path
from typing import get_args
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from .schemas import Analysis, Dish, Method, Need

METHODS = tuple(m for m in get_args(Method) if m != "none")


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    url: str


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: str
    dishes: list[str]
    needs: list[Need] = []
    for_: str
    do: str
    why: str
    replaces: list[str] = []
    tested: str = ""
    sources: list[Source] = []
    house: bool = False

    @model_validator(mode="before")
    @classmethod
    def _rename_for(cls, data: dict[str, object]) -> dict[str, object]:
        return {("for_" if key == "for" else key): value for key, value in data.items()}

    @model_validator(mode="after")
    def _check(self) -> "Rule":
        unknown = set(self.dishes) - set(get_args(Dish)) - {"any"}
        if unknown or not self.dishes:
            raise ValueError(f"{self.id}: unknown or missing dishes {sorted(unknown)}")
        if self.for_ not in ("gluten", "vegan", *METHODS):
            raise ValueError(f"{self.id}: 'for' must be gluten, vegan or a cooking method")
        if not self.house and len({urlparse(s.url).netloc.removeprefix("www.") for s in self.sources}) < 2:
            raise ValueError(f"{self.id}: a published rule needs two independent sources")
        return self

    def fits(self, analysis: Analysis, vegan: bool, method: str) -> bool:
        wanted = {"gluten", method if method != analysis.method else ""} | ({"vegan"} if vegan else set())
        return (
            self.for_ in wanted
            and ("any" in self.dishes or analysis.dish in self.dishes)
            and (not self.needs or bool(set(self.needs) & set(analysis.needs)))
        )


class Word(BaseModel):
    model_config = ConfigDict(extra="forbid")
    find: list[str]
    unless: list[str] = []
    unless_before: list[str] = []
    steps: bool = True


class Temperature(BaseModel):
    model_config = ConfigDict(extra="forbid")
    find: list[str]
    fahrenheit: int
    text: str


class Checks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gluten: list[Word]
    gluten_ok: list[str]
    animal: list[Word]
    animal_ok: list[str]
    labels: list[str]
    temperatures: list[Temperature]


class Knowledge:
    def __init__(self, folder: Path, techniques: Path | None = None) -> None:
        house = self._rules(techniques or folder / "techniques.yml", house=True)
        published = self._rules(folder / "published.yml", house=False)
        self.rules = house + published
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("Two rules share an id")
        self.style = (folder / "style.md").read_text("utf-8")
        self.checks = Checks.model_validate(yaml.safe_load((folder / "checks.yml").read_text("utf-8")))

    @staticmethod
    def _rules(path: Path, house: bool) -> list[Rule]:
        entries = (yaml.safe_load(path.read_text("utf-8")) or {}).get("rules") or []
        return [Rule.model_validate({**entry, "house": house}) for entry in entries]

    def covers(self, dish: str) -> bool:
        """A dish is covered once some rule names it. "any" doesn't count."""
        return any(rule.for_ == "gluten" and dish in rule.dishes for rule in self.rules)

    def supports_method(self, dish: str, method: str) -> bool:
        return method in ("oven", "stovetop") or any(
            rule.for_ == method and dish in rule.dishes for rule in self.rules
        )

    def pick(self, analysis: Analysis, vegan: bool, method: str) -> list[Rule]:
        fitting = [rule for rule in self.rules if rule.fits(analysis, vegan, method)]
        replaced = {old for rule in fitting if rule.house for old in rule.replaces}
        return [rule for rule in fitting if rule.house or rule.id not in replaced]
