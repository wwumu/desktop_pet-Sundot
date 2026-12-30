"""Paced, harmless desktop vignettes. No Qt, saves, money or network access.

The director only spends a visual opportunity. The life clock is still the
authority for inventory, gardening, and explicitly arranged activities.
"""
from __future__ import annotations

from dataclasses import dataclass
import random
import time
from typing import Mapping, Sequence


@dataclass(frozen=True)
class EpisodeSpec:
    name: str
    pause_range: tuple[int, int]
    pauses: int
    cooldown: float
    settle_ms: int


SPECS = {
    "read": EpisodeSpec("read", (5000, 8000), 3, 240., 3500),
    "garden": EpisodeSpec("garden", (3800, 6200), 3, 210., 5500),
    "play": EpisodeSpec("play", (3800, 5600), 3, 150., 3000),
}


@dataclass(frozen=True)
class EpisodePlan:
    name: str
    pauses_ms: tuple[int, ...]


# Frame tuples match PetWindow's existing frame player.
Frame = tuple[tuple[int, int], int, float]


def compose_episode(plan: EpisodePlan, clips: Mapping[str, Sequence[Frame]],
                    neutral: tuple[int, int]) -> list[Frame]:
    """Build one bounded clip with arrival, pauses/motion, and a quiet exit.

    Authored optional transition strips can improve the same sequence without
    another timer. Missing art never pretends to animate via scaling.
    """
    if plan.name not in SPECS:
        return []
    base = list(clips.get(plan.name, ()))
    prefix = "episode_" + plan.name + "_"
    enter = list(clips.get(prefix + "enter", ()))
    hold = list(clips.get(prefix + "hold", ()))
    leave = list(clips.get(prefix + "exit", ()))
    loop = hold or base
    if not loop:
        return []
    # The first drawing of the stable action strip is the held pose. All
    # sprite groups share their illustrated registration in the Qt art loader.
    pose = loop[0][0]
    result = [(neutral, 400, 0.)]
    result.extend(enter or base or loop)
    pauses = plan.pauses_ms[:4]
    for index, wait in enumerate(pauses):
        result.append((pose, max(1500, min(9000, int(wait))), 0.))
        if index + 1 < len(pauses):
            result.extend(loop)
    result.extend(leave or [(loop[-1][0], 300, 0.)])
    # A finished little action settles in a stable neutral pose instead of
    # jumping straight to another prop; garden gets the longest quiet pause.
    result.append((neutral, SPECS[plan.name].settle_ms, 0.))
    return result


