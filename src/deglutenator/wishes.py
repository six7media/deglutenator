"""What the cook asked for, apart from the recipe itself."""

from collections.abc import Mapping
from typing import Any, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

Size = Literal["same", "half", "double", "triple", "servings", "pieces"]
Cooking = Literal["same", "oven", "air_fryer", "stovetop", "slow_cooker"]
Material = Literal["any", "light_metal", "dark_metal", "glass", "silicone", "cast_iron"]
TIMES = {"same": 1.0, "half": 0.5, "double": 2.0, "triple": 3.0}


class Wishes(BaseModel):
    """The cook's own choices. Leave out anything the cook didn't ask for."""

    model_config = ConfigDict(extra="forbid")
    vegan: bool = False
    fancy: bool = Field(default=False, description="Bold flavors, advanced techniques and special tools.")
    method: Cooking = "same"
    size: Size = Field(default="same", description="For servings or pieces, give the number in count.")
    count: int = Field(default=0, ge=0, le=999)
    pan: str = Field(
        default="same", max_length=80, description='"same", the id of a pan, or "other" with pan_other.'
    )
    pan_other: str = Field(
        default="", max_length=80, description="A dish that isn't in the list, in the cook's words."
    )
    material: Material = "any"

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.size not in TIMES and not self.count:
            raise ValueError(f"Say how many {self.size} in count.")
        if self.pan == "other" and not self.pan_other:
            raise ValueError("Describe the dish in pan_other.")
        return self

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
