"""Checks a finished recipe in plain code, so a mistake by the AI doesn't reach the page."""

import re
from collections.abc import Iterable

from . import amounts
from .knowledge import Checks, Word
from .pans import Plan
from .schemas import Analysis, Conversion, Need

SPLIT = re.compile(r"\s(?:and|or|plus|with|then)\s|[+;/]")


def _word(term: str) -> str:
    return rf"(?<![\w-]){re.escape(term)}(?:s|es)?(?![\w-])"


def has(text: str, terms: Iterable[str]) -> list[str]:
    return [term for term in terms if re.search(_word(term), text, re.IGNORECASE)]


def needs(analysis: Analysis, checks: Checks) -> list[Need]:
    """The eggs, dairy and meat the ingredients plainly contain."""
    text = " ; ".join(analysis.ingredients)
    return [need for need, words in checks.needs.items() if has(text, words)]


def _flagged(text: str, words: list[Word], fine: list[str], steps_only: bool = False) -> set[str]:
    """Words in `text` that mean trouble and aren't cleared by a word such as "gluten-free"."""
    text = re.sub(r"\b(?:not|isn't|non)[ -]+gluten[ -]free\b", " ", text.lower())
    for phrase in fine:
        text = re.sub(_word(phrase), " ", text)
    found: set[str] = set()
    for part in SPLIT.split(text):
        for word in words:
            if (steps_only and not word.steps) or has(part, word.unless):
                continue
            for term in has(part, word.find):
                before = "|".join(map(re.escape, word.unless_before))
                left = part
                if before:
                    left = re.sub(rf"\b(?:{before})[ -](?:[\w-]+ )?{re.escape(term)}s?\b", " ", part)
                if has(left, [term]):
                    found.add(term)
    return found


def _amount(text: str) -> float:
    found = amounts.read(text)
    return found.value if found else 0.0


def _xanthan(recipe: Conversion) -> list[str]:
    added = [i.text for i in recipe.ingredients if re.match(r"[\d\s./½¼¾⅛⅓⅔]*\S*\s*xanthan", i.text.lower())]
    if not added:
        return []
    if any("with xanthan" in i.text.lower() or "contains xanthan" in i.text.lower() for i in recipe.ingredients):
        return ["Xanthan gum is listed twice: once in the blend and once by itself."]
    # Amounts come back in teaspoons. Fresh pasta needs up to 1 tbsp of gum in just over 2 cups.
    spoons = sum(_amount(text) for text in added)
    flour = r"\bcups?\b.*(flour|blend|starch)"
    cups = sum(_amount(i.text) for i in recipe.ingredients if re.search(flour, i.text.lower())) / 48
    if cups and spoons / cups > 2:
        return ["There is too much xanthan gum for the flour."]
    return []


def problems(
    recipe: Conversion, analysis: Analysis, checks: Checks, vegan: bool, method: str, allowed: set[str]
) -> list[str]:
    """Everything wrong with the recipe, in words the AI can act on and a person can read."""
    found: list[str] = []
    kinds = [("gluten", checks.gluten, checks.gluten_ok)]
    if vegan:
        kinds.append(("an animal product", checks.animal, checks.animal_ok))
    for name, words, fine in kinds:
        for item in recipe.ingredients:
            found += [
                f'"{item.text}" may contain {name} ({term}).' for term in sorted(_flagged(item.text, words, fine))
            ]
        everything = " ; ".join(item.text for item in recipe.ingredients)
        for step in recipe.steps:
            for term in sorted(_flagged(step.text, words, fine, steps_only=True)):
                if not has(everything, [term]):
                    found.append(f'A step mentions {term}, which isn\'t a safe listed ingredient: "{step.text}"')

    lines = set(range(len(analysis.ingredients)))
    used = {i.source_line for i in recipe.ingredients} | {r.source_line for r in recipe.removed}
    found += [f'"{analysis.ingredients[n]}" from the original is missing.' for n in sorted(lines - used)]
    if used - lines - {-1}:
        found.append("An ingredient points to an original line that doesn't exist.")

    found += [f"The rule {name} wasn't one of the rules supplied." for name in sorted(recipe.cited() - allowed)]
    found += _xanthan(recipe)

    if recipe.method != method:
        found.append(f"The recipe should be cooked with this method: {method}.")
    if recipe.fahrenheit and not 170 <= recipe.fahrenheit <= 550:
        found.append(f"{recipe.fahrenheit}°F isn't a believable temperature.")
    if method == "air_fryer" and (recipe.fahrenheit > 400 or 0 < analysis.oven_fahrenheit < recipe.fahrenheit):
        found.append("The air fryer temperature should be lower than the oven's, and at most 400°F.")
    if not recipe.ingredients or not recipe.steps:
        found.append("The recipe has no ingredients or no steps.")
    return found


def _unit_total(texts: list[str], kind: str) -> float | None:
    """The sum of the amounts, or None when one of them can't be compared."""
    read = [amounts.read(text) for text in texts]
    if any(a is None or a.kind != kind for a in read):
        return None
    return sum(a.value for a in read if a)


def step_slips(recipe: Conversion) -> list[str]:
    """Steps that leave out an amount, or whose amounts don't add up to the ingredient list."""
    found: list[str] = []
    used: dict[int, list[str]] = {}
    for step in recipe.steps:
        for use in step.uses:
            if not 0 <= use.ingredient < len(recipe.ingredients):
                found.append(f'A step points to an ingredient that doesn\'t exist: "{step.text}"')
                continue
            used.setdefault(use.ingredient, []).append(use.amount)
            if amounts.plain(use.amount) not in amounts.plain(step.text):
                found.append(f'This step should say "{use.amount}": "{step.text}"')
    for index, item in enumerate(recipe.ingredients):
        total = amounts.read(item.text)
        if not total:
            continue
        if index not in used:
            found.append(f'No step says how much to use of "{item.text}".')
            continue
        spent = _unit_total(used[index], total.kind)
        if spent is not None and abs(spent - total.value) > 0.1 * total.value:
            found.append(f'The amounts in the steps don\'t add up to "{item.text}".')
    return found


def size_slips(recipe: Conversion, analysis: Analysis, plan: Plan) -> list[str]:
    """Signs that the recipe wasn't resized as planned."""
    found: list[str] = []
    for item in recipe.ingredients:
        if item.changed or not 0 <= item.source_line < len(analysis.ingredients):
            continue
        before, after = amounts.read(analysis.ingredients[item.source_line]), amounts.read(item.text)
        if not before or not after or before.kind != after.kind or not before.value:
            continue
        if before.kind == "count" and before.value * plan.scale < 4:
            continue  # Whole eggs and onions get rounded.
        if not 0.75 <= after.value / (before.value * plan.scale) <= 1.34:
            found.append(
                f'"{item.text}" should be about {plan.scale:g} times "{analysis.ingredients[item.source_line]}".'
            )
    for name, got, wanted in (
        ("servings", recipe.servings, plan.servings),
        ("pieces", recipe.pieces, plan.pieces),
    ):
        if plan.scale != 1 and wanted and abs(got - wanted) > max(1, 0.15 * wanted):
            found.append(f"One batch should make {wanted} {name}, not {got}.")
    return found


def reminders(recipe: Conversion, checks: Checks) -> list[str]:
    """Label and temperature reminders that apply to this recipe."""
    text = " ; ".join(item.text for item in recipe.ingredients)
    out = [t.text for t in checks.temperatures if has(text, t.find)]
    labels = has(text, checks.labels)
    if labels:
        out.append(f"Check that these labels say gluten-free: {', '.join(labels)}.")
    return out
