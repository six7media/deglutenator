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

NUMBERS = dict(enumerate("two three four five six seven eight nine ten".split(), 2))
# How full to fill a small cup, between the pan's low and high limits. A two-layer cake then makes about 72 minis:
# https://handletheheat.com/how-to-convert-cake-into-cupcakes/
CUP_FILL = 0.7
# Big things that people cut up, so "24 pieces" of one means slices.
SLICED = ("cake", "cheesecake_custard", "pie_pastry", "pizza")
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
    cells: int = 1
    each: str = ""
    air: int = 1
    rounds: int = 1

    def fits(self, method: str) -> int:
        """How many cook at once."""
        return self.air if method == "air_fryer" else self.most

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
    piece_name: str = ""
    pan: str = ""
    pan_text: str = ""
    material: Material = "any"
    changes: list[Choice] = []
    notes: list[str] = []


class PanBook(Strict):
    fill: dict[Dish, tuple[float, float]]
    cup_names: dict[Dish, str]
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
        self._size(plan, recipe, wishes, method)
        self._pan(plan, recipe, wishes, method)
        self._material(plan, recipe, wishes, method)
        return plan

    # Size

    def _portions(self, recipe: Analysis, pan: Pan | None) -> tuple[float, str] | None:
        """How many pieces the whole recipe makes in a pan of small cups, and what they're called."""
        if not pan or not pan.each:
            return None
        size, own = pan.cups / pan.cells, self.get(recipe.pan)
        name = pan.each.format(self.cup_names.get(recipe.dish, "portions"))
        if own and own.each and recipe.pieces:
            ratio = own.cups / own.cells / size
            return recipe.pieces * ratio, (recipe.piece_name or name) if ratio == 1 else name
        if recipe.volume_cups <= 0 or recipe.dish not in self.fill:
            return None
        low, high = self.fill[recipe.dish]
        return recipe.volume_cups / (size * (low + CUP_FILL * (high - low))), name

    def _size(self, plan: Plan, recipe: Analysis, wishes: Wishes, method: str) -> None:
        servings, pieces, name = max(recipe.servings, 1), float(recipe.pieces), recipe.piece_name or "pieces"
        dish = self.get(wishes.pan)
        in_cups = self._portions(recipe, dish) if dish and not self._suits(dish, recipe, method) else None
        if in_cups:
            pieces, name = in_cups

        def makes(times: float) -> str:
            return f"{round(pieces * times)} {name}" if pieces else f"{max(1, round(servings * times))} servings"

        if wishes.size in TIMES:
            total = TIMES[wishes.size]
            asked = f"{'a half' if total < 1 else 'a ' + wishes.size} batch" if total != 1 else ""
        else:
            unit, why = wishes.size, ""
            if unit == "pieces" and not pieces:
                unit, why = "servings", "This dish is portioned, not made in pieces."
            elif unit == "pieces" and not in_cups and pieces <= 2 and wishes.count > 6 and recipe.dish in SLICED:
                unit, why = "servings", f"This recipe makes whole {name}, so I counted slices."
            if why:
                plan.changes.append(
                    Choice(asked=f"{wishes.count} pieces", used=f"{wishes.count} servings", why=why)
                )
            total = wishes.count / (pieces if unit == "pieces" else servings)
            asked = f"{wishes.count} {name if unit == 'pieces' else 'servings'}"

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
        if total != 1 and not least <= total <= ceiling:
            if total > ceiling:
                why = "That's more than a home kitchen can cook well in one day."
            total = min(max(total, least), ceiling)
            plan.changes.append(Choice(asked=asked, used=makes(total), why=why))
        plan.batches = max(1, math.ceil(total / most - 0.01))
        plan.scale = round(total / plan.batches, 3)
        plan.servings = max(1, round(servings * plan.scale))
        plan.pieces, plan.piece_name = round(recipe.pieces * plan.scale), recipe.piece_name
        if plan.batches > 1:
            plan.notes.append(
                f"Mix and cook this {plan.batches} times for {makes(total)}. "
                "One huge batch wouldn't mix or rise evenly."
            )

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

    def _count(self, pan: Pan, recipe: Analysis, scale: float) -> tuple[int, float]:
        """How many of this pan the batch needs, and how full each one is. 0 means there's no telling."""
        portions = self._portions(recipe, pan)
        if portions:
            return max(1, math.ceil(portions[0] * scale / pan.cells - 0.1)), 0
        volume = max(recipe.volume_cups, 0) * scale
        if pan.id == recipe.pan and not pan.each:  # The recipe knows best how deep its own pan should be.
            count = max(1, math.ceil(max(recipe.pan_count, 1) * scale - 0.15))
            return count, volume / (pan.cups * count) if pan.cups else 0
        if not volume or recipe.dish not in self.fill or not pan.cups:
            return 1, 0
        count = max(1, math.ceil(volume / (pan.cups * self.fill[recipe.dish][1]) - 0.1))
        return count, volume / (pan.cups * count)

    def _best(
        self, recipe: Analysis, method: str, scale: float, like: Pan, depth: float = 0
    ) -> tuple[Pan, int, float] | None:
        """The closest pan to `like` that works. `depth` asks for another pan as full as the recipe's own."""
        low, high = self.fill.get(recipe.dish, (0.0, 0.0))
        found: list[tuple[float, Pan, int, float]] = []
        for pan in self.pans:
            if self._suits(pan, recipe, method) or (depth and pan.id == recipe.pan):
                continue
            count, full = self._count(pan, recipe, scale)
            if count > pan.fits(method) * pan.rounds:
                continue
            miss = abs(full - (depth or (low + high) / 2)) + (1 if full < low else 0) if full else 0.0
            loose = pan.cells == 1 and pan.rounds > 1
            miss += 0.12 * ((math.ceil(count / pan.fits(method)) if loose else count) - 1)
            # Prefer the pan the recipe was written for, then one like `like`. Don't turn a cake into cupcakes.
            miss -= 0.5 if pan.id == recipe.pan else 0
            if bool(pan.each) != bool(like.each):
                miss += 0.4
            elif pan.group != like.group and not pan.each:
                miss += 0.2
            found.append((miss, pan, count, full))
        return min(found, key=lambda item: item[0])[1:] if found else None

    def _pan(self, plan: Plan, recipe: Analysis, wishes: Wishes, method: str) -> None:
        if wishes.pan == "other":
            plan.pan_text = wishes.pan_other
            return
        asked = self.get(wishes.pan)
        pan = asked or self.get(recipe.pan)
        if method == "slow_cooker":
            if asked:
                plan.changes.append(
                    Choice(asked=asked.name, used="the slow cooker", why="A slow cooker is its own dish.")
                )
            return
        if not pan:
            return
        named = pan.name if asked else f"the recipe's {pan.name}"
        own = pan.id == recipe.pan
        why = self._suits(pan, recipe, method)
        count, full = self._count(pan, recipe, plan.scale)
        if not why and count > pan.fits(method) * pan.rounds and not (own and plan.scale == 1):
            why = f"This much would need {count} of them, more than an oven holds."
        if not why and not own and full and full < self.fill[recipe.dish][0]:
            why = "This much would spread too thin in it and dry out."
        if why:
            better = self._best(recipe, method, plan.scale, pan)
            if better:
                new, count, _ = better
                used = new.called(min(count, new.fits(method)))
                plan.changes.append(Choice(asked=named, used=used, why=why))
                pan = new
            elif asked:
                plan.changes.append(Choice(asked=named, used="what the recipe describes", why=why))
                return
            else:
                return
        elif own and full and max(recipe.pan_count, 1) * plan.scale < 0.75 * count:
            # A smaller batch in the recipe's own pan would be shallow. Look for one that keeps the depth.
            depth = recipe.volume_cups / (pan.cups * max(recipe.pan_count, 1))
            better = self._best(recipe, method, plan.scale, pan, depth)
            if better and better[2] and abs(better[2] - depth) < abs(full - depth):
                new, count, _ = better
                if asked:
                    why = "This much would spread too thin in it and dry out."
                    plan.changes.append(Choice(asked=named, used=new.called(count), why=why))
                else:
                    plan.notes.append(f"Use {new.called(count)}, so this batch is as deep as the original.")
                pan = new
        at_once = pan.fits(method)
        if count > at_once and pan.rounds > 1:
            plan.notes.append(
                f"Cook this in {math.ceil(count / at_once)} rounds, with {pan.called(at_once)} each time."
            )
            count = at_once
        elif count > 1 and not why and (asked or plan.scale > 1):
            plan.notes.append(f"You need {pan.called(count)} for this much, so none of them overflow.")
        plan.pan, plan.pan_text = pan.id, pan.called(count)
        portions, before = self._portions(recipe, pan), self.get(recipe.pan)
        if portions:
            plan.pieces, plan.piece_name = round(portions[0] * plan.scale), portions[1]
        elif before and before.each:  # Muffins baked as one cake are no longer counted.
            plan.pieces, plan.piece_name = 0, ""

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
