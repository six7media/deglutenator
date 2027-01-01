"""Who is asking, and how often. Nothing here is written down, and a restart forgets it."""

import time
from dataclasses import dataclass, field

from starlette.requests import Request

WINDOW = 60


def visitor_of(request: Request) -> str:
    """The address the nearest proxy saw. Earlier entries in the header can be made up, so they're ignored."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or (request.client.host if request.client else "")


@dataclass
class Limit:
    """Requests a minute, for one address and for everyone together."""

    each: int
    everyone: int
    started: float = 0
    seen: dict[str, int] = field(default_factory=dict)

    def allows(self, visitor: str) -> bool:
        now = time.monotonic()
        if now - self.started >= WINDOW:
            self.started, self.seen = now, {}
        if self.seen.get(visitor, 0) >= self.each or sum(self.seen.values()) >= self.everyone:
            return False
        self.seen[visitor] = self.seen.get(visitor, 0) + 1
        return True
