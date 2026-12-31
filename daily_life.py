"""Sundot V4: pure daily-life plan, chooser and bounded confirmed facts.

Only renderer-verified keys are selectable; real food, sleep, visitors and
explicit interactions are not auto-selected here. No Qt/network/game resources.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import tempfile
import time

DAY_BOUNDARY = 4
SCHEMA = 1
MAX_HISTORY, MAX_MEMORIES, MAX_DAYS, MAX_EVENT_IDS = 32, 24, 8, 96
MAX_FILE_BYTES = 65536
PHASES = ("dawn", "morning", "noon", "afternoon", "dusk", "evening", "night")
DAYTIME = frozenset(PHASES[:-1])
ALL_PHASES = frozenset(PHASES)
EARLY = frozenset({"dawn", "morning"})
LATE = frozenset({"evening", "night"})
REST_PHASES = frozenset({"dawn", "noon", "afternoon", "evening", "night"})
HABIT_KEYS = ("read", "garden", "play", "rest")
SOCIAL_TOYS = ("ball", "paper_butterfly")
# Counts beyond four are still real shown invitations, not a new currency.
from social_interaction import MAX_DAILY_INVITATIONS
SOCIAL_EVIDENCE_DAYS = 7
SOCIAL_EVIDENCE_AGE = 14
WEATHER_PRIMARY = ("storm", "snow", "rain", "drizzle", "fog", "overcast", "partly_cloudy", "clear")
WEATHER_ALIASES = {
    "sunny": "clear", "sun": "clear", "cloudy": "partly_cloudy",
    "partlycloudy": "partly_cloudy", "cloud": "partly_cloudy", "gray": "overcast",
    "light_rain": "drizzle", "heavy_rain": "rain", "thunderstorm": "storm",
    "thunder": "storm", "windy": "wind", "mist": "fog", "heat": "hot", "chilly": "cold",
}
FACT_KEYS = frozenset({
    "flower_present", "flower_bloomed", "sunflower_bloomed", "recent_flower", "recent_food",
    "recent_play", "recent_visitor", "bookmarked", "real_sleep", "woke",
    "wander_allowed", "quiet", "active_read", "prop_out", "ball_out",
    "real_stand", "has_anchor", "hungry", "has_food", "multiple_foods",
    "empty_food", "user_interacting", "actual_new_flower", "new_result",
    "after_activity",
})
FACT_KINDS = frozenset({"visitor", "flower", "food", "bookmark", "pet", "play", "sleep", "activity"})
LIVE_FACTS = {"visitor": ("recent_visitor", 240.), "flower": ("recent_flower", 300.),
              "food": ("recent_food", 120.), "play": ("recent_play", 180.),
              "activity": ("after_activity", 180.)}
PLAYER_ACTIONS = {
    "read": "read", "book": "read", "garden": "garden", "water": "garden",
    "plant": "garden", "flower": "garden", "play": "play", "toy": "play",
    "nap": "rest", "sleep": "rest", "rest": "rest",
    "pet": None, "pat": None, "ear": None, "ears": None, "tail": None,
    "head": None, "hello": None, "wave": None, "feed": None, "snack": None,
    "show": None, "drag": None, "shop": None, "photo": None,
}

def _day_minute(at):
    day, minute = at.date(), at.hour * 60 + at.minute
    if minute < DAY_BOUNDARY * 60:
        day -= timedelta(days=1)
        minute += 1440
    return day, minute

def _parse_at(value):
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) and len(value) <= 48 else None
    except ValueError:
        return None

def _age(now, then):
    try:
        return (now - then).total_seconds()
    except (TypeError, AttributeError):
        return None

def _valid_date(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        return None

def _safe_key(value):
    # Store compact game-domain identifiers, never arbitrary user text.
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", value) else ""

def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def normalize_weather(values):
    """Fresh classified observations only; caller checks data age/consent."""
    if isinstance(values, str):
        values = (values,)
    seen = set()
    for value in values or ():
        if isinstance(value, str):
            k = value.strip().lower().replace("-", "_").replace(" ", "_")
            seen.add(WEATHER_ALIASES.get(k, k))
    result = {next((w for w in WEATHER_PRIMARY if w in seen), "")}
    result.discard("")
    if "wind" in seen:
        result.add("wind")
    if ("hot" in seen) != ("cold" in seen):
        result.add("hot" if "hot" in seen else "cold")
    return frozenset(result)

@dataclass(frozen=True)
class DailyPlan:
    day: date
    wake: int
    lunch: int
    nap: int | None
    dusk: int
    dinner: int
    tidy: int
    sleep: int
    interests: tuple[str, ...]
    rare_limit: int

    @classmethod
    def for_day(cls, day, seed):
        # Stable across Python's process-randomized hash and every restart.
        rng = random.Random(int(_digest(f"{seed}:{day.isoformat()}")[:16], 16))
        wake, lunch = rng.randint(420, 570), rng.randint(695, 790)
        nap = rng.randint(max(790, lunch + 45), 915) if rng.random() < .65 else None
        dusk = rng.randint(1005, 1120)
        dinner = rng.randint(max(1065, dusk + 30), 1200)
        sleep = rng.randint(1320, 1470)
        tidy = rng.randint(max(1275, sleep - 95, dinner + 40), min(1410, sleep - 25))
        interests = tuple(rng.sample(HABIT_KEYS, rng.choice((1, 1, 2))))
        rare = rng.choices((0, 1, 2), (15, 55, 30), k=1)[0]
        return cls(day, wake, lunch, nap, dusk, dinner, tidy, sleep, interests, rare)

    @property
    def anchors(self):
        return {k: getattr(self, k) for k in ("wake", "lunch", "nap", "dusk", "dinner", "tidy", "sleep")}

@dataclass(frozen=True)
class BehaviorSpec:
    id: str
    label: str
    clip: str
    category: str
    frequency: str
    phases: frozenset[str] = DAYTIME
    needs_all: frozenset[str] = frozenset()
    needs_any: frozenset[str] = frozenset()
    weather: frozenset[str] = frozenset()
    anchor: str = ""
    trigger_only: bool = False
    cooldown_s: float = 540.
    rest_range: tuple[int, int] = (5000, 7800)
    pauses: int = 3
    settle_ms: int = 4000
    weight: float = 1.0
    partial: bool = False
    text: str = ""

    @property
    def once(self):
        return self.frequency in {"R", "S"}

    @property
    def name(self):
        return self.clip

def _spec(id, label, clip, category, freq="C", *, phases=DAYTIME, all=(), any=(),
          weather=(), anchor="", external=False, partial=False, weight=1.,
          rest=(5000, 7800), pauses=3, settle=4000, text=""):
    cooldown = {"R": 1800., "C": 540., "U": 1500., "S": 3600., "E": 900.}[freq]
    return BehaviorSpec(id, label, clip, category, freq, frozenset(phases),
                        frozenset(all), frozenset(any), frozenset(weather),
                        anchor, external, cooldown, rest, pauses, settle,
                        weight, partial, text)


# 56 semantic candidates. Distinct keys only; an old "read" clip cannot
# activate a newer resume, bookmark or sketch sequence.
DAILY_BEHAVIORS = (
    _spec("A01", "自然起床", "wake_full", "rest", "R", phases=EARLY, all=("real_sleep",), anchor="wake", external=True),
    _spec("A02", "回笼觉", "snooze", "rest", "U", phases=EARLY, all=("real_sleep",), anchor="wake", external=True),
    _spec("A03", "起床收拾", "wake_tidy", "groom", "R", phases=EARLY, all=("woke",), anchor="wake"),
    _spec("A04", "晨间问候", "morning_greet", "groom", "R", phases=EARLY, anchor="wake"),
    _spec("A05", "午睡迷糊", "nap_wake", "rest", "U", phases=REST_PHASES, all=("real_sleep",), external=True),
    _spec("B06", "自主取点心", "snack", "food", "E", all=("hungry", "has_food"), external=True),
    _spec("B07", "挑选点心", "choose_snack", "food", "U", all=("hungry", "multiple_foods"), external=True),
    _spec("B08", "用餐仪式", "meal", "food", "R", all=("hungry", "has_food"), external=True),
    _spec("B09", "嘴角碎屑", "crumbs", "food", "U", all=("recent_food",)),
    _spec("B10", "空篮找食", "empty_basket", "food", "E", all=("empty_food", "hungry"), external=True),
    _spec("B11", "饭后满足", "after_meal", "rest", "C", all=("recent_food",)),
    _spec("C12", "整理发卡", "groom", "groom", rest=(2600, 4200), settle=1800),
    _spec("C13", "理顺耳朵", "groom_ear", "groom", "U"),
    _spec("C14", "整理尾巴", "groom_tail", "groom"),
    _spec("C15", "整理衣角", "groom_clothes", "groom", all=("real_stand",)),
    _spec("C16", "小镜子", "mirror", "groom", "U"),
    _spec("C17", "收拾身边", "tidy_prop", "groom", "U", all=("prop_out",)),
    _spec("D18", "翻绘本", "read", "read", rest=(5000, 8000), settle=3500),
    _spec("D19", "续读", "read_resume", "read", "U", all=("bookmarked",)),
    _spec("D20", "看到有趣一页", "read_funny", "read", "U", all=("active_read",), external=True),
    _spec("D21", "画小花", "draw_flower", "read", "U"),
    _spec("D22", "折纸", "fold_paper", "read", "S"),
    _spec("D23", "写日记", "diary", "read", "S", any=("recent_visitor", "recent_flower"), rest=(4200, 6500)),
    _spec("E24", "追毛线球", "chase_ball", "play", all=("wander_allowed",)),
    _spec("E25", "坐着拨球", "play", "play", rest=(3800, 5600), settle=3000),
    _spec("E26", "捡球", "retrieve_ball", "play", "U", all=("ball_out",)),
    _spec("E27", "和尾巴斗智", "tail_game", "play", "U"),
    _spec("E28", "纸蝶玩具", "paper_butterfly", "play", "U"),
    _spec("E29", "不倒翁", "roly_poly", "play", "S"),
    _spec("F30", "小范围巡视", "wander", "walk", all=("wander_allowed",), external=True),
    _spec("F31", "换落脚点", "new_perch", "walk", "U", all=("wander_allowed", "has_anchor"), external=True),
    _spec("F32", "好奇探头", "peek", "walk", "U", any=("prop_out", "recent_visitor")),
    _spec("F33", "伸伸懒腰", "stretch", "groom", rest=(2600, 4000), pauses=2, settle=1800, partial=True),
    _spec("F34", "久坐换姿", "shift_pose", "walk"),
    _spec("G35", "照看向日葵", "garden", "garden", all=("sunflower_bloomed",), rest=(3800, 6200), settle=5500),
    _spec("G36", "闻花", "smell_flower", "garden", "U", all=("flower_bloomed",)),
    _spec("G37", "整理花盆", "tidy_pot", "garden", "U", all=("flower_present",)),
    _spec("G38", "新花欣赏", "admire_new_flower", "garden", "S", all=("actual_new_flower",)),
    _spec("G39", "小动物来访", "visitor", "garden", "E", all=("recent_visitor",), external=True),
    _spec("G40", "黄昏巡视", "dusk_flower", "garden", "R", phases={"dusk", "evening"}, all=("flower_present",), anchor="dusk"),
    _spec("H41", "摸头反应", "pat", "pet", "E", external=True),
    _spec("H42", "耳朵反应", "ear", "pet", "E", external=True),
    _spec("H43", "尾巴反应", "tail", "pet", "E", external=True),
    _spec("H44", "好奇挥手", "wave", "pet", "U", all=("user_interacting",), external=True),
    _spec("H45", "展示花或明信片", "show_flower", "pet", "S", all=("user_interacting", "new_result"), external=True),
    _spec("H46", "重新陪伴", "reappear", "pet", "E", external=True),
    _spec("I47", "午后趴睡", "nap", "rest", "U", phases=REST_PHASES, anchor="nap", external=True),
    _spec("I48", "发呆", "observe", "rest", phases=ALL_PHASES),
    _spec("I49", "抱垫歇息", "cushion", "rest", any=("recent_food", "recent_play", "after_activity")),
    _spec("I50", "喝一小口茶", "tea", "rest", rest=(3500, 6000), pauses=2, settle=5000),
    _spec("I51", "自己缓一缓", "relax", "rest", "U", any=("recent_play", "after_activity")),
    _spec("J52", "睡前收玩具", "bedtime_toy", "rest", "R", phases=LATE, all=("ball_out",), anchor="tidy"),
    _spec("J53", "睡前书签", "bedtime_bookmark", "read", "R", phases=LATE, all=("active_read",), anchor="tidy", external=True),
    _spec("J54", "铺床", "bed_setup", "rest", "R", phases=LATE, anchor="tidy"),
    _spec("J55", "自然入睡", "sleep", "rest", "R", phases=LATE, anchor="sleep", external=True),
    _spec("J56", "深夜翻身", "sleep_turn", "rest", "U", phases={"night"}, all=("real_sleep",), external=True),
)
# Honest stage-A fragments, not claims of the full related discussion chain.
PARTIAL_BEHAVIORS = (
    _spec("J54a", "睡前打哈欠", "yawn", "rest", "R", phases=LATE, anchor="tidy", rest=(2000, 3600), pauses=2, settle=4500, partial=True),
    _spec("I49a", "抱毯歇息", "blanket", "rest", "C", phases=REST_PHASES, rest=(5000, 9000), pauses=2, settle=5000, partial=True),
)

_WEATHER_ROWS = (
    ("W01", "晴日眯眼伸展", "weather_sun", "clear"),
    ("W02", "整理袖珍晒盘", "weather_sun_seeds", "clear"),
    ("W03", "晴窗端详盆花", "weather_sun_pot", "clear"),
    ("W04", "翻晴云卡", "weather_cloud", "partly_cloudy"),
    ("W05", "云板后探头", "weather_cloud_peek", "partly_cloudy"),
    ("W06", "寻找晒暖角落", "weather_cloud_walk", "partly_cloudy"),
    ("W07", "暖灯阅读", "weather_overcast", "overcast"),
    ("W08", "给盆花配暖布", "weather_overcast_cloth", "overcast"),
    ("W09", "抱垫看灰天卡", "weather_overcast_card", "overcast"),
    ("W10", "叶杯接想象露珠", "weather_drizzle", "drizzle"),
    ("W11", "试小雨斗篷", "weather_drizzle_cape", "drizzle"),
    ("W12", "擦拭花叶", "weather_drizzle_leaf", "drizzle"),
    ("W13", "撑开再收好小伞", "weather_rain", "rain"),
    ("W14", "袖珍屋檐下安置盆花", "weather_rain_pot", "rain"),
    ("W15", "归置小毛巾雨具", "weather_rain_towel", "rain"),
    ("W16", "抱枕护耳", "weather_storm", "storm"),
    ("W17", "灯下裹毯", "weather_storm_lamp", "storm"),
    ("W18", "花盆旁歇息", "weather_storm_pot", "storm"),
    ("W19", "风中护发卡", "weather_wind", "wind"),
    ("W20", "转动纸风车", "weather_wind_pinwheel", "wind"),
    ("W21", "系丝带压纸签", "weather_wind_ribbon", "wind"),
    ("W22", "举袖珍灯笼", "weather_fog", "fog"),
    ("W23", "擦虚拟玻璃牌", "weather_fog_glass", "fog"),
    ("W24", "近看盆花", "weather_fog_pot", "fog"),
    ("W25", "团虚拟小雪球", "weather_snow", "snow"),
    ("W26", "给盆花盖小布", "weather_snow_cloth", "snow"),
    ("W27", "细看雪花剪纸", "weather_snow_paper", "snow"),
    ("W28", "拿圆扇乘凉", "weather_hot", "hot"),
    ("W29", "捧冰凉小杯", "weather_hot_cup", "hot"),
    ("W30", "靠凉垫歇息", "weather_hot_mat", "hot"),
    ("W31", "围巾搓手", "weather_cold", "cold"),
    ("W32", "拉起小毯", "weather_cold_blanket", "cold"),
    ("W33", "织一段围巾", "weather_cold_knit", "cold"),
)
_WEATHER_PLANT = {"W03", "W08", "W12", "W14", "W18", "W24", "W26"}
WEATHER_BEHAVIORS = tuple(
    _spec(id, label, clip, "weather", "U", weather=(weather,),
          all=("flower_present",) if id in _WEATHER_PLANT else ("wander_allowed",) if id == "W06" else (),
          phases={"dawn", "morning", "noon", "afternoon"} if id in {"W01", "W02", "W03", "W06"} else DAYTIME,
          external=id == "W06", weight=.85)
    for id, label, clip, weather in _WEATHER_ROWS
)
# Lines match the first-slice, authored weather renderer. They describe
# virtual props and the user's selected city's weather, never room sensors.
WEATHER_LINES = {
    "weather_sun": ("借一点晴天的好心情。", "小太阳发卡也想晒晒光。", "晴天嘛，舒服地伸个懒腰。"),
    "weather_cloud": ("给太阳翻张卡片，等它露个脸。", "多云也有多云的悠闲。", "云朵在和太阳玩捉迷藏呢。"),
    "weather_overcast": ("阴天嘛，给小小的世界开盏暖灯。", "灰蒙蒙的时候，灯下看书也挺好。", "慢慢读，今天不赶时间。"),
    "weather_drizzle": ("天气资料里有细雨，接一颗想象中的小露珠吧。", "叶子小杯，接住绘本里的小雨滴。", "小雨天，慢一点也很好。"),
    "weather_rain": ("下雨的天气里，小伞该出场啦。", "给我的迷你小世界撑一把伞。", "喵，雨天也可以慢慢过。"),
    "weather_storm": ("天气资料说有雷雨，先抱抱小垫子。", "雷雨天的小故事，还是安静窝着吧。", "抱着靠垫，就当给自己一点勇气。"),
    "weather_wind": ("天气资料说风不小，先扶好发卡。", "小太阳发卡可不能跑掉！", "给自己的头发整理一下。"),
    "weather_fog": ("雾天的小故事，举一盏灯笼就好。", "灯笼亮着，慢慢看看。", "有一点雾，想给小世界添一点暖光。"),
    "weather_snow": ("天气资料里有雪，团个想象中的小雪球吧。", "虚拟小白团，乖乖待好。", "雪天的小世界也有自己的小乐趣。"),
    "weather_hot": ("室外天气偏热，给小世界扇两下风。", "圆扇出场，今天想慢慢过。", "天气资料说炎热，坐着歇一歇好了。"),
    "weather_cold": ("天气资料说冷了，给自己围条小围巾。", "围巾暖暖，心情也暖暖。", "喵，先搓搓手再做别的。"),
    "weather_sun_seeds": ("小晒盘里摆几颗想象中的种子。", "借个晴天，把迷你晒盘整理好。", "晒一晒的小故事，可不增加真实种子喔。"),
    "weather_cloud_peek": ("从云朵玩具后面探个头。", "喵，云朵把太阳藏在哪儿啦？", "多云天也能玩一点小把戏。"),
    "weather_overcast_card": ("灰天卡片，今天也有温柔的颜色。", "抱着软垫看一会儿阴天小卡。", "不见太阳的时候，也可以发会儿呆。"),
    "weather_drizzle_leaf": ("细雨的小故事，给花叶擦擦水珠。", "小叶子也值得轻轻照料。", "慢一点，别碰坏花叶。"),
    "weather_rain_towel": ("雨天小剧场结束，先把小毛巾收好。", "给自己的小雨具整理一下。", "喵，擦擦虚拟小水珠，再归位。"),
    "weather_storm_lamp": ("雷雨天气里，给小世界添盏暖灯。", "裹好小毯，留一点温暖的灯光。", "不着急，抱着小毯安静一会儿。"),
    "weather_wind_pinwheel": ("纸风车转一转，喵。", "给风天一个小小的纸玩具。", "小风车今天有机会出场啦。"),
    "weather_fog_glass": ("擦一擦故事里的小玻璃牌。", "雾蒙蒙的小牌，擦亮就能看看啦。", "喵，先把小玻璃道具擦干净。"),
    "weather_snow_paper": ("剪个纸上的小雪花，留一点冬日情趣。", "纸雪花也很漂亮，灯下看看。", "喵，这一朵雪花不会融掉。"),
    "weather_hot_cup": ("室外天气偏热，抱个凉杯休息会儿。", "凉凉的虚拟小杯，捧一下。", "今天就慢悠悠地喝一小口吧。"),
    "weather_cold_knit": ("天气资料说冷了，织两针小围巾。", "这段围巾慢慢织就好。", "喵，给自己的小世界添一点针织温暖。"),
}

CATALOG = {s.id: s for s in (*DAILY_BEHAVIORS, *WEATHER_BEHAVIORS, *PARTIAL_BEHAVIORS)}
CLIPS = {s.clip: s for s in CATALOG.values()}
STAGE_A_CLIPS = frozenset({"read", "garden", "play", "stretch", "groom", "tea", "diary", "yawn", "blanket"})
_PHASE_WEIGHT = {
    "dawn": {"groom": 2.2, "read": 1., "garden": 1.25, "play": .55, "rest": .65, "weather": .8},
    "morning": {"groom": .9, "read": 1.4, "garden": 1.4, "play": 1., "rest": .65, "weather": 1.},
    "noon": {"groom": .75, "read": .9, "garden": .9, "play": .65, "rest": 1.7, "weather": 1.},
    "afternoon": {"groom": .9, "read": 1., "garden": 1.25, "play": 1.65, "rest": 1., "weather": 1.},
    "dusk": {"groom": .9, "read": .85, "garden": 1.65, "play": .85, "rest": 1.2, "weather": 1.},
    "evening": {"groom": .8, "read": 1.45, "garden": .65, "play": .55, "rest": 1.55, "weather": .8},
    "night": {"groom": .25, "read": .4, "garden": .3, "play": .2, "rest": 2., "weather": .3},
}
_PREF_CATEGORY = {"nap": "rest", "rest": "rest", "read": "read", "garden": "garden", "play": "play"}

def _get_spec(value):
    if isinstance(value, BehaviorSpec):
        return CATALOG.get(value.id) if CATALOG.get(value.id) == value else None
    return (CATALOG.get(value) or CLIPS.get(value)) if isinstance(value, str) else None

def available_behaviors(available):
    specs = {s.id for value in available or () if (s := _get_spec(value)) is not None}
    return tuple(s for s in CATALOG.values() if s.id in specs)

def _blank(seed=None):
    return dict(schema=SCHEMA, seed=seed or secrets.token_hex(16), max_day="", days={},
                history=[], memories=[], habits={}, event_ids=[], bookmark=False, last_weather_speech="",
                social_budget={}, social_preferences={})


def _over_nested(text: str, limit: int = 32) -> bool:
    # Check before JSON decoding so even deeply nested arrays accepted by
    # some interpreter versions remain inert. Brackets in strings are data.
    depth, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == chr(92):
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > limit:
                return True
        elif char in "]}":
            depth -= 1
    return False


class DailyLife:
    """Bounded game-local JSON sidecar; does not touch inventory/main save."""
    def __init__(self, path=None, *, wall=datetime.now, clock=time.monotonic, rng=None):
        self.path = Path(path) if path is not None else None
        self.wall, self.clock = wall, clock
        self.rng = rng if rng is not None else random.Random()
        self._data = _blank()
        self._active = None
        self._weather_line_attempted = False
        self._last_weather_line = float("-inf")
        self._last_start, self._last_category, self._live, self._player_throttle = {}, {}, {}, {}
        self._write_disabled = False
        self.last_save_error = None
        if self.path is not None:
            self._load()

    def _now(self, at=None):
        value = self.wall() if at is None else at
        if not isinstance(value, datetime):
            raise TypeError("DailyLife expects local datetime")
        return value

    def _load(self):
        try:
            with self.path.open("rb") as file:
                content = file.read(MAX_FILE_BYTES + 1)
            if len(content) > MAX_FILE_BYTES:
                self._write_disabled = True
                raise ValueError("daily-life sidecar too large")
            text = content.decode("utf-8")
            if _over_nested(text):
                self._write_disabled = True
                raise ValueError("daily-life sidecar too deeply nested")
            raw = json.loads(text)
            if not isinstance(raw, dict):
                raise ValueError("invalid daily-life sidecar")
            if raw.get("schema") != SCHEMA:
                self._write_disabled = True
                raise ValueError("unsupported daily-life sidecar schema")
            seed = raw.get("seed")
            if not isinstance(seed, str) or not re.fullmatch(r"[0-9a-f]{32}", seed):
                raise ValueError("invalid daily-life seed")
            out = _blank(seed)
            md = _valid_date(raw.get("max_day"))
            if md:
                out["max_day"] = md.isoformat()
            days = raw.get("days")
            if isinstance(days, dict):
                for k, v in sorted(days.items())[-MAX_DAYS:]:
                    if not _valid_date(k) or not isinstance(v, dict):
                        continue
                    ids, rare = v.get("ids"), v.get("rare", 0)
                    spoken = v.get("weather_spoken", [])
                    out["days"][k] = {
                        "ids": list(dict.fromkeys(x for x in ids if isinstance(x, str) and x in CATALOG))
                               if isinstance(ids, list) else [],
                        "rare": min(2, max(0, rare)) if type(rare) is int else 0,
                        "weather_spoken": list(dict.fromkeys(w for w in spoken if isinstance(w,str) and w in {*WEATHER_PRIMARY,"wind","hot","cold"})) if isinstance(spoken,list) else [],
                    }
                out["max_day"] = max(out["max_day"], *out["days"], "")
            for key, limit in (("history", MAX_HISTORY), ("memories", MAX_MEMORIES)):
                rows = raw.get(key)
                if not isinstance(rows, list):
                    continue
                for row in rows[-limit:]:
                    if not isinstance(row, dict) or (at := _parse_at(row.get("at"))) is None:
                        continue
                    if key == "history":
                        id_ = row.get("id")
                        if isinstance(id_, str) and id_ in CATALOG:
                            out[key].append({"id": id_, "at": at.isoformat(timespec="seconds")})
                    else:
                        kind = row.get("kind")
                        if isinstance(kind, str) and (kind in FACT_KINDS or kind in {"player", "rare"}):
                            out[key].append({"kind": kind, "value": _safe_key(row.get("value")),
                                             "at": at.isoformat(timespec="seconds")})
            habits = raw.get("habits")
            if isinstance(habits, dict):
                for k in HABIT_KEYS:
                    row = habits.get(k)
                    if not isinstance(row, dict):
                        continue
                    amount, at = row.get("weight"), _parse_at(row.get("at"))
                    if type(amount) in (int, float) and math.isfinite(amount) and at is not None:
                        out["habits"][k] = {"weight": max(0., min(3., amount)),
                                              "at": at.isoformat(timespec="seconds")}
            # Optional V4.2 fields: no schema change, no relationship score.
            budget = raw.get("social_budget")
            if isinstance(budget, dict):
                day, count = _valid_date(budget.get("day")), budget.get("shown")
                if day is not None and type(count) is int:
                    out["social_budget"] = {"day": day.isoformat(), "shown": max(0,min(MAX_DAILY_INVITATIONS,count))}
            preferences = raw.get("social_preferences")
            if isinstance(preferences, dict):
                for toy in SOCIAL_TOYS:
                    rows = preferences.get(toy)
                    if not isinstance(rows,list):
                        continue
                    dates = sorted({r for r in rows if _valid_date(r) is not None})
                    if dates:
                        out["social_preferences"][toy] = dates[-SOCIAL_EVIDENCE_DAYS:]
            ids = raw.get("event_ids")
            if isinstance(ids, list):
                out["event_ids"] = list(dict.fromkeys(s for s in ids[-MAX_EVENT_IDS:]
                    if isinstance(s, str) and re.fullmatch(r"[0-9a-f]{64}", s)))
            out["bookmark"] = raw.get("bookmark") is True
            last_speech = _parse_at(raw.get("last_weather_speech"))
            if last_speech is not None:
                out["last_weather_speech"] = last_speech.isoformat(timespec="seconds")
            self._data = out
        except FileNotFoundError:
            # Even a fresh untouched day keeps the same random seed.
            self._save()
        except (OSError, UnicodeError, RecursionError) as exc:
            # An inaccessible or structurally unmanageable original must
            # not be overwritten merely because normal activity continued.
            self._write_disabled = True
            self.last_save_error = str(exc)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            # Preserve the historical repair-on-confirmed-event behavior for
            # syntactic damage, but future schema remains read-only.
            self.last_save_error = str(exc)

    def _save(self, candidate=None) -> bool:
        target = self._data if candidate is None else candidate
        if self._write_disabled:
            return False
        if self.path is None:
            self._data = target
            return True
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            blob = json.dumps(target, ensure_ascii=False, separators=(",", ":"))
            if len(blob.encode("utf-8")) > MAX_FILE_BYTES:
                raise ValueError("daily-life sidecar bound exceeded")
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                    dir=self.path.parent, prefix=".daily-life-", suffix=".tmp",
                    delete=False) as f:
                temp = Path(f.name)
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)
            self._data = target
            self.last_save_error = None
            return True
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.last_save_error = str(exc)
            return False
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass

    def plan(self, at=None):
        day, _ = _day_minute(self._now(at))
        return DailyPlan.for_day(day, self._data["seed"])

    def phase(self, at=None):
        at = self._now(at)
        minute = at.hour * 60 + at.minute
        for low, high, name in ((360,570,"dawn"), (570,700,"morning"), (700,840,"noon"),
            (840,1050,"afternoon"), (1050,1210,"dusk"), (1210,1410,"evening")):
            if low <= minute < high:
                return name
        return "night"

    def should_rest(self, at=None):
        at = self._now(at)
        _, minute = _day_minute(at)
        p = self.plan(at)
        return minute >= p.sleep or minute < p.wake

    def nap_window(self, at=None):
        at = self._now(at)
        _, minute = _day_minute(at)
        anchor = self.plan(at).nap
        return anchor is not None and anchor <= minute <= min(anchor + 75, 930)

    def meal_window(self, at=None):
        """Soft ritual context only; never creates food or charges inventory."""
        at = self._now(at)
        _, minute = _day_minute(at)
        p = self.plan(at)
        for kind in ("lunch", "dinner"):
            if abs(minute - getattr(p, kind)) <= 35:
                return kind
        return ""

    def dusk_window(self, at=None):
        """Bias an already eligible garden/rest action around the daily anchor."""
        at = self._now(at)
        _, minute = _day_minute(at)
        return abs(minute - self.plan(at).dusk) <= 45

    def _day_entry(self, day, *, create=False):
        key = day.isoformat()
        if not create:
            return self._data["days"].get(key, {"ids": (), "rare": 0, "weather_spoken": ()})
        entry = self._data["days"].setdefault(key, {"ids": [], "rare": 0, "weather_spoken": []})
        self._data["max_day"] = max(key, self._data["max_day"])
        for old in sorted(self._data["days"])[:-MAX_DAYS]:
            del self._data["days"][old]
        return entry

    def habits(self, at=None):
        now = self._now(at)
        out = {}
        for key in HABIT_KEYS:
            row = self._data["habits"].get(key)
            then = _parse_at(row.get("at")) if row else None
            age = _age(now, then) if then is not None else None
            value = row["weight"] if row else 0.
            if age is not None:
                value *= .82 ** max(0., age / 86400.)
            out[key] = round(max(0., min(3., value)), 4)
        return out

    def facts(self, at=None):
        # Short context is monotonic and process-local; no offline reenacting.
        now = self.clock()
        result = {"bookmarked"} if self._data["bookmark"] else set()
        for flag, until in list(self._live.items()):
            if now <= until:
                result.add(flag)
            else:
                self._live.pop(flag, None)
        return frozenset(result)

    def recent_memories(self):
        return [dict(row) for row in self._data["memories"]]

    def recent_history(self):
        """Actual completed visual episodes, separate from significant memories."""
        return [dict(row) for row in self._data["history"]]

    def context(self, at=None):
        at = self._now(at)
        p = self.plan(at)
        entry = self._day_entry(p.day)
        backward = bool(self._data["max_day"] and p.day.isoformat() < self._data["max_day"])
        return {"day": p.day.isoformat(), "phase": self.phase(at), "interests": p.interests,
                "anchors": p.anchors, "rare_left": 0 if backward else max(0, p.rare_limit - entry["rare"]),
                "habits": self.habits(at), "facts": tuple(sorted(self.facts(at))),
                "active_id": self._active[0].id if self._active else None,
                "rest_due": self.should_rest(at), "nap_window": self.nap_window(at),
                "meal_window": self.meal_window(at), "dusk_window": self.dusk_window(at)}

    def _cool(self, spec, at):
        now = self.clock()
        if now - self._last_start.get(spec.id, float("-inf")) < spec.cooldown_s:
            return False
        if now - self._last_category.get(spec.category, float("-inf")) < (900. if spec.category == "weather" else 60.):
            return False
        for row in reversed(self._data["history"]):
            if row["id"] != spec.id and not (spec.category == "weather" and CATALOG[row["id"]].category == "weather"):
                continue
            then = _parse_at(row["at"])
            age = _age(at, then) if then else None
            limit = spec.cooldown_s if row["id"] == spec.id else 900.
            if age is not None and abs(age) < limit:
                return False
            if row["id"] == spec.id:
                break
        return True

    def _in_anchor(self, spec, p, minute):
        if not spec.anchor:
            return True
        anchor = getattr(p, spec.anchor, None)
        if anchor is None:
            return False
        # Finite window, never replay a missed morning at night.
        window = 75 if spec.anchor in {"wake", "nap", "dusk"} else 100
        return anchor <= minute <= anchor + window


    def eligible_behaviors(self, available, *, facts=(), weather=(), at=None):
        at = self._now(at)
        p = self.plan(at)
        _, minute = _day_minute(at)
        phase = self.phase(at)
        f = self.facts(at) | frozenset(x for x in facts or () if isinstance(x, str) and x in FACT_KEYS)
        w = normalize_weather(weather)
        if "quiet" in f or self._active:
            return ()
        entry = self._day_entry(p.day)
        past_day = bool(self._data["max_day"] and p.day.isoformat() < self._data["max_day"])
        rows = []
        for s in available_behaviors(available):
            if s.trigger_only or phase not in s.phases:
                continue
            if s.weather and not s.weather.intersection(w):
                continue
            if not s.needs_all.issubset(f) or (s.needs_any and not s.needs_any.intersection(f)):
                continue
            if not self._in_anchor(s, p, minute):
                continue
            if s.once and (past_day or s.id in entry["ids"]):
                continue
            if s.frequency == "S" and entry["rare"] >= p.rare_limit:
                continue
            if not self._cool(s, at):
                continue
            if self.should_rest(at) and s.category not in {"rest", "groom"}:
                continue
            rows.append(s)
        return tuple(rows)

    def choose(self, available, *, preference="natural", hint="", facts=(), weather=(), at=None):
        at = self._now(at)
        rows = list(self.eligible_behaviors(available, facts=facts, weather=weather, at=at))
        if not rows:
            return None
        p, phase = self.plan(at), self.phase(at)
        w = normalize_weather(weather)
        recent = [r["id"] for r in self._data["history"][-3:]]
        fresh = [s for s in rows if s.id not in recent]
        if fresh:
            rows = fresh
        if recent:
            last_cat = CATALOG[recent[-1]].category
            varied = [s for s in rows if s.category != last_cat]
            if varied:
                rows = varied
        # Category first: adding many variants cannot drown out other kinds.
        by_cat = {}
        for s in rows:
            by_cat.setdefault(s.category, []).append(s)
        cats = list(by_cat)
        habits = self.habits(at)
        pref = _PREF_CATEGORY.get(preference, preference)
        cat_weights = []
        for cat in cats:
            weight = _PHASE_WEIGHT[phase].get(cat, .9)
            if cat == pref:
                weight *= 2.7
            if cat in p.interests:
                weight *= 1.28
            weight *= 1. + .12 * habits.get(cat, 0.)
            if any(s.clip == hint or s.id == hint for s in by_cat[cat]):
                weight *= 1.28
            if w.intersection({"rain", "drizzle", "storm", "snow", "fog", "overcast"}):
                if cat in {"read", "rest"}:
                    weight *= 1.16
                elif cat == "walk":
                    weight *= .7
            if "clear" in w and cat == "garden":
                weight *= 1.12
            if self.dusk_window(at):
                if cat == "garden":
                    weight *= 1.35
                elif cat == "rest" and any(s.id == "I48" for s in by_cat[cat]):
                    weight *= 1.12
            if self.should_rest(at) and cat == "rest":
                weight *= 1.4
            cat_weights.append(weight)
        cat = self.rng.choices(cats, weights=cat_weights, k=1)[0]
        variants, weights = by_cat[cat], []
        for s in variants:
            weight = s.weight * {"R": 1.15, "C": 1., "U": .55, "S": .33, "E": .85}[s.frequency]
            if s.id == "F33" and phase == "dawn":
                weight *= 1.7
            if s.id == "J54a":
                weight *= 1.6
            if s.id == "I48" and self.dusk_window(at):
                weight *= 1.3
            if s.weather and w.intersection({"storm", "rain", "snow"}):
                weight *= 1.8 if s.weather.intersection({"storm", "rain", "snow"}) else .4
            if s.clip == hint or s.id == hint:
                weight *= 1.25
            weights.append(weight)
        return self.rng.choices(variants, weights=weights, k=1)[0]

    def started(self, spec, *, at=None):
        """Actual renderer start; cancellation writes no completion record."""
        s = _get_spec(spec)
        if self._active or s is None or s.trigger_only:
            return False
        at = self._now(at)
        p = self.plan(at)
        entry = self._day_entry(p.day)
        if s.once and (s.id in entry["ids"] or p.day.isoformat() < self._data["max_day"]):
            return False
        if s.frequency == "S" and entry["rare"] >= p.rare_limit:
            return False
        # No cooldown check here: a real read can resume once after a genuine
        # interruption when Pet still owns the valid continuation.
        self._active = (s, p.day)
        self._weather_line_attempted = False
        self._last_start[s.id] = self.clock()
        self._last_category[s.category] = self.clock()
        return True

    def weather_line(self, spec, weather=(), *, at=None) -> str:
        """Offer a line only for a matching, actually started weather scene.

        Caller supplies fresh labels and calls only when a bubble can be shown
        immediately. No network, sensor, location or raw forecast is consulted.
        A successful return consumes permission, so it is never a retry loop.
        """
        s = _get_spec(spec)
        if not self._active or s is None or self._active[0] != s or self._weather_line_attempted:
            return ""
        if s.clip not in WEATHER_LINES or not s.weather:
            return ""
        self._weather_line_attempted = True
        weather_now = normalize_weather(weather)
        matches = s.weather.intersection(weather_now)
        if not matches:
            return ""
        at = self._now(at)
        p = self.plan(at)
        if p.day.isoformat() < self._data["max_day"] or p.day != self._active[1]:
            return ""
        now = self.clock()
        last = _parse_at(self._data.get("last_weather_speech"))
        age = _age(at, last) if last is not None else None
        if now - self._last_weather_line < 480. or (age is not None and abs(age) < 480.):
            return ""
        key = next(iter(matches))
        entry = self._day_entry(p.day)
        if key in entry["weather_spoken"] or self.rng.random() >= .35:
            return ""
        line = self.rng.choice(WEATHER_LINES[s.clip])
        self._day_entry(p.day, create=True)["weather_spoken"].append(key)
        self._last_weather_line = now
        self._data["last_weather_speech"] = at.isoformat(timespec="seconds")
        self._save()
        return line

    def finished(self, spec=None, *, at=None):
        """Commit actual completion exactly once; never grant resources."""
        if not self._active:
            return False
        s, day = self._active
        if spec is not None and _get_spec(spec) != s:
            return False
        self._active = None
        at = self._now(at)
        row = self._day_entry(day, create=True)
        if s.once and s.id in row["ids"]:
            return False
        if s.once:
            row["ids"].append(s.id)
        if s.frequency == "S":
            row["rare"] = min(2, row["rare"] + 1)
        self._data["history"].append({"id": s.id, "at": at.isoformat(timespec="seconds")})
        self._data["history"] = self._data["history"][-MAX_HISTORY:]
        if s.frequency == "S":
            self._append_memory("rare", s.id, at)
        if s.category == "play":
            self._live["recent_play"] = self.clock() + 180.
        self._save()
        return True

    def cancel(self, spec=None):
        if not self._active or (spec is not None and _get_spec(spec) != self._active[0]):
            return False
        # Never write interrupted/replayed actions into history.
        self._active = None
        return True

    def _known_event(self, kind, event_id):
        if event_id is None:
            return False
        if not isinstance(event_id, str) or not 1 <= len(event_id) <= 200:
            return True
        digest = _digest(f"{kind}:{event_id}")
        if digest in self._data["event_ids"]:
            return True
        self._data["event_ids"].append(digest)
        self._data["event_ids"] = self._data["event_ids"][-MAX_EVENT_IDS:]
        return False

    def _append_memory(self, kind, value, at):
        day, _ = _day_minute(at)
        for row in reversed(self._data["memories"]):
            when = _parse_at(row["at"])
            if when is not None and _day_minute(when)[0] == day and row["kind"] == kind and row["value"] == value:
                return False
        self._data["memories"].append({"kind": kind, "value": value, "at": at.isoformat(timespec="seconds")})
        self._data["memories"] = self._data["memories"][-MAX_MEMORIES:]
        return True

    def record_fact(self, kind, value="", *, event_id=None, at=None):
        """Called by domain owner on actual event, not by a random chooser."""
        if not isinstance(kind, str) or kind not in FACT_KINDS or not isinstance(value, str) or (value and not _safe_key(value)):
            return False
        if kind == "activity" and value not in {"read", "garden", "nap", "shop"}:
            return False
        if self._known_event(kind, event_id):
            return False
        at = self._now(at)
        changed = event_id is not None
        if kind in LIVE_FACTS:
            flag, seconds = LIVE_FACTS[kind]
            self._live[flag] = self.clock() + seconds
        if kind == "bookmark":
            old = self._data["bookmark"]
            self._data["bookmark"] = value not in {"off", "clear", "done", "false", "0"}
            changed |= old != self._data["bookmark"]
        remember=(kind in {"visitor", "flower", "bookmark", "pet"} or
                  (kind=="play" and value in SOCIAL_TOYS and event_id is not None))
        if remember and (kind != "bookmark" or self._data["bookmark"]):
            changed |= self._append_memory(kind, value, at)
        if changed:
            self._day_entry(_day_minute(at)[0], create=True)
            self._save()
        return True

    def record_player(self, action, *, event_id=None, at=None, remember=True):
        """Only explicit game interactions teach habits; no global monitoring."""
        if not isinstance(action, str) or action not in PLAYER_ACTIONS:
            return False
        if self._known_event("player", event_id):
            return False
        now, at = self.clock(), self._now(at)
        key = PLAYER_ACTIONS[action]
        changed = event_id is not None
        if key is not None:
            last = self._player_throttle.get(key, float("-inf"))
            old = self._data["habits"].get(key)
            previous = _parse_at(old.get("at")) if old else None
            age = _age(at, previous) if previous else None
            if now - last >= 300. and (age is None or age >= 300.):
                amount = min(3., self.habits(at)[key] + .5)
                self._data["habits"][key] = {"weight": amount, "at": at.isoformat(timespec="seconds")}
                self._player_throttle[key] = now
                changed = True
            if remember:
                changed |= self._append_memory("player", key, at)
        elif action in {"pet", "head", "pat", "ear", "ears", "tail", "wave", "hello"}:
            changed |= self._append_memory("player", "pet", at)
        if changed:
            self._day_entry(_day_minute(at)[0], create=True)
            self._save()
        return True

    def social_budget(self, at=None):
        """Natural calendar day (not the four-o'clock routine day).

        Read-only. Retain the newest known day if the wall clock goes backwards.
        """
        today = self._now(at).date().isoformat()
        old = self._data["social_budget"]
        if old and old["day"] >= today:
            return dict(old)
        return {"day": today, "shown": 0}

    def record_social_budget(self, budget, *, at=None):
        """Call only after confirmed invitation display, never on proposal."""
        if not isinstance(budget, dict):
            return False
        day, count = _valid_date(budget.get("day")), budget.get("shown")
        if day is None or type(count) is not int or not 1 <= count <= MAX_DAILY_INVITATIONS:
            return False
        old = self.social_budget(at)
        if day.isoformat() != old["day"] or count <= old["shown"]:
            return False
        self._data["social_budget"] = {"day":day.isoformat(), "shown":count}
        self._save()
        return True

    def social_weights(self, at=None):
        """At most +0.6 weight after independent positive days, fading to 1."""
        today = self._now(at).date()
        result = {}
        for toy in SOCIAL_TOYS:
            days = self._data["social_preferences"].get(toy, ())
            ages = [(today-date.fromisoformat(day)).days for day in days]
            ages = [age for age in ages if 0 <= age < SOCIAL_EVIDENCE_AGE]
            # One successful session or one enthusiastic day cannot teach a
            # habit. Every calendar day gives one observation at most.
            bonus = min(.6, sum(.2*.82**age for age in ages)) if len(ages)>=2 else 0.
            result[toy] = round(1.+bonus,4)
        return result

    def record_social_play(self, toy, *, event_id, at=None):
        """Actual successful shared play only; no negative or generic play log."""
        if not isinstance(toy,str) or toy not in SOCIAL_TOYS:
            return False
        if not isinstance(event_id,str) or not 1 <= len(event_id) <= 200:
            return False
        day = self._now(at).date().isoformat()
        preferences = self._data["social_preferences"]
        newest = max((date_ for rows in preferences.values() for date_ in rows), default="")
        if newest and day < newest:
            return False
        # Dedup in existing bounded, hashed event set. No tokens in clear text.
        if self._known_event("social_play", event_id):
            return False
        days = preferences.setdefault(toy, [])
        changed = day not in days
        if changed:
            days.append(day)
            preferences[toy] = days[-SOCIAL_EVIDENCE_DAYS:]
        # Keep same-day completion IDs too: they cannot become another day's
        # evidence after a restart. This still stores only the existing 96 hashes.
        self._save()
        return changed

    def reset_habits(self) -> bool:
        candidate = self._data | {"habits": {}, "social_preferences": {}}
        if not self._save(candidate):
            return False
        self._player_throttle.clear()
        return True

    def clear_memories(self) -> bool:
        # Do not change the visible data or chat summary until the file
        # commits. This does not delete game progress or cooldowns.
        candidate = self._data | {"memories": [], "history": [], "bookmark": False}
        if not self._save(candidate):
            return False
        self._live.clear()
        return True
