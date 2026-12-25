"""What the cook asked for, apart from the recipe itself."""

from collections.abc import Mapping
from typing import Any, Literal, get_args

from pydantic import BaseModel

Size = Literal["same", "half", "double", "triple", "servings", "pieces"]
Material = Literal["any", "light_metal", "dark_metal", "glass", "silicone", "cast_iron"]
TIMES = {"same": 1.0, "half": 0.5, "double": 2.0, "triple": 3.0}


class Wishes(BaseModel):
    vegan: bool = False
    fancy: bool = False
    method: str = "same"
    size: Size = "same"
    count: int = 0
    pan: str = "same"  # "same", "other", or the id of a pan in pans.yml
    pan_other: str = ""
    material: Material = "any"

    @classmethod
    def from_form(cls, form: Mapping[str, Any], methods: tuple[str, ...], pans: set[str]) -> "Wishes":
        """Read the form. Anything unexpected falls back to "same as the recipe"."""

        def pick(name: str, allowed: tuple[str, ...] | set[str], default: str) -> Any:
            value = str(form.get(name, default))
            return value if value in allowed else default

        size = pick("size", get_args(Size), "same")
        digits = str(form.get("count", "")).strip()
        count = min(int(digits), 999) if digits.isascii() and digits.isdigit() and len(digits) < 6 else 0
        other = " ".join(str(form.get("pan_other", "")).split())[:80]
        pan = pick("pan", pans | {"same", "other"}, "same")
        return cls(
            vegan=form.get("vegan") == "on",
            fancy=form.get("fancy") == "on",
            method=pick("method", methods, "same"),
            size=size if size in TIMES or count else "same",
            count=count if size not in TIMES else 0,
            pan="same" if pan == "other" and not other else pan,
            pan_other=other if pan == "other" else "",
            material=pick("material", get_args(Material), "any"),
        )
