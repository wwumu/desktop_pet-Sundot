"""Paced, harmless desktop vignettes. No Qt, saves, money or network access.

The director only spends a visual opportunity. The life clock is still the
authority for inventory, gardening, and explicitly arranged activities.
"""
from __future__ import annotations

from dataclasses import dataclass
import random
import time
from typing import Mapping, Sequence

from daily_life import WEATHER_BEHAVIORS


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
    spec: object | None = None
    resumed: bool = False


# These renderer keys are enabled only if complete, registered art exists.
# Snack and sleep are actual life-event visuals, not idle lottery entries.
V4_SHORT = frozenset(("stretch", "groom", "yawn", "groom_tail", "mirror", "fold_paper", "shift_pose", "observe", "roly_poly"))
V4_LONG = frozenset(("tea", "diary", "blanket", "paper_butterfly", "cushion"))
V4_TRIPHASE = V4_SHORT | V4_LONG | {"snack", "nap", "eat_seed", "eat_cake", "shopwrap", "read_funny"}
# The catalog is a fixed local semantic allowlist, NOT filenames supplied by
# a service. Unimplemented trigger-only/movement weather actions stay off.
WEATHER_RENDERERS = tuple(spec.clip for spec in WEATHER_BEHAVIORS if not spec.trigger_only)
V4_RENDERERS = tuple(sorted(V4_SHORT | V4_LONG)) + WEATHER_RENDERERS

# Frame tuples match PetWindow's existing frame player.
Frame = tuple[tuple[int, int], int, float]


def available_episodes(clips: Mapping[str, Sequence[Frame]], *, v4: bool = True) -> tuple[str, ...]:
    names = [k for k in SPECS if clips.get(k) or clips.get(f"episode_{k}_hold")]
    if v4:
        for name in sorted(V4_SHORT | V4_LONG):
            prefix = "episode_" + name + "_"
            if all(clips.get(prefix + phase) for phase in ("enter", "hold", "exit")):
                names.append(name)
        names += [name for name in WEATHER_RENDERERS if len(clips.get("episode_" + name, ())) >= 4]
    return tuple(names)


def triphase(clips: Mapping[str, Sequence[Frame]], name: str) -> tuple[list[Frame],list[Frame],list[Frame]] | None:
    prefix = "episode_" + name + "_"
    phases = tuple(list(clips.get(prefix+part, ())) for part in ("enter","hold","exit"))
    return phases if all(phases) else None


def compose_snack(clips: Mapping[str, Sequence[Frame]]) -> list[Frame]:
    """One visual receipt for one already-settled cookie; no economic action."""
    enter = list(clips.get("episode_snack_enter", ()))
    eat = list(clips.get("eat", ()))
    leave = list(clips.get("episode_snack_exit", ()))
    if not enter or not eat or not leave:
        return []
    # Take the actual cookie, chew the already authored eat sequence, and
    # wipe/put away independently. Do not repeat eating or request inventory.
    return enter + eat + leave


def compose_episode(plan: EpisodePlan, clips: Mapping[str, Sequence[Frame]],
                    neutral: tuple[int, int]) -> list[Frame]:
    """Build one bounded clip with arrival, pauses/motion, and a quiet exit.

    Authored optional transition strips can improve the same sequence without
    another timer. Missing art never pretends to animate via scaling.
    """
    if plan.name in WEATHER_RENDERERS:
        scene = list(clips.get("episode_" + plan.name, ()))
        if len(scene) < 4:
            return []
        mid=min(2,len(scene)-2)
        hold=max(1000,min(4500,int(plan.pauses_ms[0] if plan.pauses_ms else 2500)))
        return ([(neutral,400,0.)]+scene[:mid+1]+[(scene[mid][0],hold,0.)]
                +scene[mid+1:]+[(neutral,2600,0.)])
    if plan.name in V4_SHORT | V4_LONG:
        phases = triphase(clips, plan.name)
        if not phases:
            return []
        enter, hold, leave = phases
        result = [(neutral, 400, 0.)] + enter + hold
        pauses = plan.pauses_ms[:4] or (2000,)
        pose = hold[-1][0]
        if plan.name in V4_SHORT:
            # A stretch or a yawn is one action, never repeated to fill time.
            result.append((pose,max(450,min(3500,pauses[0])),0.))
        else:
            for i,wait in enumerate(pauses):
                result.append((pose,max(1200,min(12000,int(wait))),0.))
                if i+1<len(pauses) and len(hold)>1:
                    result.extend(hold)
        result.extend(leave)
        settle = max(1200,min(9000,int(getattr(plan.spec,"settle_ms",3300))))
        result.append((neutral,settle,0.))
        return result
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
    settle = SPECS[plan.name].settle_ms if plan.spec is None else max(1200,min(9000,int(getattr(plan.spec,"settle_ms",SPECS[plan.name].settle_ms))))
    result.append((neutral, settle, 0.))
    return result