class EpisodeDirector:
    """Choose at most one vignette per transient opportunity.

    Time and PRNG are injected for deterministic tests. Nothing here writes a
    save or requests a real life action. Suppression never accumulates a queue.
    """
    def __init__(self, *, clock=time.monotonic, rng=None):
        self.clock = clock
        self.rng = rng if rng is not None else random.Random()
        now = self.clock()
        self._first_due = now + self.rng.uniform(30., 55.)
        self._first_pending = True
        self._pending_until = float("-inf")
        self._hint = ""
        self._last = None
        self._next = now
        self._cooldowns = {}

    def suppress(self, now: float | None = None) -> None:
        """Clear a missed opportunity; never replay a backlog on reappearance."""
        now = self.clock() if now is None else now
        self._pending_until = float("-inf")
        self._hint = ""
        if self._first_pending:
            self._first_due = now + 30.
        self._next = max(self._next, now + 8.)

    def offer(self, *, eligible: bool, enabled: bool = True, available=(),
              preference: str = "natural", hint: str = "", opportunity: bool = False,
              named_flowers: bool = False, now: float | None = None) -> EpisodePlan | None:
        now = self.clock() if now is None else now
        if not enabled:
            self.suppress(now)
            return None
        if opportunity:
            # One fresh invitation, not a FIFO of stale ambient chatter.
            self._pending_until = now + 45.
            self._hint = hint
        due = self._first_pending and now >= self._first_due
        if not eligible or now < self._next or (not due and now > self._pending_until):
            return None
        candidates = [name for name in SPECS if name in available
                      and self._cooldowns.get(name, float("-inf")) <= now]
        if self._last in candidates and len(candidates) > 1:
            candidates.remove(self._last)
        if not candidates:
            return None
        weights = []
        for name in candidates:
            weight = 2. if name == "read" else 1.6 if name == "garden" else 2.
            if preference == name:
                weight += 5.
            if self._hint == name:
                weight += 2.
            if name == "garden" and named_flowers:
                weight += 1.
            weights.append(weight)
        name = self.rng.choices(candidates, weights=weights, k=1)[0]
        spec = SPECS[name]
        return EpisodePlan(name, tuple(self.rng.randint(*spec.pause_range)
                                       for _ in range(spec.pauses)))

    def started(self, plan: EpisodePlan, *, now: float | None = None) -> None:
        """Consume an opportunity only when a renderer actually starts it."""
        now = self.clock() if now is None else now
        spec = SPECS[plan.name]
        self._first_pending = False
        self._pending_until = float("-inf")
        self._hint = ""
        self._last = plan.name
        self._cooldowns[plan.name] = now + spec.cooldown
        self._next = now + 45.

    def finished(self, *, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        self.defer_until(now + 20.)

    def defer_until(self, deadline: float) -> None:
        self._next = max(self._next, deadline)

    def discard(self) -> None:
        """Missing resources or a cancelled launch: don't retry stale art."""
        self._first_pending = False
        self._pending_until = float("-inf")
        self._hint = ""



def visitor_phase(elapsed: float, duration: float) -> int:
    """Four quiet poses timed to the existing input-transparent guest layer.

    The visitor enters, is watched, receives a little greeting, and departs.
    Return to watching after the greeting, rather than waving continuously.
    """
    duration = max(.5, float(duration))
    elapsed = min(duration, max(0., float(elapsed)))
    if elapsed < min(.8, duration * .15):
        return 0
    wave_at = duration * .38
    if elapsed < wave_at:
        return 1
    if elapsed < wave_at + min(1.15, duration * .14):
        return 2
    if elapsed < duration - min(1.1, duration * .18):
        return 1
    return 3


@dataclass(frozen=True)
class NapProfile:
    awake_s: tuple[float, float]
    rest_s: tuple[float, float]
    chance: float


def nap_profile(hour: int, preference: str = "natural") -> NapProfile:
    """Local time gently affects rest. Never schedules offline work or decay."""
    h = int(hour) % 24
    if 6 <= h < 11:
        awake, rest, chance = (600., 1080.), (120., 210.), .28
    elif 11 <= h < 16:
        awake, rest, chance = (360., 720.), (180., 330.), .5
    elif 16 <= h < 22:
        awake, rest, chance = (480., 960.), (120., 240.), .35
    else:
        awake, rest, chance = (300., 650.), (210., 360.), .6
    if preference == "nap":
        # A nap-loving cat chooses rest earlier and a bit more often, but
        # still spends real visible time awake.
        awake = tuple(max(180., v * .72) for v in awake)
        rest = tuple(v * 1.12 for v in rest)
        chance = min(.80, chance + .17)
    elif preference in ("read", "garden"):
        awake = tuple(v * 1.1 for v in awake)
        chance = max(.15, chance - .07)
    return NapProfile(awake, rest, chance)


class NapRhythm:
    """A seeded decision at an eligible time, not a forced inactivity timer."""
    def __init__(self, *, clock=time.monotonic, local_hour=None, rng=None):
        from datetime import datetime
        self.clock = clock
        self.hour = local_hour if local_hour is not None else lambda: datetime.now().hour
        self.rng = rng if rng is not None else random.Random()

    def profile(self, preference: str) -> NapProfile:
        return nap_profile(self.hour(), preference)

    def next_awake_check(self, preference: str, *, now=None) -> float:
        now = self.clock() if now is None else now
        return now + self.rng.uniform(*self.profile(preference).awake_s)

    def natural_choice(self, earliest: float, preference: str, *, now=None) -> tuple[bool, float]:
        now = self.clock() if now is None else now
        if now < earliest:
            return False, earliest
        if self.rng.random() < self.profile(preference).chance:
            return True, now
        # Declining sleep is meaningful. Don't roll the dice every blink.
        return False, now + self.rng.uniform(45., 95.)

    def duration(self, preference: str) -> float:
        return self.rng.uniform(*self.profile(preference).rest_s)
