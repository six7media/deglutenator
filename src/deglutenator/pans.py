"""Checks the size and the dish a cook asked for, and picks better ones when they can't work.

Everything here is arithmetic on pans.yml. The AI is told the answer; it doesn't make this decision.
"""

import math
from pathlib import Path
from typing import Self, get_args

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from .schemas import Analysis, Choice, Dish, Method, Style
from .wishes import TIMES, Material, Wishes

NUMBERS = {2: "two", 3: "three", 4: "four"}
MATERIAL_NAMES: dict[str, str] = {
    "light_metal": "light metal", "dark_metal": "dark or nonstick metal", "glass": "glass or ceramic",
    "silicone": "silicone", "cast_iron": "cast iron",
}  # fmt: skip


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pan(Strict):
    id: str
    name: str
    group: str
    cups: float
    most: int
    dishes: list[Dish]
    methods: list[Method] = ["oven"]

    def called(self, count: int) -> str:
        if count == 1:
            return f"{'an' if self.name[0] in '8a' else 'a'} {self.name}"
        return f"{NUMBERS.get(count, count)} {self.name}{'es' if self.name.endswith('dish') else 's'}"


class Only(Strict):
    pans: list[str]
    why: str


class Avoid(Strict):
    dishes: list[Dish]
    methods: list[Method]
    why: str


class Plan(BaseModel):
    """The size and dish to use, and every choice that had to change."""

    scale: float = 1
    batches: int = 1
    servings: int = 0
    pieces: int = 0
    pan: str = ""
    pan_text: str = ""
    material: Material = "any"
    changes: list[Choice] = []
    notes: list[str] = []