class EpisodeDirector:
    """Choose at most one vignette per transient opportunity.

    Time and PRNG are injected for deterministic tests. Nothing here writes a
    save or requests a real life action. Suppression never accumulates a queue.
    """
    def __init__(self, *, clock=time.monotonic, rng=None, daily=None):
        self.clock = clock
        self.rng = rng if rng is not None else random.Random()
        self.daily = daily
        self._active_plan = None
        self._resume = None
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
        self._resume = None
        if self._first_pending:
            self._first_due = now + 30.
        self._next = max(self._next, now + 8.)

    def offer(self, *, eligible: bool, enabled: bool = True, available=(),
              preference: str = "natural", hint: str = "", opportunity: bool = False,
              named_flowers: bool = False, now: float | None = None,
              facts=(), weather=(), daily_enabled: bool = True) -> EpisodePlan | None:
        now = self.clock() if now is None else now
        if not enabled:
            self.suppress(now)
            return None
        if opportunity:
            # One fresh invitation, not a FIFO of stale ambient chatter.
            self._pending_until = now + 45.
            self._hint = hint
        if self._resume is not None:
            plan, earliest, expiry = self._resume
            if not daily_enabled or now>expiry or plan.name not in available:
                self._resume = None
            elif eligible and now>=earliest:
                return plan
            else:
                return None
        due = self._first_pending and now >= self._first_due
        if not eligible or (self._active_plan is not None and self._active_plan.spec is not None) or now < self._next or (not due and now > self._pending_until):
            return None
        if daily_enabled and self.daily is not None:
            combined=set(k for k in facts if isinstance(k,str))
            combined.update(self.daily.facts())
            spec=self.daily.choose(available,preference=preference,hint=self._hint,
                                   facts=combined,weather=weather)
            if spec is None or spec.clip not in available:
                return None
            lo, hi = spec.rest_range
            lo, hi = max(450,int(lo)), max(450,int(hi))
            hi = max(lo,min(12000,hi))
            lo = min(lo,hi)
            pauses = tuple(self.rng.randint(lo,hi) for _ in range(max(1,min(4,int(spec.pauses)))))
            return EpisodePlan(spec.clip, pauses, spec)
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

    def started(self, plan: EpisodePlan, *, now: float | None = None) -> bool:
        """Consume an opportunity only when a renderer actually starts it."""
        now = self.clock() if now is None else now
        if self._active_plan is not None and self._active_plan.spec is not None:
            return False
        if plan.spec is not None and self.daily is not None:
            if not self.daily.started(plan.spec):
                return False
        self._active_plan = plan
        self._resume = None
        self._first_pending = False
        self._pending_until = float("-inf")
        self._hint = ""
        self._last = plan.name
        cooldown = getattr(plan.spec, "cooldown_s", SPECS[plan.name].cooldown if plan.name in SPECS else 300.)
        self._cooldowns[plan.name] = now + cooldown
        self._next = now + 45.
        return True

    def finished(self, *, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        active = self._active_plan
        self._active_plan = None
        if active is not None and active.spec is not None and self.daily is not None:
            self.daily.finished(active.spec)
        self.defer_until(now + 20.)

    def cancel(self, *, allow_read_resume: bool = False, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        active = self._active_plan
        self._active_plan = None
        if active and active.spec is not None and self.daily is not None:
            self.daily.cancel(active.spec)
        if (allow_read_resume and active is not None and active.name == "read"
                and active.spec is not None and not active.resumed):
            # Resume is a semantic new opening of the book. Never reuse a
            # half-drawn pose or allow a chain of re-interruptions.
            self._resume = (EpisodePlan("read",(4200,5200),active.spec,True),
                            now+8.,now+90.)
        elif not allow_read_resume:
            self._resume = None

    def defer_until(self, deadline: float) -> None:
        self._next = max(self._next, deadline)

    def discard(self) -> None:
        """Missing resources or a cancelled launch: don't retry stale art."""
        self._first_pending = False
        self._pending_until = float("-inf")
        self._hint = ""
        self._resume = None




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
    def __init__(self, *, clock=time.monotonic, local_hour=None, rng=None,
                 routine=None, routine_enabled=None):
        from datetime import datetime
        self.clock = clock
        self.hour = local_hour if local_hour is not None else lambda: datetime.now().hour
        self.rng = rng if rng is not None else random.Random()
        self.routine = routine
        self.routine_enabled = routine_enabled or (lambda: True)

    def profile(self, preference: str) -> NapProfile:
        base = nap_profile(self.hour(), preference)
        if self.routine is None or not self.routine_enabled():
            return base
        # A daily randomized rest window is a gentle bias. Explicit player
        # naps still settle by the true domain timer, not by this visual policy.
        if self.routine.should_rest():
            return NapProfile(tuple(max(180.,v*.8) for v in base.awake_s),
                              tuple(max(240.,v*1.6) for v in base.rest_s),
                              min(.78,base.chance+.10))
        if self.routine.nap_window():
            return NapProfile(tuple(v*.82 for v in base.awake_s),base.rest_s,
                              min(.74,base.chance+.10))
        return base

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
