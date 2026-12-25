"""Checks a finished recipe in plain code, so a mistake by the AI doesn't reach the page."""

import re
from collections.abc import Iterable

from .knowledge import Checks, Word
from .schemas import Analysis, Conversion

SPLIT = re.compile(r"\s(?:and|or|plus|with|then)\s|[+;/]")


def _word(term: str) -> str:
    return rf"(?<![\w-]){re.escape(term)}(?:s|es)?(?![\w-])"


def has(text: str, terms: Iterable[str]) -> list[str]:
    return [term for term in terms if re.search(_word(term), text, re.IGNORECASE)]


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
    """The leading quantity: "1 1/2 cups" is 1.5."""
    for symbol, plain in {
        "½": " 1/2",
        "¼": " 1/4",
        "¾": " 3/4",
        "⅓": " 1/3",
        "⅔": " 2/3",
        "⅛": " 1/8",
    }.items():
        text = text.replace(symbol, plain)
    match = re.match(r"\s*((?:\d+(?:\.\d+)?)(?:\s*/\s*\d+)?)(?:\s+(\d+)\s*/\s*(\d+))?", text)
    if not match:
        return 0.0
    first = match[1].replace(" ", "")
    top, _, bottom = first.partition("/")
    value = float(top) / (float(bottom) or 1.0) if bottom else float(first)
    if match[2] and float(match[3]):
        value += float(match[2]) / float(match[3])
    return value


def _xanthan(recipe: Conversion) -> list[str]:
    added = [i.text for i in recipe.ingredients if re.match(r"[\d\s./½¼¾⅛⅓⅔]*\S*\s*xanthan", i.text.lower())]
    if not added:
        return []
    if any("with xanthan" in i.text.lower() or "contains xanthan" in i.text.lower() for i in recipe.ingredients):
        return ["Xanthan gum is listed twice: once in the blend and once by itself."]
    cups = sum(
        _amount(i.text) for i in recipe.ingredients if re.search(r"\bcups?\b.*(flour|blend)", i.text.lower())
    )
    spoons = sum(_amount(t) * (3 if re.search(r"tbsp|tablespoon", t.lower()) else 1) for t in added)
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


def reminders(recipe: Conversion, checks: Checks) -> list[str]:
    """Label and temperature reminders that apply to this recipe."""
    text = " ; ".join(item.text for item in recipe.ingredients)
    out = [t.text for t in checks.temperatures if has(text, t.find)]
    labels = has(text, checks.labels)
    if labels:
        out.append(f"Check that these labels say gluten-free: {', '.join(labels)}.")
    return out