class PanBook(Strict):
    fill: dict[Dish, tuple[float, float]]
    most_at_once: dict[str, float]
    least: dict[str, float]
    most_batches: int
    only: dict[Style, Only]
    avoid: dict[Material, Avoid]
    pans: list[Pan]

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(yaml.safe_load(path.read_text("utf-8")))

    @model_validator(mode="after")
    def _check(self) -> Self:
        ids = [pan.id for pan in self.pans]
        if len(ids) != len(set(ids)):
            raise ValueError("Two pans share an id")
        unknown = {name for rule in self.only.values() for name in rule.pans} - set(ids)
        names = (set(self.most_at_once) | set(self.least)) - {*get_args(Dish), *get_args(Style), "anything"}
        if unknown or names:
            raise ValueError(f"pans.yml names something that doesn't exist: {sorted(unknown | names)}")
        return self

    def get(self, name: str) -> Pan | None:
        return next((pan for pan in self.pans if pan.id == name), None)

    def groups(self) -> dict[str, list[Pan]]:
        out: dict[str, list[Pan]] = {}
        for pan in self.pans:
            out.setdefault(pan.group, []).append(pan)
        return out

    def plan(self, recipe: Analysis, wishes: Wishes, method: str) -> Plan:
        plan = Plan()
        self._size(plan, recipe, wishes)
        self._pan(plan, recipe, wishes, method)
        self._material(plan, recipe, wishes, method)
        return plan

    # Size

    def _size(self, plan: Plan, recipe: Analysis, wishes: Wishes) -> None:
        servings, pieces = max(recipe.servings, 1), recipe.pieces
        asked = ""
        if wishes.size in TIMES:
            total = TIMES[wishes.size]
            asked = f"{'a half' if total < 1 else 'a ' + wishes.size} batch" if total != 1 else ""
        else:
            unit = wishes.size
            if unit == "pieces" and not pieces:
                unit = "servings"
                plan.changes.append(
                    Choice(
                        asked=f"{wishes.count} pieces",
                        used=f"{wishes.count} servings",
                        why="This dish is portioned, not made in pieces.",
                    )
                )
            total = wishes.count / (pieces if unit == "pieces" else servings)
            asked = f"{wishes.count} {(recipe.piece_name or 'pieces') if unit == 'pieces' else 'servings'}"

        kinds = [recipe.dish, *recipe.styles]
        least = max([self.least[k] for k in kinds if k in self.least] or [self.least["anything"]])
        why = "Smaller than this, it won't mix or bake evenly."
        if recipe.egg_count and 0.5 / recipe.egg_count > least:
            least = min(0.5 / recipe.egg_count, 1)
            why = "Smaller than this, there's less than half an egg to measure."
        most = min(
            [self.most_at_once[k] for k in kinds if k in self.most_at_once] or [self.most_at_once["anything"]]
        )
        ceiling = most * self.most_batches
        if wishes.size == "same" and total == 1:
            pass
        elif total < least or total > ceiling:
            too_big = total > ceiling
            total = ceiling if too_big else least
            made = self._yield(recipe, total)
            plan.changes.append(
                Choice(
                    asked=asked,
                    used=made,
                    why="That's more than a home kitchen can cook well in one day." if too_big else why,
                )
            )
        plan.batches = max(1, math.ceil(total / most - 0.01))
        plan.scale = round(total / plan.batches, 3)
        plan.servings = max(1, round(servings * plan.scale))
        plan.pieces = round(pieces * plan.scale)
        if plan.batches > 1:
            plan.notes.append(
                f"Mix and cook this {plan.batches} times for {self._yield(recipe, total)}. "
                "One huge batch wouldn't mix or rise evenly."
            )

    @staticmethod
    def _yield(recipe: Analysis, scale: float) -> str:
        if recipe.pieces:
            return f"{round(recipe.pieces * scale)} {recipe.piece_name or 'pieces'}"
        return f"{max(1, round(max(recipe.servings, 1) * scale))} servings"

    # Dish

    def _suits(self, pan: Pan, recipe: Analysis, method: str) -> str:
        """Why this pan is wrong for the recipe, or nothing when it fits."""
        if method not in pan.methods:
            place = {"air_fryer": "won't fit in most air fryers", "stovetop": "isn't made for the stovetop"}
            return f"{pan.called(1).capitalize()} {place.get(method, 'is only for the air fryer')}."
        for style, rule in self.only.items():
            if style in recipe.styles and pan.id not in rule.pans:
                return rule.why
        if recipe.dish not in pan.dishes:
            return f"{pan.called(1).capitalize()} is the wrong shape for this dish, so it wouldn't cook evenly."
        return ""

    def _count(self, pan: Pan, recipe: Analysis, volume: float) -> tuple[int, float]:
        """How many of this pan the batch needs, and how full each one is."""
        if not volume or recipe.dish not in self.fill or not pan.cups:
            return 1, 0
        count = max(1, math.ceil(volume / (pan.cups * self.fill[recipe.dish][1]) - 0.1))
        return count, volume / (pan.cups * count)

    def _best(self, recipe: Analysis, method: str, volume: float, like: Pan | None) -> tuple[Pan, int] | None:
        found: list[tuple[float, Pan, int]] = []
        for pan in self.pans:
            if self._suits(pan, recipe, method):
                continue
            count, full = self._count(pan, recipe, volume)
            if count > pan.most:
                continue
            low, high = self.fill.get(recipe.dish, (0.0, 0.0))
            miss = abs(full - (low + high) / 2) + (1 if full and full < low else 0)
            # Prefer the pan the recipe was written for, then one like the pan the cook asked for.
            miss += 0.12 * (count - 1) + (0 if like and like.group == pan.group else 0.1)
            found.append((miss - (0.5 if pan.id == recipe.pan else 0), pan, count))
        if not found:
            return None
        _, pan, count = min(found, key=lambda item: item[0])
        return pan, count

    def _pan(self, plan: Plan, recipe: Analysis, wishes: Wishes, method: str) -> None:
        if wishes.pan == "other":
            plan.pan_text = wishes.pan_other
            return
        asked = self.get(wishes.pan)
        pan = asked or self.get(recipe.pan)
        volume = max(recipe.volume_cups, 0) * plan.scale
        if method == "slow_cooker":
            if asked:
                plan.changes.append(
                    Choice(asked=asked.name, used="the slow cooker", why="A slow cooker is its own dish.")
                )
            return
        if not pan:
            return
        why = self._suits(pan, recipe, method)
        count, full = self._count(pan, recipe, volume)
        if not why and count > pan.most:
            why = f"This much would need {count} of them, more than an oven holds."
        if not why and full and full < self.fill[recipe.dish][0]:
            why = "This much would spread too thin in it and dry out."
        if why:
            better = self._best(recipe, method, volume, pan)
            if better:
                new, count = better
                plan.changes.append(Choice(asked=pan.name, used=new.called(count), why=why))
                pan = new
            elif asked:
                plan.changes.append(Choice(asked=pan.name, used="what the recipe describes", why=why))
                return
            else:
                return
        elif count > 1 and (asked or plan.scale != 1):
            plan.notes.append(f"You need {pan.called(count)} for this much, so none of them overflow.")
        plan.pan, plan.pan_text = pan.id, pan.called(count)

    def _material(self, plan: Plan, recipe: Analysis, wishes: Wishes, method: str) -> None:
        rule = self.avoid.get(wishes.material)
        if rule and (recipe.dish in rule.dishes or method in rule.methods):
            plan.changes.append(
                Choice(
                    asked=MATERIAL_NAMES[wishes.material],
                    used="light metal",
                    why=rule.why.removesuffix(" Use metal."),
                )
            )
            plan.material = "light_metal"
        else:
            plan.material = wishes.material
