"""Pure, paced desktop-pet social interactions. No Qt, IO, global input or rewards.

Host supplies actual visible state and confirmed play-rounds. An invitation is
only counted once the host really paints its invitation hotspot and confirms it.
The existing GameState remains the sole owner of inventory and activities.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
import math
import random
import time
from typing import Mapping
from uuid import uuid4

TOYS = frozenset({"ball", "paper_butterfly"})
MAX_DAILY_INVITATIONS = 6
SOCIAL_PACING = {
    "lively": ((240.,420.),(720.,1500.),6),
    "normal": ((300.,480.),(900.,1800.),6),
    "quiet": ((420.,720.),(1200.,2400.),4),
}
EMOTIONS = frozenset({"neutral","pleased","curious","embarrassed","annoyed",
                      "startled","disappointed","playful"})
ZONES = {"head":"head","pat":"head","ears":"ears","ear":"ears","tail":"tail",
         "flower":"flower","body":"body","play":"body","book":"book"}
BUSY = frozenset({"idle","read","garden","eat","shop","nap","sleep","visitor",
                  "weather","play","social","other"})
BLOCK_REASONS = frozenset({"neutral","disabled","hidden","quiet","panel",
                           "drag","holding","receipt","pause","clock_jump",
                           "busy","asset","exit","operation","touch",
                           "invite_not_shown","play_timeout"})
INVITE_WORDS = {
    "ball": "一起推推毛线球？",
    "paper_butterfly": "一起来玩会儿纸蝴蝶？",
}

@dataclass(frozen=True, slots=True)
class SocialContext:
    visible: bool=True
    enabled: bool=True
    quiet: bool=False
    blocked: bool=False
    dragging: bool=False
    holding: bool=False
    paused: bool=False
    priority: bool=False
    busy: str="idle"
    stage: str="idle"

@dataclass(frozen=True, slots=True)
class Invitation:
    token: str
    toy: str
    started_at: float
    deadline: float
    shown: bool=False

@dataclass(frozen=True, slots=True)
class PlaySession:
    token: str
    toy: str
    started_at: float
    deadline: float
    rounds: int
    completed: int=0

@dataclass(frozen=True, slots=True)
class Mood:
    kind: str
    source: str
    started_at: float
    short_until: float
    until: float

@dataclass(frozen=True, slots=True)
class SocialEvent:
    kind: str
    token: str=""
    toy: str=""
    emotion: str="neutral"
    line: str=""
    reason: str=""
    round_no: int=0
    rounds: int=0
    cancelled_token: str=""
    preserve_scene: bool=False
    zone: str=""
    reaction: str=""

def _context(value):
    if isinstance(value,SocialContext):
        result=value
    elif isinstance(value,Mapping):
        # Only fixed host booleans and enum context. Other keys have no effect.
        defaults=SocialContext()
        values={k:value.get(k,getattr(defaults,k)) for k in (
            "visible","enabled","quiet","blocked","dragging","holding","paused","priority","busy","stage")}
        for k in ("visible","enabled","quiet","blocked","dragging","holding","paused","priority"):
            if type(values[k]) is not bool:
                # Unknown context must not start an invitation or consume a round.
                return SocialContext(visible=False,enabled=False,busy="other")
        result=SocialContext(**values)
    else:
        return SocialContext(visible=False,enabled=False,busy="other")
    for k in ("visible","enabled","quiet","blocked","dragging","holding","paused","priority"):
        if type(getattr(result,k)) is not bool:
            return SocialContext(visible=False,enabled=False,busy="other")
    if not isinstance(result.busy,str) or result.busy not in BUSY:
        return replace(result,busy="other")
    return result

def _toys(values):
    if isinstance(values,str): values=(values,)
    try:
        return tuple(sorted({k for k in values if isinstance(k,str) and k in TOYS}))
    except TypeError:
        return ()

def _range(value,default):
    try:
        a,b=map(float,value)
        if math.isfinite(a) and math.isfinite(b) and 0<=a<=b:
            return a,b
    except (ValueError,TypeError):
        pass
    return default

def _valid_day(value):
    try:
        return date.fromisoformat(value).isoformat() if isinstance(value,str) else ""
    except ValueError:
        return ""

def _reason(context,*,touch=False,playing=False,invite=False):
    if not context.enabled:return "disabled"
    if not context.visible:return "hidden"
    if context.quiet and not touch:return "quiet"
    if context.blocked:return "panel"
    if context.dragging:return "drag"
    if context.holding:return "holding"
    if context.paused:return "pause"
    if context.priority:return "receipt"
    if not touch:
        allowed={"idle","social","play"} if playing else {"idle","social"} if invite else {"idle"}
        if context.busy not in allowed:return "busy"
    return ""


class SocialDirector:
    """One pending invite or one play scene, plus an expiring visual mood.

    Caller ticks on its existing visible-idle/frame loop. Host always tells us
    actual busy/hidden/blocked conditions. No timer/thread/sensing is created.
    Gameplay success needs sequential confirmed round receipts, never clicks
    alone; completion is emitted once and must not grant virtual inventory.
    """
    def __init__(self, *, clock=time.monotonic, wall=datetime.now, rng=None,
                 available=("ball",), budget=None, first_delay=(420.,720.),
                 interval=(1200.,2400.), gap_limit=12., day_limit=4, session_limit=4):
        self.clock,self.wall=clock,wall
        self.rng=rng if rng is not None else random.Random()
        self.available=_toys(available)
        self.first_delay=_range(first_delay,(420.,720.))
        self.interval=_range(interval,(1200.,2400.))
        self.gap_limit=max(2.,min(120.,float(gap_limit))) if isinstance(gap_limit,(int,float)) and math.isfinite(gap_limit) else 12.
        self.day_limit=max(1,min(MAX_DAILY_INVITATIONS,day_limit)) if type(day_limit) is int else 4
        self.session_limit=max(1,min(MAX_DAILY_INVITATIONS,session_limit)) if type(session_limit) is int else 4
        self._day=self._wall_day()
        self._day_count=self._session_count=0
        if isinstance(budget,Mapping):
            day,count=_valid_day(budget.get("day")),budget.get("shown")
            if day and day>=self._day and type(count) is int:
                self._day=day
                self._day_count=max(0,min(MAX_DAILY_INVITATIONS,count))
        now=self._now()
        self._next_due=now+self.rng.uniform(*self.first_delay)
        self._last_tick=now
        self._mood=None
        self._invitation=None
        self._play=None
        self._last_toy=""
        self._missed=0
        self._zone_touches={}
        self._last_touch=-math.inf
        self._last_line=-math.inf
        self._last_text=""
        self._last_reaction=""

    def configure_pacing(self,mode):
        """Use the existing frequency selector; never shorten a cooldown."""
        first,interval,limit=SOCIAL_PACING.get(mode,SOCIAL_PACING["normal"])
        old_first=self.first_delay
        self.first_delay,self.interval=first,interval
        self.day_limit=self.session_limit=limit
        if first[0]>old_first[0]:
            self._next_due=max(self._next_due,self._now()+first[0])

    def _wall_day(self):
        value=self.wall()
        return value.date().isoformat() if isinstance(value,datetime) else (
            value.isoformat() if isinstance(value,date) else "1970-01-01")

    def _now(self,now=None):
        value=self.clock() if now is None else now
        if not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError("SocialDirector requires a finite monotonic clock")
        return float(value)

    def _roll_day(self):
        today=self._wall_day()
        if today>self._day:
            self._day=today
            self._day_count=self._session_count=0
            self._missed=0
        # A wall-clock rollback never rerolls a daily budget.

    @property
    def invitation(self):
        return self._invitation

    @property
    def play(self):
        return self._play

    @property
    def active(self):
        return self._invitation or self._play

    @property
    def next_due(self):
        return self._next_due

    def budget_snapshot(self):
        """Scheduling metadata, never anger, relationship scores or a replay queue."""
        self._roll_day()
        return {"day":self._day,"shown":self._day_count}

    def mood(self,now=None):
        now=self._now(now)
        m=self._mood
        if m is None or now>=m.until or now<m.started_at:
            self._mood=None
            return None
        return m

    def _set_mood(self,kind,source,now):
        if kind=="neutral" or kind not in EMOTIONS:
            return
        short=self.rng.uniform(3.,7.) if kind in {"annoyed","disappointed"} else self.rng.uniform(1.5,4.5)
        self._mood=Mood(kind,source,now,now+short,now+self.rng.uniform(30.,90.))

    def _line(self,options,ctx,now,*,chance=1.):
        if ctx.quiet or now-self._last_line<10. or self.rng.random()>=chance:
            return ""
        choices=[s for s in options if s!=self._last_text] or list(options)
        if not choices:return ""
        text=self.rng.choice(choices)
        self._last_line,self._last_text=now,text
        return text

    def _reaction(self,options):
        # Keep variations local, contextual, and avoid immediately repeating
        # the exact same response when an alternative has actual artwork.
        choices=list(options)
        choice=self.rng.choices(choices,weights=[.3 if s==self._last_reaction else 1. for s in choices],k=1)[0]
        self._last_reaction=choice
        return choice

    def _spacing(self,now,outcome="normal"):
        lo,hi=self.interval
        delay=self.rng.uniform(lo,hi)
        if outcome=="later":delay=max(delay,(lo+hi)/2)
        elif outcome=="declined":delay=max(delay,hi)*1.25
        elif outcome=="timeout":delay*=1.+.15*min(self._missed,3)
        self._next_due=max(self._next_due,now+delay)

    def cancel(self,reason="neutral",*,now=None):
        now=self._now(now)
        reason=reason if isinstance(reason,str) and reason in BLOCK_REASONS else "neutral"
        old=self.active
        self._invitation=self._play=None
        if reason in {"quiet","hidden","disabled","pause","clock_jump","exit","panel","drag"}:
            self._mood=None
        if old is None:
            return None
        # No failure/anger/negative relation is ever assigned to cancellation,
        # no receipt or journal completion. An unshown asset failure is retry
        # throttled as well, not an endlessly re-offered invitation.
        if isinstance(old,Invitation) and not old.shown:
            self._next_due=max(self._next_due,now+min(60.,self.interval[0]))
        else:
            self._spacing(now)
        return SocialEvent("cancelled",old.token,old.toy,reason=reason)

    def _gap(self,now):
        elapsed=now-self._last_tick
        self._last_tick=now
        if elapsed<0 or elapsed>self.gap_limit:
            self._zone_touches.clear()
            self._last_touch=self._last_line=-math.inf
            self._mood=None
            event=self.cancel("clock_jump",now=now)
            self._next_due=(now+self.rng.uniform(*self.first_delay) if elapsed<0 else max(self._next_due,now+30.))
            return event,True
        return None,False

    def _choose_toy(self,available,weights=None):
        if not isinstance(weights,Mapping):
            choices=tuple(k for k in available if k!=self._last_toy) or available
            return self.rng.choice(choices)
        # Bounded positive habit bias, with only a mild recency penalty. Both
        # eligible toys retain a meaningful chance even at maximum preference.
        chances=[]
        for toy in available:
            v=weights.get(toy,1.)
            v=max(1.,min(1.6,v)) if type(v) in (int,float) and math.isfinite(v) else 1.
            chances.append(v*(.8 if toy==self._last_toy else 1.))
        return self.rng.choices(available,weights=chances,k=1)[0]

    def _expired_invite(self,now,ctx):
        old=self._invitation
        if old is None:return None
        if not old.shown:
            return self.cancel("invite_not_shown",now=now)
        self._invitation=None
        self._missed=min(3,self._missed+1)
        self._spacing(now,"timeout")
        kind="disappointed" if self.rng.random()<.5 else "neutral"
        self._set_mood(kind,"missed_moment",now)
        line=self._line(("那我先自己玩一会儿。","嗯……把玩具收好吧。"),ctx,now,chance=.45)
        return SocialEvent("timeout",old.token,old.toy,kind,line,"visible_timeout")

    def tick(self,context,*,now=None,available=None,weights=None):
        now,ctx=self._now(now),_context(context)
        self._roll_day()
        self.mood(now)
        event,jumped=self._gap(now)
        if jumped:return event
        choices=self.available if available is None else _toys(available)
        reason=_reason(ctx,playing=self._play is not None,invite=self._invitation is not None)
        if reason:
            if self.active:return self.cancel(reason,now=now)
            if reason in {"quiet","hidden","disabled","pause","panel","drag"}:
                self._mood=None
            self._next_due=max(self._next_due,now+30.)
            return None
        if self.active and self.active.toy not in choices:
            return self.cancel("asset",now=now)
        if self._invitation and now>=self._invitation.deadline:
            return self._expired_invite(now,ctx)
        if self._play and now>=self._play.deadline:
            return self.cancel("play_timeout",now=now)
        if self.active:return None
        if not choices or now<self._next_due or self._day_count>=self.day_limit or self._session_count>=self.session_limit:
            return None
        toy=self._choose_toy(choices,weights)
        token=uuid4().hex
        # The host gets a short provisional token. Only confirm_shown starts
        # the user's response window, actual daily budget, and invitation cadence.
        self._invitation=Invitation(token,toy,now,now+3.)
        return SocialEvent("invite",token,toy,"curious",INVITE_WORDS[toy])

    offer=tick

    def confirm_shown(self,token,context,*,now=None):
        now,ctx=self._now(now),_context(context)
        self._roll_day()
        _,jumped=self._gap(now)
        if jumped:return False
        invite=self._invitation
        if not invite or invite.token!=token or invite.shown:return False
        reason=_reason(ctx,invite=True)
        if reason or now>=invite.deadline or self._day_count>=self.day_limit or self._session_count>=self.session_limit:
            self.cancel(reason or "invite_not_shown",now=now)
            return False
        self._invitation=replace(invite,started_at=now,deadline=now+self.rng.uniform(15.,25.),shown=True)
        self._day_count+=1
        self._session_count+=1
        self._last_toy=invite.toy
        return True

    def respond(self,token,choice,context,*,now=None):
        now,ctx=self._now(now),_context(context)
        old=self._invitation
        if old is None or old.token!=token or not old.shown or not isinstance(choice,str) or choice not in {"accept","later","decline"}:
            return None
        event,jumped=self._gap(now)
        if jumped:return event
        reason=_reason(ctx,invite=True)
        if reason:return self.cancel(reason,now=now)
        if now>=old.deadline:return self._expired_invite(now,ctx)
        self._invitation=None
        if choice=="accept":
            self._missed=0
            rounds=self.rng.choice((2,2,3))
            self._play=PlaySession(old.token,old.toy,now,now+self.rng.uniform(20.,30.),rounds)
            self._set_mood("pleased","accepted_play",now)
            return SocialEvent("accepted",old.token,old.toy,"pleased",
                               self._line(("来啦！","好呀，轮到我啦。"),ctx,now),rounds=rounds)
        if choice=="later":
            self._spacing(now,"later")
            return SocialEvent("later",old.token,old.toy,line=self._line(("那晚点再玩吧。",),ctx,now))
        self._spacing(now,"declined")
        kind="annoyed" if self.rng.random()<.25 else "neutral"
        self._set_mood(kind,"declined_play",now)
        return SocialEvent("declined",old.token,old.toy,kind,
                           self._line(("好嘛，我自己玩。","那就先收好玩具。"),ctx,now,chance=.55))

    def start_play(self,toy,context,*,now=None):
        now,ctx=self._now(now),_context(context)
        cancelled,_=self._gap(now)
        if toy not in self.available or _reason(ctx) or self.active:
            return None
        rounds=self.rng.choice((2,2,3))
        token=uuid4().hex
        self._play=PlaySession(token,toy,now,now+self.rng.uniform(20.,30.),rounds)
        self._last_toy=toy
        self._set_mood("pleased","chosen_play",now)
        return SocialEvent("accepted",token,toy,"pleased",
                           self._line(("一起玩吧。","来啦！"),ctx,now),rounds=rounds,cancelled_token=cancelled.token if cancelled else "")

    def round_completed(self,token,round_no,context,*,now=None):
        now,ctx=self._now(now),_context(context)
        old=self._play
        # Actual successful render callback only, not on pointer press.
        if old is None or old.token!=token or type(round_no) is not int or round_no!=old.completed+1 or round_no>old.rounds:
            return None
        event,jumped=self._gap(now)
        if jumped:return event
        reason=_reason(ctx,playing=True)
        if reason:return self.cancel(reason,now=now)
        if now>=old.deadline:return self.cancel("play_timeout",now=now)
        if round_no<old.rounds:
            self._play=replace(old,completed=round_no,deadline=now+self.rng.uniform(20.,30.))
            self._set_mood("playful","shared_play",now)
            line=self._line(("接到啦！再来。","这次我来推回去。","嘿嘿，球跑到那边了。"),ctx,now,chance=.8) if old.toy=="ball" else ""
            return SocialEvent("round",old.token,old.toy,"playful",line,round_no=round_no,rounds=old.rounds)
        self._play=None
        self._spacing(now)
        self._set_mood("pleased","completed_play",now)
        return SocialEvent("completed",old.token,old.toy,"pleased",
                           self._line(("刚刚好，玩具收好啦。","嘿嘿，玩够啦。"),ctx,now),round_no=round_no,rounds=old.rounds)

    play_round=round_completed

    def touch(self,zone,context,*,now=None):
        now,ctx=self._now(now),_context(context)
        zone=ZONES.get(zone) if isinstance(zone,str) else None
        if zone is None or (zone=="book" and not (ctx.busy=="read" and ctx.stage=="hold")):
            return None
        gap_event,_=self._gap(now)
        if _reason(ctx,touch=True) or now-self._last_touch<.65:return None
        last,count=self._zone_touches.get(zone,(-math.inf,0))
        if now-last<.8:return None
        count=min(6,count+1) if 0<=now-last<=30. else 1
        self._zone_touches[zone]=(now,count)
        self._last_touch=now

        cancelled=self.cancel("touch",now=now) if self.active else gap_event
        busy=ctx.busy
        preserving=busy not in {"idle","social"}
        reaction=""
        if busy in {"sleep","nap"}:
            if zone=="head" and count<=2:
                emotion,options="pleased",("唔……再睡一小会儿。",)
            elif zone in {"tail","ears"}:
                emotion,options=("annoyed",("唔……别挠那里嘛。",)) if count>=2 else ("startled",("喵？！",))
            else:
                emotion,options="curious",("……嗯？",)
        elif busy=="read" and ctx.stage in ("hold","reply"):
            if zone=="book":
                emotion="curious"
                options=("你也想看看这页？","这页很好看呢。","喏，书在这儿。")
                reaction="read_page"
            elif zone in {"tail","ears"} or count>=3:
                emotion="annoyed" if count>=2 or zone=="tail" else "startled"
                options=("唔，等我读完嘛。","差一点忘了读到哪里。","喵，先让我看完这一页。")
                reaction="read_disturbed"
            else:
                reaction=self._reaction(("read_glance","read_pleased"))
                emotion="pleased" if reaction=="read_pleased" else "curious"
                options=("嗯？你也在呀。","摸一下就好哦，我还没读完。","好啦，我继续看书喵。")
        elif busy in {"read","shop","eat","garden","weather","visitor","play","other"}:
            if zone in {"tail","ears"} or count>=3:
                emotion="annoyed" if count>=2 or zone=="tail" else "startled"
                options=("唔，先等我忙完这一小下嘛。","喵，别急。")
            else:
                emotion,options="curious",("等我一下。",)
        elif zone=="head":
            emotion,options=("annoyed",("好啦，让我喘口气嘛。","喵，头发都要乱啦。")) if count>=4 else ("pleased",("嗯嗯，舒服。","喵，今天也摸摸头呀。","就坐这里陪你一会儿。"))
            if emotion=="pleased":
                reaction=self._reaction(("pat","pleased"))
        elif zone=="tail":
            emotion,options=("annoyed",("哼，不许一直拽尾巴。",)) if count>=2 else ("startled",("尾巴！喵？！",))
        elif zone=="ears":
            emotion,options=("annoyed",("耳朵有点痒啦。",)) if count>=3 else ("embarrassed",("耳朵可敏感着呢。",))
        elif zone=="flower":
            emotion,options=("annoyed",("我的发卡要歪啦。",)) if count>=3 else ("curious",("小太阳发卡？",))
        else:
            emotion,options=("annoyed",("好啦，歇一会儿嘛。",)) if count>=5 else ("playful",("喵，抓到啦。",))
        # Repeated clicks remain harmless: no scores, damage, debt or commands.
        self._set_mood(emotion,"touch:"+zone,now)
        if emotion in ("annoyed","startled"):
            self._next_due=max(self._next_due,now+90.)
        return SocialEvent("touch",emotion=emotion,
                           line=self._line(options,ctx,now,chance=1. if zone=="book" else .82),
                           reason="busy_touch" if preserving else "local_touch",
                           cancelled_token=cancelled.token if cancelled else "",
                           preserve_scene=preserving,zone=zone,reaction=reaction)

    decide_touch=touch
