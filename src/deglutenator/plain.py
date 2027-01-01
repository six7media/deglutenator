"""Writes a finished recipe as plain text, for an assistant to show."""

from .engine import METHOD_WORDS
from .schemas import Ingredient, Result, Step

LABELS = "Always read labels. No check here can promise that a dish is safe for celiac disease."


def _because(item: Ingredient | Step) -> str:
    was = f"was {item.was}; " if isinstance(item, Ingredient) and item.was else ""
    return f" ({was}{item.why})" if item.why else ""


def _link(name: str, url: str) -> str:
    return f"[{name}]({url.replace(' ', '%20')})"


def _section(title: str, lines: list[str], numbered: bool = False) -> list[str]:
    if not lines:
        return []
    return ["", f"## {title}", *(f"{n}. {line}" if numbered else f"- {line}" for n, line in enumerate(lines, 1))]


def kind(result: Result) -> str:
    return "gluten-free and vegan" if result.vegan else "gluten-free"


def write(result: Result) -> str:
    """The same parts as the page, in the same order."""
    recipe = result.recipe
    if not recipe:
        return result.message
    heat = f" at {recipe.fahrenheit}°F" if recipe.fahrenheit else ""
    facts = {
        "Makes": recipe.makes,
        "Cook in": METHOD_WORDS[recipe.method] + heat if recipe.method in METHOD_WORDS else "",
        "Time": recipe.time,
        "Pan": recipe.pan,
    }

    def line(item: Ingredient) -> str:
        pick = f" Try {_link(item.brand, result.brands[item.brand])}." if item.brand else ""
        return item.text + _because(item) + pick

    sources = [
        ", ".join(_link(name, url) for name, url in links) or "Our own kitchen"
        for links in result.sources.values()
    ]
    return "\n".join(
        [
            f"# {recipe.title}",
            f"{kind(result).capitalize()}{', fancy' if result.fancy else ''}",
            *([recipe.twist] if recipe.twist else []),
            *(f"{name}: {value}" for name, value in facts.items() if value),
            *_section("Better choices", [f"{c.used}, not {c.asked}. {c.why}" for c in result.changes]),
            *_section("Size and pan", result.size_notes),
            *_section("Double-check these amounts", result.cautions),
            *_section("Ingredients", [line(item) for item in recipe.ingredients]),
            *_section("Left out", [gone.why for gone in recipe.removed]),
            *_section("Special tools", recipe.tools),
            *_section("Steps", [step.text + _because(step) for step in recipe.steps], numbered=True),
            *_section("Good to know", [*result.reminders, *recipe.notes, LABELS]),
            *_section("Where these changes come from", list(dict.fromkeys(sources))),
        ]
    )
