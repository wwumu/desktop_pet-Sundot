"""Local game rules and recoverable save for Sundot's little garden."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os
import random
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from garden_ecology import restore_ecology, advance as advance_ecology, ecology_seed_rewards, eligible_visitors, stage as ecology_stage

VERSION = 3
POTS = 4
SLOTS = 6

# label, color, unlock clue
FLOWERS = {
    "sunflower": ("向日葵", "#f4bf4d", "初来庭院就能种"),
    "daisy": ("奶油雏菊", "#fff2ce", "走通逐光小径、赢下风中葵花籽，或在花圃迎来第一位访客/完成晴天小径"),
    "violet": ("铃兰紫", "#b596cf", "走通进阶小径、赢下阵风关，或让向日葵与雏菊相邻盛开，发现蜜杏花色"),
    "poppy": ("晚霞罂粟", "#e98473", "在任意小径捡齐所有种子，或让外庭院三种花同时盛开"),
    "bluebell": ("薄雾风铃", "#81abd0", "走通挑战小径、赢下旋风关，或在小池塘旁种出铃兰紫，迎来小蛙"),
    "moonflower": ("月光花", "#f4e8ff", "让三种不同的花开过一次"),
}
# label, color, unlock clue, character animation, reaction
DECOR = {
    "bed": ("月牙猫窝", "#d2a994", "初来庭院就能摆放", "sleep", "这里有个刚好能装下一只喵的凹槽。"),
    "ball": ("毛线团", "#d98975", "初来庭院就能摆放", "jump", "这不是我弄乱的。它本来就是团线。"),
    "book": ("夹花绘本", "#a9826b", "初来庭院就能摆放", "curious", "这一页有压干的花，我要轻轻翻。"),
    "lamp": ("蘑菇灯", "#ebbc72", "赢下一轮游戏，或让第一朵花开", "look", "灯一亮，影子就变成了大猫猫。"),
    "bench": ("晒太阳长椅", "#a7b882", "走通进阶小径、赢下阵风关，或让两种花开", "sit", "嗯……这张椅子今天被阳光预订了。"),
    "bells": ("风铃", "#b4a1ce", "带回一张小径的全部种子", "curious", "叮咚！是风先敲的门，不是我。"),
    "kettle": ("露珠水壶", "#80b9aa", "让第一朵花开", "happy", "嘘，它装的不是茶，是刚收的露珠。"),
    "stone": ("月牙踏石", "#aaafbd", "走通挑战小径、赢下旋风关，或让三种花开", "jump", "我踩着月亮了！只有一小片。"),
    "soft_cushion": ("庭院软垫", "#e7ba95", "生活小铺购买，纯装饰", "idle", "软软的颜色放在这里很合适。"),
    "tea_table": ("陶瓷小茶桌", "#c4cfad", "生活小铺购买，纯装饰", "idle", "给小茶桌留个位置，庭院又多了一处可爱的角落。"),
}
BADGES = {
    "first_trail": ("拾光邮票", "第一次走通逐光小径。"),
    "all_seeds": ("一颗不落", "在一张小径里找齐所有种子。"),
    "wind_dancer": ("踏风爪印", "走通挑战小径，或赢下风中葵花籽且连续接住六颗。"),
    "garden_keeper": ("小小花匠", "照料四种不同的花开。"),
    "curated_album": ("六枚小路印", "走完精选小册的六张地图。"),
    "catch_combo": ("风中旋律", "微风关单局达成八连击并获胜。"),
    "catch_gold": ("一篮金光", "阵风关单局接到五颗金籽并获胜。"),
    "catch_clean": ("风的默契", "旋风关获胜且没有接到石子或落叶。"),
    "bouquet_first": ("初递花束", "第一次交付符合要求的花束。"),
    "bouquet_letters": ("三封来信", "为三位不同顾客完成花束。"),
    "bouquet_master": ("满满心意", "一次额外心意目标且没有使用提示。"),
    "bouquet_collection": ("六束小故事", "完成六张不同花束工坊地图。"),
}
# title, locked hint, uncovered narrative
DIARY = {
    "ears": ("耳朵的气象预报", "猫耳似乎先于本人听到你。", "我左耳听风，右耳听唔姆。两边都很忙。"),
    "clip": ("随身的小太阳", "向日葵发卡不只是个装饰。", "发卡里存了一小格晴天。阴天也能用。"),
    "tail": ("尾巴有自己的意见", "她身后那截白绒绒的，比她更诚实。", "我没想跟过去。是尾巴先走了，所以不算。"),
    "edge": ("任务栏观景台", "窗口之外也有适合看风景的位置。", "在屏幕边看世界，一格任务栏够当一整个屋檐。"),
    "nap": ("一小朵梦", "等耳朵安静下来，再轻轻摸摸头。", "我梦见自己种出了一个枕头，醒来发现还在种。"),
    "cookie": ("有关第二块饼干", "同一只猫，可能有两个饼干口袋。", "第一块现在吃，第二块藏起来。藏哪儿？我的秘密。"),
    "bloom": ("最早的那束花", "让窗台的一只花盆长出第一片花瓣。", "窗台的第一盆花开了。我打算给它起个能逗唔姆笑的名字。"),
    "sunspot": ("编外太阳黑子", "试试把爱叫的外号写进花签。", "太阳黑子不是坏脾气。它只是挨着一朵太阳花打瞌睡。"),
    "trail": ("揣一口袋光", "到逐光小径里带回一粒种子。", "石子没有输给我，我也没有赢石子。是光领我过去的。"),
    "wind_win": ("借一只口袋给风", "去接风吹落的葵花籽，赢下一回。", "捧住的最后一颗没有掉，是风轻轻托了一下我的手。"),
    "book_lamp": ("灯下书签", "一本合上的书，旁边缺一点暖光。", "蘑菇灯把这一页照得刚好。在这儿读两页就睡……三页。"),
    "bed_ball": ("装睡作战", "猫窝里空空的，把什么放在它旁边？", "只要假装睡着，毛线团就看不见我把它藏起来。"),
    "sun_seat": ("阳光专座", "有花有长椅，再留出一点没人占的地方。", "我专门留了半边座位给你。阳光不算人，所以这是双人座。"),
    "wind_stone": ("风踩着月亮", "晃晃风铃，也看看庭院的踏石。", "铃响一下，我跳一块。风在玩我发明的游戏。"),
    "watering": ("花会回信", "把水壶放到绘本旁，再来看看。", "我把露珠当成逗号，一行三个。花说它看懂了。"),
}

# Stable IDs shared by the album UI and optional art files. Paths are relative to assets/.
MEMORIES = {
    "first_bloom": ("第一朵晴天", "照顾一盆花一直到开花。", "第一片花瓣，是我们留给今天的阳光。", "memories/first_bloom.png"),
    "three_blooms": ("三色花园", "让三种不同的花开过一次。", "不是每一朵花都要像太阳；有的负责月光，有的负责梦。", "memories/three_blooms.png"),
    "trail_first": ("小径来信", "第一次带着种子走到花盆。", "沿着猫咪脚印，光也找到了回家的路。", "memories/trail_first.png"),
    "path_perfect": ("一颗也不落下", "在小径里收齐种子并顺利回家。", "袋子鼓鼓的，里面装着每一颗寻回的光。", "memories/path_perfect.png"),
    "wind_first": ("借风的口袋", "赢下一局风中的葵花籽。", "风带来了一捧种子，我把好天气分给你。", "memories/wind_first.png"),
    "wind_combo": ("踏风的猫步", "接籽时达成连击挑战并获胜。", "左一拍，右一拍，连风都开始学猫咪走路了。", "memories/wind_combo.png"),
    "book_lamp": ("灯下书签", "把夹花绘本与蘑菇灯放在相邻的位置，发现故事。", "今天读到这里吧。下一页，留一点灯光。", "memories/book_lamp.png"),
    "bed_ball": ("毛线梦", "让月牙猫窝与毛线团相邻，发现故事。", "别吵，尾巴还在和毛线团商量明天怎么玩。", "memories/bed_ball.png"),
    "sun_seat": ("为你留半张长椅", "有花盛开时，把长椅放在空出相邻位置的地方。", "阳光刚刚坐下。另外半边，是你的。", "memories/sun_seat.png"),
    "trail_collection": ("六枚小路印", "走完逐光小径的精选小册六张地图。", "六条路都走过了，最喜欢的还是一起回庭院的路。", "memories/trail_collection.png"),
    "wind_gold": ("一篮金光", "赢下阵风关，接到至少五颗金籽。", "篮里都是亮晶晶的小太阳，明天再把它们种进梦里。", "memories/wind_gold.png"),
    "wind_clean": ("与风和好", "赢下旋风关，且不接到石子或落叶。", "风轻轻绕过去，我也轻轻绕过它。", "memories/wind_clean.png"),
    "life_snack": ("零食篮的秘密", "让 Sundot 自己从零食篮拿一份点心。", "我会照顾自己的呀。咔嚓！不过你递过来的那块特别好吃。", "memories/life_snack.png"),
    "life_garden": ("泥土也打个哈欠", "完成一次整理花圃活动。", "我把泥土松松，也把心里的褶皱抚平了。", "memories/life_garden.png"),
    "life_shop": ("花束里的小零钱", "完成一次想象中的小花店值班。", "小零钱叮叮响。今天的花束很漂亮，明天买块点心吧。", "memories/life_shop.png"),
    "bouquet_first": ("第一束寄托", "完成一份花束工坊的来信。", "一封小信，一束花，送出去的不只是花香。", "memories/bouquet_first.png"),
    "bouquet_letters": ("桌角的三封信", "为三位不同顾客插花。", "信封摆成一排。每个人想说的心事，颜色都不一样。", "memories/bouquet_letters.png"),
    "bouquet_master": ("花束里的心意", "完成额外心意而且不借提示。", "我认真想了很久，这束花应该很懂你。", "memories/bouquet_master.png"),
    "bouquet_collection": ("六束季节的故事", "完成六张不同花束工坊地图。", "六束花都找到收信的人了。愿好天气也找到你。", "memories/bouquet_collection.png"),
}
CURATED_IDS = tuple(f"trail-{i:02d}" for i in range(1, 7))
CATCH_ACHIEVEMENTS = {
    "combo": "风中旋律",
    "gold": "一篮金光",
    "clean": "风的默契",
}

LIFE_FOODS = {
    "cookie": ("普通饼干", 2, 22, "脆脆的，最熟悉的味道。"),
    "seed": ("葵花籽", 3, 30, "装着阳光的一小袋零食。"),
    "cake": ("蜂蜜蛋糕", 5, 42, "金黄色的奖励，香喷喷。"),
}
LIFE_ACTIVITIES = {
    "read": ("读绘本", 90, 2, "read", "在夹花绘本里读一段小故事，收一点书签零钱。"),
    "garden": ("整理花圃", 180, 4, "curious", "给花苗整理枝叶，醒醒泥土里的小芽。"),
    "nap": ("午后小觉", 75, 0, "sleep", "让 Sundot 在软软的月牙猫窝休息一会儿。"),
    "shop": ("小花店值班", 300, 7, "sit", "在想象里的花店帮忙扎花束，赚几枚小硬币。"),
}
LIFE_WEARABLES = {
    "leaf_pin": ("小叶发卡", 8, "一片新绿，和向日葵发卡一起戴。"),
    "amber_scarf": ("蜂蜜围巾", 12, "像秋日阳光那样暖洋洋。"),
    "night_bow": ("月夜蝴蝶结", 12, "一小片紫色的晚霞。"),
    "star_clip": ("星星发夹", 9, "一颗暖金色的小星星，戴在向日葵的另一侧。"),
    "daisy_bow": ("雏菊蝴蝶结", 11, "小雏菊与奶油色缎带，给今天添一点温柔。"),
}
# Decorations remain freely earnable in the original game; spending coins is optional.
# Milestone-specific wind chimes/stepping stone stay tied to play/flower achievements.
LIFE_DECOR_PRICES = {"lamp": 9, "bench": 12, "kettle": 9, "soft_cushion": 8, "tea_table": 10}
SHOP_ONLY_DECOR = frozenset(("soft_cushion","tea_table"))
LIFE_FREQUENCIES = {"quiet": (300, 600), "normal": (150, 300), "lively": (45, 100)}
LIFE_PREFERENCES = {"natural": "随心日常", "read": "喜欢读绘本", "garden": "喜欢照料花", "nap": "喜欢小睡"}
LIFE_HUNGER_THRESHOLD = 53.0
LIFE_FULLNESS_FLOOR = 20.0
LIFE_DECAY_SECONDS = 90.0
LIFE_REQUEST_COOLDOWN = 900.0
LIFE_SECOND_REQUEST_THRESHOLD = 35.0
LIFE_SNACK_COOLDOWN = 75.0
LIFE_AUTO_WORK_COOLDOWN = 600.0
LIFE_EMPTY_WALLET_WAIT = 180.0
LIFE_SAVE_RETRY_SECONDS = 30.0
JOURNAL_OUTBOX_LIMIT = 64

SETTINGS = {"size": 1.0, "always_on_top": True, "position": None, "quiet": False,
            "life_auto": True, "life_bubbles": True, "life_frequency": "normal", "life_wander": False,
            "life_visitors": True, "life_preference": "natural", "life_routine": True, "life_desk_prop": False, "life_social": True, "life_invites": True}


def life_is_hungry(fullness) -> bool:
    """Use the same exact boundary for self-care and every status view."""
    return type(fullness) in (int, float) and fullness <= LIFE_HUNGER_THRESHOLD


def life_fullness_label(fullness: float) -> str:
    return '有点饿' if life_is_hungry(fullness) else '吃饱啦' if fullness >= 85. else '刚刚好'


def _life_default(now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    return {"fullness": 57.0, "coins": 20, "foods": {"cookie": 4, "seed": 2, "cake": 1},
            "activity": None, "owned": [], "equipped": None, "last_tick": now,
            "last_ate": 0.0, "last_request": 0.0, "last_ambient": now,
            "ambient_due": now + 45., "last_activity_update": now, "last_auto_work": 0.,
            "completed": {k: 0 for k in LIFE_ACTIVITIES}, "self_fed": False, "request_stage": 0}


def life_reaction(animation: str, text: str, event: str, *, ok: bool = True) -> dict:
    return {"animation": animation, "text": text, "event": event, "ok": ok}


def reaction(animation: str, text: str) -> dict[str, str]:
    return {"animation": animation, "text": text}


def _default() -> dict[str, Any]:
    return dict(version=VERSION, settings=dict(SETTINGS), seeds=["sunflower"], blooms=[],
                pots=[None] * POTS, decor=["bed", "ball", "book"], slots=[None] * SLOTS,
                journal={}, badges=[], claimed={}, path_best={}, catch_best=0,
                memories={}, curated_wins={}, catch_achievements=[], life=_life_default(), bouquet_wins={}, bouquet_customers=[], ecology=restore_ecology(),
                journal_outbox=[])


def _integer(value: Any, default: int = 0, low: int = 0, high: int = 10**6) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _number(value: Any, default: float, low: float, high: float) -> float:
    try:
        f = float(value)
        return min(high, max(low, f)) if math.isfinite(f) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value if c.isprintable()).strip()[:16]


def _catalog(value: Any, valid: dict, base=()) -> list[str]:
    tail = value if isinstance(value, list) else []
    return list(dict.fromkeys([*base, *(x for x in tail if isinstance(x, str) and x in valid)]))


def _restore_journal_outbox(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    result, seen = [], set()
    for row in raw[-JOURNAL_OUTBOX_LIMIT:]:
        if not isinstance(row, dict):
            continue
        kind, key, event_id, when = (row.get(k) for k in ("kind", "item", "id", "when"))
        choices = LIFE_FOODS if kind == "food" else LIFE_ACTIVITIES if kind == "activity" else {}
        if (not isinstance(key, str) or key not in choices or not isinstance(event_id, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}", event_id)
                or event_id in seen or type(when) not in (int, float) or not 0 <= when <= 10**11):
            continue
        result.append({"kind": kind, "item": key, "id": event_id, "when": when})
        seen.add(event_id)
    return result


def _restore(value: dict) -> dict:
    d = _default()
    raw = value.get("settings")
    if isinstance(raw, dict):
        d["settings"].update({k: v for k, v in raw.items() if k not in SETTINGS})
        d["settings"]["size"] = _number(raw.get("size"), 1.0, .6, 2.4)
        for k in ("quiet", "always_on_top", "life_auto", "life_bubbles", "life_wander", "life_visitors", "life_routine", "life_desk_prop", "life_social", "life_invites"):
            if isinstance(raw.get(k), bool):
                d["settings"][k] = raw[k]
        if isinstance(raw.get("life_frequency"), str) and raw["life_frequency"] in LIFE_FREQUENCIES:
            d["settings"]["life_frequency"] = raw["life_frequency"]
        if isinstance(raw.get("life_preference"), str) and raw["life_preference"] in LIFE_PREFERENCES:
            d["settings"]["life_preference"] = raw["life_preference"]
        pos = raw.get("position")
        if isinstance(pos, (list, tuple)) and len(pos) == 2 and all(
            type(n) is int and abs(n) < 100000 for n in pos
        ):
            d["settings"]["position"] = list(pos)
    for key, valid in (("seeds", FLOWERS), ("blooms", FLOWERS), ("decor", DECOR), ("badges", BADGES)):
        d[key] = _catalog(value.get(key), valid, d[key])
    for flower in d["blooms"]:
        if flower not in d["seeds"]:
            d["seeds"].append(flower)
    if isinstance(value.get("pots"), list):
        for i, pp in enumerate(value["pots"][:POTS]):
            if not isinstance(pp, dict):
                continue
            kind = pp.get("kind")
            if not isinstance(kind, str) or kind not in FLOWERS:
                continue
            if kind not in d["seeds"]:
                d["seeds"].append(kind)
            d["pots"][i] = dict(
                kind=kind, stage=_integer(pp.get("stage"), high=3),
                name=_name(pp.get("name")),
                ready_at=_number(pp.get("ready_at"), 0., 0., time.time() + 60.),
            )
    if isinstance(value.get("slots"), list):
        placed: set[str] = set()
        for i, key in enumerate(value["slots"][:SLOTS]):
            if isinstance(key, str) and key in d["decor"] and key not in placed:
                d["slots"][i] = key
                placed.add(key)
    entries = value.get("journal")
    if isinstance(entries, dict):
        d["journal"] = {k: entries[k][:24] for k in DIARY if isinstance(entries.get(k), str)}
    # Preserve record identities across migrations; fully opened ranks are 1 and 2.
    if isinstance(value.get("claimed"), dict):
        d["claimed"] = {k: _integer(v, low=1, high=2) for k, v in value["claimed"].items()
                        if isinstance(k, str) and len(k) <= 90}
    if isinstance(value.get("path_best"), dict):
        d["path_best"] = {k: _integer(v, low=1, high=90) for k, v in value["path_best"].items()
                          if isinstance(k, str) and len(k) <= 90}
    d["catch_best"] = _integer(value.get("catch_best"))
    memory = value.get("memories")
    if isinstance(memory, dict):
        d["memories"] = {k: memory[k][:24] for k in MEMORIES if isinstance(memory.get(k), str)}
    wins = value.get("curated_wins")
    if isinstance(wins, dict):
        d["curated_wins"] = {k: _integer(wins[k], low=1, high=3) for k in CURATED_IDS
                             if type(wins.get(k)) is int and wins[k] > 0}
    d["catch_achievements"] = _catalog(value.get("catch_achievements"), CATCH_ACHIEVEMENTS)
    bouquets = value.get("bouquet_wins")
    if isinstance(bouquets, dict):
        d["bouquet_wins"] = {k: _integer(v, low=1, high=3) for k,v in bouquets.items()
                              if isinstance(k, str) and re.fullmatch(r"bouquet:v1:(tutorial|easy|normal|hard):[0-9a-f]{1,32}",k)
                              and type(v) is int and v > 0}
    people = value.get("bouquet_customers")
    if isinstance(people, list):
        d["bouquet_customers"] = list(dict.fromkeys(x[:80] for x in people if isinstance(x,str) and x.strip()))[:1000]
    d["ecology"] = restore_ecology(value.get("ecology"))
    d["journal_outbox"] = _restore_journal_outbox(value.get("journal_outbox"))
    raw_life = value.get("life")
    if isinstance(raw_life, dict):
        now = time.time()
        life = d["life"]
        life["fullness"] = _number(raw_life.get("fullness"), 65., 0., 100.)
        life["coins"] = _integer(raw_life.get("coins"), 20, high=999999)
        pantry = raw_life.get("foods")
        if isinstance(pantry, dict):
            life["foods"] = {k: _integer(pantry.get(k), high=99) for k in LIFE_FOODS}
        life["owned"] = _catalog(raw_life.get("owned"), LIFE_WEARABLES)
        equipped = raw_life.get("equipped")
        if isinstance(equipped, str) and equipped in life["owned"]:
            life["equipped"] = equipped
        for key in ("last_tick", "last_ate", "last_request", "last_ambient", "last_activity_update", "last_auto_work"):
            life[key] = _number(raw_life.get(key), life[key], 0., now)
        life["ambient_due"] = _number(raw_life.get("ambient_due"), life["ambient_due"], 0., now + 600.)
        prior_request = 1 if life["last_request"] and not any(life["foods"].values()) and life_is_hungry(life["fullness"]) else 0
        life["request_stage"] = _integer(raw_life.get("request_stage"), prior_request, high=2)
        if any(life["foods"].values()):
            life["request_stage"] = 0
        life["self_fed"] = raw_life.get("self_fed") is True
        completed = raw_life.get("completed")
        if isinstance(completed, dict):
            life["completed"] = {k: _integer(completed.get(k), high=999999) for k in LIFE_ACTIVITIES}
        job = raw_life.get("activity")
        if isinstance(job, dict):
            job_id = job.get("id")
            if isinstance(job_id, str) and job_id in LIFE_ACTIVITIES:
                duration = LIFE_ACTIVITIES[job_id][1]
                start = _number(job.get("started_at"), now, 0., now)
                end = _number(job.get("ends_at"), start + duration, start, start + duration)
                life["activity"] = {"id": job_id, "started_at": start, "ends_at": end}
                receipt = job.get("receipt_id")
                if (isinstance(receipt, str) and
                        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}", receipt)):
                    life["activity"]["receipt_id"] = receipt
    return d


@dataclass(frozen=True)
class _SaveSource:
    kind: str
    data: dict | None = None


@dataclass(frozen=True)
class SaveResult:
    primary_committed: bool
    backup_ok: bool
    warning: str = ""


def _reject_json_constant(value: str):
    raise ValueError(f"invalid JSON number: {value}")


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate save key")
        result[key] = value
    return result


# A current save is a complete snapshot; only known legacy versions may
# omit sections. Keep the leaf-level legacy normalization in _restore.
_SAVE_SECTIONS = {
    "settings": dict, "seeds": list, "blooms": list, "pots": list,
    "decor": list, "slots": list, "journal": dict, "badges": list,
    "claimed": dict, "path_best": dict, "life": dict, "ecology": dict,
}


def _read_save(path: Path) -> _SaveSource:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return _SaveSource("missing")
    except OSError:
        return _SaveSource("unavailable")
    except UnicodeError:
        return _SaveSource("invalid")
    try:
        data = json.loads(text, object_pairs_hook=_unique_json_object,
                          parse_constant=_reject_json_constant)
        if not isinstance(data, dict):
            return _SaveSource("invalid")
        version = data.get("version", 0)
        if type(version) is not int or version < 0:
            return _SaveSource("invalid")
        if version > VERSION:
            return _SaveSource("future")
        if version < VERSION:
            if any(isinstance(data.get(k), kind) for k, kind in _SAVE_SECTIONS.items()):
                return _SaveSource("legacy", data)
            return _SaveSource("invalid")
        if any(not isinstance(data.get(k), kind) for k, kind in _SAVE_SECTIONS.items()):
            return _SaveSource("invalid")
        life = data["life"]
        foods = life.get("foods")
        fullness = life.get("fullness")
        if (type(life.get("coins")) is not int or not 0 <= life["coins"] <= 999999
                or type(fullness) not in (int, float) or not 0 <= fullness <= 100
                or not isinstance(foods, dict)
                or any(type(foods.get(k)) is not int or not 0 <= foods[k] <= 99 for k in LIFE_FOODS)
                or len(data["pots"]) != POTS or len(data["slots"]) != SLOTS):
            return _SaveSource("invalid")
        return _SaveSource("current", data)
    except (TypeError, ValueError, RecursionError):
        return _SaveSource("invalid")


def _atomic_text(path: Path, text: str) -> None:
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.",
                                         suffix=".tmp", encoding="utf-8", delete=False) as f:
            name = f.name
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        name = None
    finally:
        if name:
            try:
                os.unlink(name)
            except OSError:
                pass


class GameState:
    """Owner of portable persistent state; no running timers or network."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.backup = self.path.with_suffix(self.path.suffix + ".bak")
        primary = _read_save(self.path)
        backup = _read_save(self.backup)
        saved = primary.data if primary.data is not None else backup.data
        self.recovered = primary.data is None and saved is not None
        self.data = _restore(saved) if saved is not None else _default()
        self.settings = self.data["settings"]
        self._load_write_block = self._protection_warning(primary, backup)
        self.save_warning = (self._load_write_block or
                             ("存档已从备份恢复。" if self.recovered else ""))
        self.last_save_result = SaveResult(False, backup.data is not None, self.save_warning)
        self._sleeping = False
        self._last_feed = -math.inf
        self._last_interaction: str | None = None
        self._recent_lines: dict[str, str] = {}
        self._scene_cursor = 0
        self._life_online = False
        self._empty_wallet_since = None
        self._life_frequency = self.settings["life_frequency"]
        self._life_save_at = time.time()
        self._life_retry_at = 0.0
        self._life_clock_sample: tuple[float, float | None] | None = None
        self._sync_ecology(advance=False)
        self.refresh_memories(recovering=True)

    @property
    def save_read_only(self) -> bool:
        return bool(self._load_write_block)

    @property
    def life(self) -> dict[str, Any]:
        return self.data["life"]

    @property
    def pots(self) -> list[dict | None]:
        return self.data["pots"]

    @property
    def slots(self) -> list[str | None]:
        return self.data["slots"]

    def desktop_context(self) -> dict[str, Any]:
        """A read-only snapshot for desktop idle scenes, never a collection claim."""
        ecology = self.data["ecology"]
        outdoor = [c for c in ecology.get("cells",()) if c and c.get("type")=="flower"]
        facts=[]
        if any(self.pots) or outdoor:
            facts.append("flower_present")
        if any(p and p.get("stage")==3 for p in self.pots) or any(c.get("progress",0)>=100 for c in outdoor):
            facts.append("flower_bloomed")
        if self.settings.get("life_wander"):
            facts.append("wander_allowed")
        # A decorative desktop projection, never an additional plant or item.
        sunflower_stage = max([0] + [int(p["stage"]) for p in self.pots if p and p.get("kind")=="sunflower"]
                              + [ecology_stage(c) for c in outdoor if c.get("item")=="sunflower"])
        if sunflower_stage==3:
            facts.append("sunflower_bloomed")
        return {
            "desk_sunflower_stage": sunflower_stage,
            "facts": tuple(facts),
            "flower_discovered": tuple(dict.fromkeys((*self.data["blooms"],*ecology.get("grown",())))),
            "visitors": tuple(k for k in eligible_visitors(ecology) if k in ecology["visitors"]),
            "theme": ecology["theme"],
            "named_flowers": tuple(dict.fromkeys(p["name"] for p in self.pots if p and p["name"])),
            "preference": self.settings["life_preference"],
        }

    def refresh_memories(self, *, recovering: bool = False) -> list[str]:
        """Unlock evidenced album cards; no timestamp invented for old undated facts."""
        data, journal = self.data, self.data["journal"]
        known_date = "已发现" if recovering else datetime.now().strftime("%Y-%m-%d")
        facts = {
            "first_bloom": (bool(data["blooms"]) or "bloom" in journal, journal.get("bloom") or "已发现"),
            "three_blooms": (len(data["blooms"]) >= 3, known_date),
            "trail_first": ("trail" in journal or "first_trail" in data["badges"], journal.get("trail") or "已发现"),
            "path_perfect": ("all_seeds" in data["badges"], known_date),
            "wind_first": ("wind_win" in journal, journal.get("wind_win") or known_date),
            "wind_combo": ("combo" in data["catch_achievements"], known_date),
            "book_lamp": ("book_lamp" in journal, journal.get("book_lamp") or known_date),
            "bed_ball": ("bed_ball" in journal, journal.get("bed_ball") or known_date),
            "sun_seat": ("sun_seat" in journal, journal.get("sun_seat") or known_date),
            "trail_collection": (all(k in data["curated_wins"] for k in CURATED_IDS), known_date),
            "wind_gold": ("gold" in data["catch_achievements"], known_date),
            "wind_clean": ("clean" in data["catch_achievements"], known_date),
            "life_snack": (self.life.get("self_fed", False), known_date),
            "life_garden": (self.life["completed"].get("garden", 0) > 0, known_date),
            "life_shop": (self.life["completed"].get("shop", 0) > 0, known_date),
            "bouquet_first": ("bouquet_first" in data["badges"] or bool(data["bouquet_wins"]), known_date),
            "bouquet_letters": ("bouquet_letters" in data["badges"] or len(data["bouquet_customers"]) >= 3, known_date),
            "bouquet_master": ("bouquet_master" in data["badges"] or 3 in data["bouquet_wins"].values(), known_date),
            "bouquet_collection": ("bouquet_collection" in data["badges"] or len(data["bouquet_wins"]) >= 6, known_date),
        }
        new = []
        for key, (yes, date) in facts.items():
            if yes and key not in data["memories"]:
                data["memories"][key] = date
                new.append(key)
        return new

    def _sync_ecology(self, *, advance: bool = False, now: float | None = None) -> list[str]:
        """Shared real flower collection, separate indoor/outdoor composition."""
        ecology = self.data["ecology"]
        events = (advance_ecology(ecology, self.data["seeds"],
                  life_tending=self.life["completed"].get("garden", 0), now=now)
                  if advance else [])
        # Ecology discovers seed licenses independently; game-specific medals
        # and their memories are still granted only by their own game rules.
        for kind in ecology_seed_rewards(ecology):
            self._add("seeds", kind)
        new = False
        for kind in ecology.get("grown", []):
            if kind in FLOWERS:
                self._add("seeds", kind)
                new = self._add("blooms", kind) or new
        if new:
            self._flower_unlocks()
        return events

    @staticmethod
    def _protection_warning(primary: _SaveSource, backup: _SaveSource) -> str:
        if "future" in (primary.kind, backup.kind):
            return "检测到较新版本的存档，本版本只读，原文件未改动。"
        if "unavailable" in (primary.kind, backup.kind):
            return "存档暂时无法读取，已暂停写入；请检查权限后重新打开。"
        if (primary.data is None and backup.data is None
                and (primary.kind != "missing" or backup.kind != "missing")):
            return "未能读取旧存档，已暂停写入以保留原文件。"
        return ""

    def _save_result(self, primary: bool, backup: bool, warning: str = "") -> bool:
        self.save_warning = warning
        self.last_save_result = SaveResult(primary, backup, warning)
        return primary

    def save(self) -> bool:
        # A temporarily unreadable/future save at launch might be newer
        # than our in-memory state. Never overwrite it in this session.
        if self._load_write_block:
            return self._save_result(False, self.last_save_result.backup_ok, self._load_write_block)
        primary, backup = _read_save(self.path), _read_save(self.backup)
        protect = self._protection_warning(primary, backup)
        if protect:
            return self._save_result(False, backup.data is not None, protect)
        self._sync_ecology(advance=False)
        self.refresh_memories()
        try:
            blob = json.dumps(self.data, ensure_ascii=False, indent=2, allow_nan=False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_text(self.path, blob)
        except (OSError, ValueError, TypeError, RecursionError):
            return self._save_result(False, backup.data is not None,
                                     "存档暂未写入，请检查文件夹权限后再试。")
        # The primary is now committed even if backup rotation fails.
        # Keep a validated fallback untouched when restoring a bad primary.
        try:
            if primary.data is not None:
                _atomic_text(self.backup, json.dumps(primary.data, ensure_ascii=False,
                                                     indent=2, allow_nan=False))
            elif backup.data is None:
                _atomic_text(self.backup, blob)
        except (OSError, ValueError, TypeError, RecursionError):
            return self._save_result(True, False, "主存档已保存，但备份更新失败。")
        return self._save_result(True, True)

    def _add(self, field: str, key: str) -> bool:
        if key not in self.data[field]:
            self.data[field].append(key)
            return True
        return False

    def _discover(self, key: str) -> bool:
        if key not in self.data["journal"]:
            self.data["journal"][key] = datetime.now().strftime("%Y-%m-%d")
            return True
        return False

    def _line(self, key: str, *texts: str) -> str:
        last = self._recent_lines.get(key)
        text = random.choice(tuple(t for t in texts if t != last) or texts)
        self._recent_lines[key] = text
        return text

    def sync_sleeping(self, value: bool) -> None:
        """Align transient logic with the actual current pet animation."""
        self._sleeping = bool(value)

    def interact(self, action: str) -> dict[str, str]:
        new = False
        consecutive = self._last_interaction == action
        if action not in ("wake", "idle_sleep"):
            self._last_interaction = action
        if action == "idle_sleep":
            self._sleeping = True
            return reaction("sleep", "")
        if action == "wake":
            self._sleeping = False
            return reaction("wave", self._line("wake", "我才没睡着，刚在数花瓣。", "唔……是你呀。"))
        if action == "pat":
            if self._sleeping:
                new = self._discover("nap")
                result = reaction("sleep", self._line("nap", "唔……再做半个梦。", "嗯……这样摸就不会醒。"))
            else:
                result = reaction("happy", self._line("pat", "摸够了就……再摸一下。", "天气晴，脑袋也晴。",
                                                      "被摸头的一天，没有白过。") if not consecutive else
                                  self._line("many_pat", "发型要变成蒲公英了！", "嗯……可以再轻一点。"))
        elif action == "ears":
            new = self._discover("ears")
            result = reaction("curious", self._line("ears", "猫耳正在收听唔姆频道。", "左耳是对讲机，右耳是秘密。", "听到了，听到了。说小声一点也能听到。"))
        elif action == "flower":
            new = self._discover("clip")
            nick = next((p["name"] for p in self.pots if p and p["stage"] == 3 and p["name"]), "")
            text = self._line("flower", "今日晴天库存：一发卡。", "把小太阳戴好，今天不怕阴天。")
            if nick:
                text = self._line("flower_named", f"{nick}今天也开得很认真呢。", f"小太阳归我，{nick}就分你一半。")
            result = reaction("look", text)
        elif action == "tail":
            new = self._discover("tail")
            result = reaction("shy", self._line("tail", "不许抓！只许看。", "你认错了，这是我的逗猫棒。", "尾巴在摇，不代表我同意。"))
        elif action == "drag_edge":
            new = self._discover("edge")
            result = reaction("sit", self._line("edge", "这是我的观景台了。", "唔姆，我能在这儿晒一会儿吗？", "这儿的边缘刚好能当长椅。"))
        elif action == "feed":
            return self.feed_food()
        elif action == "play":
            self._sleeping = False
            result = reaction("jump", self._line("play", "先说好，这次是逗猫棒在追我。", "再往左一点，我保证能抓到！", "嘿，猫咪也可以逗唔姆。"))
        elif action in ("greet", "hello"):
            result = reaction("wave", self._line("hello", "喵，我在呢。", "唔姆，今天也留下个好天气吧。"))
        else:
            result = reaction("idle", "")
        if new:
            self.save()
        return self._garden_reaction(result["animation"], result["text"])

    def activity_identity(self) -> str | None:
        job = self.life["activity"]
        if job is None:
            return None
        return job.get("receipt_id", f"activity:{job['id']}:{job['started_at']:.6f}")

    def _life_clock(self, now: float | None = None) -> float:
        wall = time.time()
        explicit = now is not None
        now = _number(now, wall, 0., 10**11) if explicit else wall
        mono = None if explicit else time.monotonic()
        previous = self._life_clock_sample
        if explicit and previous is not None and now == previous[0]:
            # Delegated actions inside a tick reuse its normalized wall
            # instant. Preserve that tick's independent monotonic sample.
            return now
        self._life_clock_sample = (now, mono)
        if previous is None:
            return now
        elapsed = now - previous[0]
        # Preserve elapsed live time across a backward wall-clock change.
        # An explicitly supplied clock is useful in tests and can establish a
        # known backward jump, but must not be mixed with real elapsed time.
        real_elapsed = (max(0., mono - previous[1])
                        if mono is not None and previous[1] is not None else 0.)
        shift = elapsed - real_elapsed
        if shift < -2.0:
            self._rebase_life_clock(shift)
        return now

    def _rebase_life_clock(self, shift: float) -> None:
        life = self.life
        for key in ("last_tick", "last_ate", "last_request", "last_ambient",
                    "ambient_due", "last_activity_update", "last_auto_work"):
            if life.get(key, 0.) > 0:
                life[key] = max(0., life[key] + shift)
        job = life["activity"]
        if job is not None:
            # A displayed schedule rebases; its identity and previously
            # committed journal facts never change with the wall clock.
            job["receipt_id"] = self.activity_identity()
            for key in ("started_at", "ends_at"):
                job[key] = max(0., job[key] + shift)
        if self._empty_wallet_since is not None:
            self._empty_wallet_since = max(0., self._empty_wallet_since + shift)
        if self._life_retry_at:
            self._life_retry_at = max(0., self._life_retry_at + shift)
        self._life_save_at = max(0., self._life_save_at + shift)
        ecology = self.data["ecology"]
        ecology["last_update"] = max(0., ecology["last_update"] + shift)
        for pot in self.pots:
            if pot is not None and pot["ready_at"] > 0:
                pot["ready_at"] = max(0., pot["ready_at"] + shift)

    def _life_response(self, animation: str, text: str, event: str, *, ok: bool = True,
                       automatic: bool = False) -> dict:
        # Explicit interaction feedback stays readable; only autonomous bubbles
        # are suppressed by quiet mode or the life-bubbles switch.
        if automatic and (not self.settings.get("life_bubbles", True) or self.settings.get("quiet", False)):
            text = ""
        self.sync_sleeping(animation == "sleep")
        return life_reaction(animation, text, event, ok=ok)

    def _life_save(self, now: float | None = None) -> bool:
        committed = self.save()
        if committed:
            self._life_save_at = time.time() if now is None else now
            self._life_retry_at = 0.0
        return committed

    def _life_checkpoint(self):
        # Roll back just this action, preserving live panel references.
        fields = ("life", "ecology", "pots", "seeds", "blooms",
                  "decor", "badges", "memories", "journal", "journal_outbox")
        return ({key: deepcopy(self.data[key]) for key in fields}, self._empty_wallet_since)

    def _commit_life(self, checkpoint, now) -> bool:
        if self._life_save(now):
            return True
        values, self._empty_wallet_since = checkpoint
        for key, previous in values.items():
            target = self.data[key]
            if isinstance(previous, dict):
                target.clear()
                target.update(previous)
            else:
                target[:] = previous
        self._life_retry_at = now + LIFE_SAVE_RETRY_SECONDS
        return False

    def _life_save_failed(self, *, automatic=False) -> dict:
        warning = self.save_warning or "存档暂未写入。"
        return life_reaction("idle", "" if automatic else f"本次操作没有生效。{warning}",
                             "life_save_failed", ok=False)

    def _queue_journal(self, kind: str, item: str, receipt_id: str, when: float) -> None:
        # The diary is optional: bound retry memory without blocking
        # feeding or paying rewards if its separate file cannot be written.
        outbox = self.data["journal_outbox"]
        outbox.append({"kind": kind, "item": item, "id": receipt_id, "when": when})
        del outbox[:-JOURNAL_OUTBOX_LIMIT]

    def pending_journal(self) -> tuple[dict, ...]:
        return tuple(row.copy() for row in self.data["journal_outbox"])

    def acknowledge_journal(self, receipt_id: str) -> None:
        outbox = self.data["journal_outbox"]
        outbox[:] = [row for row in outbox if row["id"] != receipt_id]
        # No extra synchronous write: the diary dedupes replay if it is
        # reloaded before this acknowledgement reaches the next main save.

    def _settle_activity(self, now: float, *, automatic: bool) -> dict | None:
        job = self.life["activity"]
        if job is None or now < job["ends_at"]:
            return None
        job_id = job["id"]
        checkpoint = self._life_checkpoint()
        receipt_id = self.activity_identity()
        name, _, coins, _, _ = LIFE_ACTIVITIES[job_id]
        # Clear the completed activity before allowing another tick; only once.
        self.life["activity"] = None
        self.life["coins"] = min(999999, self.life["coins"] + coins)
        if coins:
            self._empty_wallet_since=None
        complete = self.life["completed"]
        complete[job_id] = min(999999, complete.get(job_id, 0) + 1)
        if job_id == "garden":
            for pp in self.pots:
                if pp and pp["stage"] < 3:
                    pp["ready_at"] = 0.0
            # Outdoor plants get a genuine one-off growth boost, not another
            # paid repetitive watering task; advance uses the completed count.
            self._sync_ecology(advance=True, now=now)
        self.life["last_ambient"] = now
        self.life["last_activity_update"] = now
        self.life["ambient_due"] = now + 65.
        self._queue_journal("activity", job_id, receipt_id, job["ends_at"])
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed(automatic=automatic)
        if job_id == "nap":
            line = "唔……睡饱了！做了一个装满花瓣的梦。"
        elif job_id == "garden":
            line = f"小花圃整理好啦，带回 {coins} 枚零钱。花苗长了一截，窗台泥土也准备好浇水啦。"
        elif job_id == "shop":
            line = f"小花店收摊，花束都扎好啦！收到 {coins} 枚小零钱。"
        else:
            line = f"读完一段绘本，收好书签和 {coins} 枚小零钱。"
        result=self._life_response("happy", line, "activity_complete", automatic=automatic)
        result.update(activity_id=job_id,receipt_id=receipt_id,
                      completed_at=job["ends_at"])
        return result

    def buy_food(self, food_id: str, quantity: int = 1, *, now: float | None = None, automatic: bool = False) -> dict:
        now = self._life_clock(now)
        if food_id not in LIFE_FOODS or type(quantity) is not int or not 1 <= quantity <= 99:
            return life_reaction("idle", "这次买不了这种零食。", "purchase_denied", ok=False)
        name, price, _, _ = LIFE_FOODS[food_id]
        stock = self.life["foods"]
        if stock[food_id] + quantity > 99:
            return life_reaction("idle", "零食篮已经很满啦。", "purchase_denied", ok=False)
        if self.life["coins"] < price * quantity:
            return life_reaction("idle", "零钱暂时不够。可以等花店值班结束后再补零食。", "purchase_denied", ok=False)
        checkpoint = self._life_checkpoint()
        self.life["coins"] -= price * quantity
        self._empty_wallet_since=None
        stock[food_id] += quantity
        self.life["request_stage"] = 0
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed(automatic=automatic)
        if automatic:
            return self._life_response("happy",f"自己花了 {price * quantity} 枚零钱，买了 {quantity} 份{name}。","food_purchased",automatic=True)
        return life_reaction("happy",f"零食篮新增 {quantity} 份{name}。","food_purchased")

    def feed_food(self, food_id: str | None = None, *, now: float | None = None,
                  automatic: bool = False) -> dict:
        now = self._life_clock(now)
        stock = self.life["foods"]
        if food_id is not None and food_id not in LIFE_FOODS:
            return life_reaction("idle", "没找到这种零食。", "feed_denied", ok=False)
        chosen = food_id or next((k for k in LIFE_FOODS if stock.get(k, 0) > 0), None)
        if chosen is None or stock.get(chosen, 0) <= 0:
            return life_reaction("curious", "" if automatic else "零食篮没有这份点心啦，去生活小屋补货吧。",
                                 "feed_denied", ok=False)
        # Preserve the playful V1 second-cookie interaction when food exists; nothing disappears.
        if self.life["last_ate"] > 0 and now - self.life["last_ate"] < 55:
            if not automatic:
                if self._discover("cookie"):
                    self._life_save(now)
                return self._life_response("shy", self._line("cookie", "多的那块我藏起来了，下次别告诉我。", "已经吃饱了……但是口袋还没饱。"),
                                           "feed_skipped", ok=False)
            return life_reaction("idle", "", "feed_skipped", ok=False)
        if self.life["fullness"] >= 96.:
            return self._life_response("shy", "肚子圆圆的，待会再吃吧。", "feed_skipped", ok=False, automatic=automatic)
        checkpoint = self._life_checkpoint()
        name, _, fullness, _ = LIFE_FOODS[chosen]
        stock[chosen] -= 1
        self.life["fullness"] = min(100., self.life["fullness"] + fullness)
        if not any(stock.values()) and life_is_hungry(self.life["fullness"]):
            self.life["request_stage"] = 1
            self.life["last_request"] = now
        else:
            self.life["request_stage"] = 0
        if automatic:
            self.life["self_fed"] = True
        self.life["last_ate"] = now
        self.life["last_ambient"] = now
        self.life["ambient_due"] = now + 65.
        receipt_id = f"food:{chosen}:{uuid4().hex}"
        self._queue_journal("food", chosen, receipt_id, now)
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed(automatic=automatic)
        if automatic:
            line = f"有点饿，自己从零食篮里拿了一份{name}。咔嚓！"
        else:
            line = f"收到{name}！" + self._line("feed", "咔嚓。证据消失了。", "把好味道收藏进肚子里。", "想给院里的小鸟留一点碎屑。")
        result=self._life_response("eat", line, "auto_eat" if automatic else "feed", automatic=automatic)
        result.update(food_id=chosen,receipt_id=receipt_id,consumed_at=now)
        return result

    def begin_activity(self, activity_id: str, *, now: float | None = None, automatic: bool = False) -> dict:
        now = self._life_clock(now)
        if activity_id not in LIFE_ACTIVITIES:
            return life_reaction("idle", "没有这个生活活动。", "activity_denied", ok=False)
        prior = self._settle_activity(now, automatic=False)
        if prior is not None and not prior.get("ok"):
            return prior
        if self.life["activity"] is not None:
            return life_reaction("idle", "她还在忙当前的小事，可以等结束或者取消。", "activity_denied", ok=False)
        name, duration, _, animation, _ = LIFE_ACTIVITIES[activity_id]
        checkpoint = self._life_checkpoint()
        self.life["activity"] = {"id": activity_id, "started_at": now, "ends_at": now + duration,
                                 "receipt_id": f"activity:{activity_id}:{uuid4().hex}"}
        self.life["last_activity_update"] = now
        if automatic:
            self.life["last_auto_work"] = now
        if self._commit_life(checkpoint, now):
            line = "零钱不多啦，我去小花店扎几束花，回来买点心。" if automatic else f"准备{ name }啦！" + ("刚才的小事已经结算。" if prior else "")
            result=self._life_response(animation, line, "activity_start",automatic=automatic)
        else:
            result = self._life_save_failed(automatic=automatic)
        if prior is not None:
            # A new explicit activity may settle an already elapsed one.
            # Preserve that genuine completion receipt for local journals;
            # never expose/replay the old dialog or apply its reward twice.
            result["settled_activity"]={k:prior[k] for k in
                ("event","ok","activity_id","receipt_id","completed_at")}
        return result

    def cancel_activity(self, *, now: float | None = None) -> dict:
        now = self._life_clock(now)
        done = self._settle_activity(now, automatic=False)
        if done is not None:
            return done
        if self.life["activity"] is None:
            return life_reaction("idle", "现在没有安排生活活动。", "activity_denied", ok=False)
        checkpoint = self._life_checkpoint()
        self.life["activity"] = None
        self.life["ambient_due"] = now + 65.
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed()
        return self._life_response("sit", "不急，今天做一半也没关系。没有扣零钱。", "activity_cancel")

    def buy_wearable(self, item_id: str) -> dict:
        if item_id not in LIFE_WEARABLES:
            return life_reaction("idle", "没有这件装扮。", "purchase_denied", ok=False)
        name, price, _ = LIFE_WEARABLES[item_id]
        if item_id in self.life["owned"]:
            return life_reaction("idle", "这件装扮已经收藏啦。", "purchase_denied", ok=False)
        if self.life["coins"] < price:
            return life_reaction("idle", "还缺一点零钱，不着急。", "purchase_denied", ok=False)
        now = self._life_clock()
        checkpoint = self._life_checkpoint()
        self.life["coins"] -= price
        self._empty_wallet_since=None
        self.life["owned"].append(item_id)
        self.life["equipped"] = item_id
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed()
        return self._life_response("happy", f"换上{name}了，看看合不合适？", "wearable_purchased")

    def equip_wearable(self, item_id: str | None) -> dict:
        if item_id is not None and item_id not in self.life["owned"]:
            return life_reaction("idle", "这件装扮还没有收藏。", "equip_denied", ok=False)
        now = self._life_clock()
        checkpoint = self._life_checkpoint()
        self.life["equipped"] = item_id
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed()
        return self._life_response("wave", f"戴好{LIFE_WEARABLES[item_id][0]}啦。" if item_id else "换回原来的样子。", "wearable_equipped")

    def buy_decor(self, key: str) -> dict:
        if key not in LIFE_DECOR_PRICES:
            return life_reaction("idle", "这个摆件不在生活小铺。", "purchase_denied", ok=False)
        if key in self.data["decor"]:
            return life_reaction("idle", "庭院里已经有这个摆件啦。", "purchase_denied", ok=False)
        price = LIFE_DECOR_PRICES[key]
        if self.life["coins"] < price:
            line="零钱暂时不够；这件纯装饰可以等攒够再买。" if key in SHOP_ONLY_DECOR else "零钱暂时不够。原来的玩法也会免费解锁它哦。"
            return life_reaction("idle",line,"purchase_denied",ok=False)
        now = self._life_clock()
        checkpoint = self._life_checkpoint()
        self.life["coins"] -= price
        self._empty_wallet_since=None
        self._add("decor", key)
        if not self._commit_life(checkpoint, now):
            return self._life_save_failed()
        return self._life_response("happy", f"{DECOR[key][0]}已送到庭院，可以去摆放了！", "decor_purchased")

    def life_tick(self, now: float | None = None, *, online: bool = True,
                  economy_allowed: bool | None = None) -> dict | None:
        """Advance only safe online satiety, settle wall-clock activities once.

        The first tick after launch (and any explicit offline tick) does not
        decrease fullness. Periods of suspended computer time > 90s also do not
        charge accumulated hunger. Never makes the pet sick or ends the game.
        """
        now = self._life_clock(now)
        life = self.life
        frequency = self.settings.get("life_frequency", "normal")
        if frequency != self._life_frequency:
            if frequency == "lively":
                life["ambient_due"] = min(life["ambient_due"], now + 25)
            elif frequency == "quiet":
                life["ambient_due"] = max(life["ambient_due"], now + 180)
            else:
                life["ambient_due"] = min(life["ambient_due"], now + 100)
            self._life_frequency = frequency
        elapsed = now - life["last_tick"]
        continuous_online = online and self._life_online and 0 < elapsed <= 90
        if continuous_online:
            life["fullness"] = max(LIFE_FULLNESS_FLOOR, life["fullness"] - elapsed / LIFE_DECAY_SECONDS)
        # A recently emptied wallet is not an immediate demand to work.
        # Restart/hidden/suspended time never accumulates this online wait.
        if not continuous_online or life["coins"] != 0:
            self._empty_wallet_since = None
        elif self._empty_wallet_since is None:
            self._empty_wallet_since = now
        self._life_online = online
        life["last_tick"] = now
        if now < self._life_retry_at:
            return None
        ecology = self.data["ecology"]
        prior_update = ecology.get("last_update", now)
        growing = any(c and c.get("type") == "flower" and c.get("progress", 0.) < 100 for c in ecology.get("cells", []))
        ecology_events = []
        if now - prior_update >= 20:
            # The open workshop may already advance independently; both use
            # the same epoch so no double growth or repeated discovery.
            ecology_events = self._sync_ecology(advance=True, now=now)
        if ecology_events or (growing and now - self._life_save_at >= 45):
            self._life_save(now)
        result = self._settle_activity(now, automatic=True)
        if result is not None:
            return result
        if not online:
            return None
        if not self.settings.get("life_auto", True):
            if now - self._life_save_at >= 45:
                self._life_save(now)
            return None
        job = life["activity"]
        asleep_job = job is not None and job["id"] == "nap"
        hunger_due = life_is_hungry(life["fullness"]) and (life["last_ate"] == 0 or now - life["last_ate"] >= LIFE_SNACK_COOLDOWN)
        stocked = any(life["foods"].values())
        if not asleep_job and hunger_due and stocked:
            return self.feed_food(now=now, automatic=True)
        # Only the actual visible desktop arbiter authorizes new economic
        # choices. An old save, offline settlement, panel, sleep or busy pose
        # cannot create a new job or debit a purchase.
        safe = (economy_allowed is True and continuous_online and job is None and
                not self._sleeping and not self.settings.get("quiet",False))
        cheapest = min(LIFE_FOODS,key=lambda key:LIFE_FOODS[key][1])
        price = LIFE_FOODS[cheapest][1]
        if safe and hunger_due and not stocked and life["coins"] >= price:
            # Choose a single affordable real food. Compare each portion
            # with the current hunger and preserve positive variety weights
            # even on a limited budget. Deep hunger favors larger portions,
            # while near-threshold hunger and scarce money favor thrift.
            affordable=[key for key,item in LIFE_FOODS.items() if item[1]<=life["coins"]]
            desired=max(0.,75.-life["fullness"])
            weights=[(1.+max(0.,1.-abs(LIFE_FOODS[key][2]-desired)/40.)) /
                     (1.+LIFE_FOODS[key][1]/max(1.,life["coins"]-1.))
                     for key in affordable]
            chosen=random.choices(affordable,weights=weights,k=1)[0]
            # Purchase and actual eating remain separate real transactions.
            return self.buy_food(chosen,1,now=now,automatic=True)
        broke_and_needs_food = hunger_due and not stocked and life["coins"] < price
        zero_long_enough = (life["coins"] == 0 and self._empty_wallet_since is not None and
                            now-self._empty_wallet_since >= LIFE_EMPTY_WALLET_WAIT)
        work_ready = not life["last_auto_work"] or now-life["last_auto_work"] >= LIFE_AUTO_WORK_COOLDOWN
        if safe and work_ready and (broke_and_needs_food or zero_long_enough):
            # Existing five-minute job and genuine +7 completion, not a
            # parallel job or fake paycheck. Its start timestamp persists.
            return self.begin_activity("shop",now=now,automatic=True)
        if not asleep_job and job is None and hunger_due and not stocked and (economy_allowed is None or safe):
            stage = life.get("request_stage", 0)
            show_request = self.settings.get("life_bubbles", True) and not self.settings.get("quiet", False)
            followup = stage == 1 and life["fullness"] <= LIFE_SECOND_REQUEST_THRESHOLD and now - life["last_request"] >= LIFE_REQUEST_COOLDOWN
            if show_request and (stage == 0 or followup):
                life["request_stage"] = min(2, stage + 1)
                life["last_request"] = now
                life["last_ambient"] = now
                life["ambient_due"] = now + 65.
                self._life_save(now)
                line = ("零食篮空啦。等有零钱，或者有空的时候，我再去补一份点心。"
                        if stage == 0 else "肚子有点空，不过不用着急。慢慢攒够零钱就好。")
                return self._life_response("curious", line, "food_request", automatic=True)
        job = life["activity"]
        if job is None and now >= life["ambient_due"]:
            life["last_ambient"] = now
            lo, hi = LIFE_FREQUENCIES.get(self.settings.get("life_frequency"), LIFE_FREQUENCIES["normal"])
            life["ambient_due"] = now + random.uniform(lo, hi)
            choices = (
                ("sit", "小太阳发卡，今天也戴好啦。"),
                ("look", "刚刚好像看见一只从花间飞走的蝴蝶。"),
                ("wave", "在这儿伸个懒腰。喵～"),
                ("curious", "今天想给庭院留个好位置。"),
                ("happy", "想到小花会慢慢开，就忍不住开心。"),
                ("sleep", "小眯一下，尾巴还醒着呢。"),
            )
            # This preference steers the same occasional idle event; no tasks,
            # gardening advancement, extra coins, or additional timers.
            context = self.desktop_context()
            preference = context["preference"]
            preferred = {
                "read": (("read", "读一页故事就停……还是再读一页吧。"),
                         ("read", "这一页夹了朵花，闻不到香，可是很漂亮。")),
                "garden": (("garden", "整理一下叶子，给小花留点自己的地方。"),
                           ("garden", f'去看看「{context["named_flowers"][0]}」吧。' if context["named_flowers"]
                            else "给花苗说声你好。今天不忙，慢慢长吧。")),
                "nap": (("sleep", "先闭上眼听一会儿风。"),
                        ("sleep", "小憩一下，醒来再晒太阳。")),
            }.get(preference)
            if preferred and random.random() < .65:
                choices = preferred
            last = self._recent_lines.get("life_ambient")
            animation, line = random.choice([pair for pair in choices if pair[1] != last] or choices)
            self._recent_lines["life_ambient"] = line
            self._life_save(now)
            return self._life_response(animation, line, "ambient", automatic=True)
        if now - self._life_save_at >= 45:
            self._life_save(now)
        return None

    def _flower_unlocks(self) -> list[str]:
        n = len(self.data["blooms"])
        names = []
        for need, field, item, catalog in (
            (1, "decor", "lamp", DECOR), (1, "decor", "kettle", DECOR),
            (2, "decor", "bench", DECOR), (3, "decor", "stone", DECOR),
            (3, "seeds", "moonflower", FLOWERS), (4, "badges", "garden_keeper", BADGES),
        ):
            if n >= need and self._add(field, item):
                names.append(catalog[item][0])
        return names

    def plant(self, index: int, kind: str) -> dict[str, str]:
        if not 0 <= index < POTS or self.pots[index] or kind not in self.data["seeds"]:
            return self._garden_reaction("idle", "这只花盆还不能种这颗种子。")
        self.pots[index] = dict(kind=kind, stage=0, name="", ready_at=0.)
        self.save()
        return self._garden_reaction("happy", f"{FLOWERS[kind][0]}睡进泥土啦。浇一点水，叫它起来。")

    def water(self, index: int) -> dict[str, str]:
        if not 0 <= index < POTS or not self.pots[index]:
            return self._garden_reaction("idle", "先在花盆里放一颗种子吧。")
        pp = self.pots[index]
        if pp["stage"] >= 3:
            return self._garden_reaction("sit", f"{pp['name'] or FLOWERS[pp['kind']][0]}开着呢，不用再浇了。")
        remaining = math.ceil(pp["ready_at"] - time.time())
        if remaining > 0:
            return self._garden_reaction("look", f"泥土还润润的，再等{remaining}秒。")
        pp["stage"] += 1
        newly = []
        if pp["stage"] == 3:
            self._add("blooms", pp["kind"])
            if self._discover("bloom"):
                pp["name"] = pp["name"] or "太阳黑子"
                if pp["name"] == "太阳黑子":
                    self._discover("sunspot")
            newly = self._flower_unlocks()
            line = f"{pp['name'] or FLOWERS[pp['kind']][0]}开花了！"
            if newly:
                line += f" 新收藏：{'、'.join(newly)}。"
        else:
            pp["ready_at"] = time.time() + (4 if pp["stage"] == 1 else 7)
            line = ("第一片小叶子，才不是我偷偷画上去的。"
                    if pp["stage"] == 1 else "花苞鼓起来啦，它藏的什么颜色？")
        self.save()
        return self._garden_reaction("happy", line)

    def rename(self, index: int, name: str) -> dict[str, str]:
        if not 0 <= index < POTS or not self.pots[index]:
            return self._garden_reaction("idle", "空盆还没有花签。")
        pp = self.pots[index]
        nick = _name(name)
        pp["name"] = nick
        if nick == "太阳黑子":
            self._discover("sunspot")
        self.save()
        return self._garden_reaction("curious", f"花签写好啦：{nick}。" if nick else "把小名擦掉，写回它原本的名字。")

    def empty_pot(self, index: int) -> dict[str, str]:
        if not 0 <= index < POTS or not self.pots[index]:
            return self._garden_reaction("idle", "")
        self.pots[index] = None
        self.save()
        return self._garden_reaction("sit", "给下一颗种子腾出了一张床。已发现的花仍在图鉴里。")

    def scenes(self) -> list[tuple[str, str, str, str]]:
        def neighbors(i: int):
            x, y = i % 3, i // 3
            return tuple(j for j in range(SLOTS) if abs(x - j % 3) + abs(y - j // 3) == 1)
        matches = []
        for a, b, key, animation, title, text in (
            ("book", "lamp", "book_lamp", "curious", "灯下书签", "蘑菇灯亮了。再读两页……好吧，三页。"),
            ("bed", "ball", "bed_ball", "sleep", "装睡作战", "呼……糟糕，尾巴从猫窝里露出来了。"),
            ("bells", "stone", "wind_stone", "jump", "风踩着月亮", "铃响了一下，我跳对了！"),
            ("kettle", "book", "watering", "look", "花会回信", "我给花写了三个露珠逗号，它回我一个叹号。"),
        ):
            if a in self.slots:
                i = self.slots.index(a)
                if any(self.slots[j] == b for j in neighbors(i)):
                    matches.append((key, animation, title, text))
        if "bench" in self.slots and any(p and p["stage"] == 3 for p in self.pots):
            i = self.slots.index("bench")
            if any(self.slots[j] is None for j in neighbors(i)):
                matches.append(("sun_seat", "sit", "阳光专座", "阳光刚刚坐下了。我把另一半位置留给你。"))
        return matches

    def place_decor(self, index: int, key: str | None) -> dict[str, str]:
        if not 0 <= index < SLOTS or (key is not None and key not in self.data["decor"]):
            return self._garden_reaction("idle", "这个位置还摆不了它。")
        before = {x[0] for x in self.scenes()}
        if key is not None and key in self.slots:
            self.slots[self.slots.index(key)] = None
        self.slots[index] = key
        scene = next((x for x in self.scenes() if x[0] not in before), None)
        if scene:
            self._discover(scene[0])
        self.save()
        if scene:
            return self._garden_reaction(scene[1], scene[3])
        if key is not None:
            return self._garden_reaction(DECOR[key][3], DECOR[key][4])
        return self._garden_reaction("sit", "留点空地，也可以留一小格阳光。")

    def _garden_reaction(self, animation: str, text: str) -> dict[str, str]:
        # An empty, idle result does not replace a visible sleeping animation.
        if animation != "idle" or text:
            self.sync_sleeping(animation == "sleep")
        return reaction(animation, text)

    def visit_garden(self) -> dict[str, str]:
        scenes = self.scenes()
        if scenes:
            scene = next((x for x in scenes if x[0] not in self.data["journal"]),
                         scenes[self._scene_cursor % len(scenes)])
            self._scene_cursor += 1
            if self._discover(scene[0]):
                self.save()
            return self._garden_reaction(scene[1], scene[3])
        decor = [x for x in self.slots if x]
        if decor:
            item = DECOR[decor[self._scene_cursor % len(decor)]]
            self._scene_cursor += 1
            return self._garden_reaction(item[3], item[4])
        if any(p and p["stage"] == 3 for p in self.pots):
            return self._garden_reaction("happy", "有花的地方，风也会绕个弯。")
        return self._garden_reaction("curious", "院子挺安静。等花开了，要留个位置给风。")

    def _award_bouquet(self, result: dict) -> dict[str, str]:
        """Milestone gifts only; never repeatedly farm identical bouquet orders."""
        if not result.get("won"):
            return self._garden_reaction("shy", "花束还可以慢慢排。不消耗庭院里的真花。")
        level = result.get("level") or result.get("difficulty")
        seed = result.get("seed")
        if not isinstance(level,str) or level not in ("tutorial", "easy", "normal", "hard") or type(seed) is not int or not 0 <= seed < 2**128:
            return self._garden_reaction("idle", "这份花束记录暂时未能收录。")
        key = f"bouquet:v1:{level}:{seed:08x}"
        wins = self.data["bouquet_wins"]
        tier = _integer(result.get("tier"), low=1, high=3)
        if result.get("perfect") is not True:
            tier = 1
        elif tier == 3 and _integer(result.get("hints")) > 0:
            tier = 2
        previous = wins.get(key, 0)
        if previous >= tier:
            return self._garden_reaction("happy", "这封花束来信已经收录啦。可以再玩，不会重复领奖。")
        wins[key] = tier
        if previous == 0:
            customer = result.get("customer")
            if isinstance(customer,str) and customer.strip():
                self._add("bouquet_customers", customer.strip()[:80])
        new, coins = [], 0
        for achieved, badge, amount in (
            (bool(wins), "bouquet_first", 3),
            (len(self.data["bouquet_customers"]) >= 3, "bouquet_letters", 3),
            (tier == 3, "bouquet_master", 2),
            (len(wins) >= 6, "bouquet_collection", 4),
        ):
            if achieved and self._add("badges", badge):
                coins += amount
                new.append(BADGES[badge][0])
        self.life["coins"] = min(999999, self.life["coins"] + coins)
        if coins:
            self._empty_wallet_since=None
        self.save()
        line = "花束的心意已经寄出去啦。"
        if new:
            line += f"纪念：{'、'.join(new)}，收到 {coins} 枚零钱！"
        elif previous:
            line += "这次比上次更精致，最佳纪录更新。"
        else:
            line += "手帐里又留下了一张小来信。"
        return self._garden_reaction("happy", line)

    def award_game(self, game: str, result: dict) -> dict[str, str]:
        """Record each trail only once per rank, sharing IDs across retries."""
        if game not in ("path", "catch", "bouquet") or not isinstance(result, dict):
            return self._garden_reaction("idle", "")
        if game == "bouquet":
            return self._award_bouquet(result)
        score = _integer(result.get("score"))
        catch_record = game == "catch" and score > self.data["catch_best"]
        if catch_record:
            self.data["catch_best"] = score
        if not result.get("won"):
            if catch_record:
                self.save()
                return self._garden_reaction("happy", f"虽没到目标，{score} 分是新纪录。给这阵风记一笔。")
            return self._garden_reaction("shy", "没关系，再玩一局也不用交门票。")
        level = str(result.get("level") or result.get("difficulty") or "")[:60]
        seed = result.get("seed")
        raw_id = result.get("challenge_id")
        curated_id = result.get("curated_id") if game == "path" else None
        if curated_id not in CURATED_IDS:
            curated_id = None
        if curated_id:
            keyparts = ("curated:v2", curated_id)
        elif game == "path" and seed not in (None, ""):
            level_id = level
            keyparts = (str(level_id)[:60], str(seed)[:160])
        elif raw_id not in (None, ""):
            keyparts = (str(raw_id)[:200],)
        else:
            keyparts = (level, str(seed))
        key = game + ":" + hashlib.sha256(repr(keyparts).encode("utf-8")).hexdigest()
        rank = (2 if result.get("perfect") or _integer(result.get("total")) > 0 and
                _integer(result.get("collected")) >= _integer(result.get("total")) else 1) if game == "path" else 1
        steps = _integer(result.get("steps"), high=90)
        best_changed = catch_record
        if game == "path" and steps > 0 and steps < self.data["path_best"].get(key, 91):
            self.data["path_best"][key] = steps
            best_changed = True
        if curated_id:
            tier = _integer(result.get("tier"), low=1, high=3)
            if tier > self.data["curated_wins"].get(curated_id, 0):
                self.data["curated_wins"][curated_id] = tier
                best_changed = True
        new_challenges = []
        if game == "catch":
            # Criteria are based on measured results from a completed, winning round.
            if level == "breeze" and _integer(result.get("best_combo")) >= 8:
                if self._add("catch_achievements", "combo"):
                    new_challenges.append("combo")
            if level == "gust" and _integer(result.get("gold_count")) >= 5:
                if self._add("catch_achievements", "gold"):
                    new_challenges.append("gold")
            if level == "whirl" and type(result.get("hazard_count")) is int and result["hazard_count"] == 0:
                if self._add("catch_achievements", "clean"):
                    new_challenges.append("clean")
        for achievement in new_challenges:
            self._add("badges", "catch_" + achievement)
        if all(k in self.data["curated_wins"] for k in CURATED_IDS):
            best_changed = self._add("badges", "curated_album") or best_changed
        if self.data["claimed"].get(key, 0) >= rank:
            if new_challenges:
                best_changed = True
            if best_changed:
                self.save()
            return self._garden_reaction("happy", "又走了一遍熟路。新纪录可以留下，但同一张小径的礼物不会重复领取。"
                            if game == "path" else "又接住一阵风。这个回合的礼物已经收过啦。")
        self.data["claimed"][key] = rank
        new = [CATCH_ACHIEVEMENTS[a] for a in new_challenges]
        if curated_id and len(self.data["curated_wins"]) == len(CURATED_IDS) and "trail_collection" not in self.data["memories"]:
            new.append(BADGES["curated_album"][0])
        def earn(field, item, source):
            if self._add(field, item):
                new.append(source[item][0])
        if game == "path":
            label = level.casefold()
            is_hard = any(x in label for x in ("hard", "challenge", "expert", "挑战", "困难", "3"))
            is_next = is_hard or any(x in label for x in ("medium", "normal", "advanced", "进阶", "普通", "2"))
            earn("seeds", "daisy", FLOWERS)
            earn("badges", "first_trail", BADGES)
            earn("decor", "lamp", DECOR)
            self._discover("trail")
            if is_next:
                earn("seeds", "violet", FLOWERS)
                earn("decor", "bench", DECOR)
            if is_hard:
                earn("seeds", "bluebell", FLOWERS)
                earn("decor", "stone", DECOR)
                earn("badges", "wind_dancer", BADGES)
            if rank == 2:
                earn("seeds", "poppy", FLOWERS)
                earn("badges", "all_seeds", BADGES)
                earn("decor", "bells", DECOR)
        else:
            self._discover("wind_win")
            earn("seeds", "daisy", FLOWERS)
            earn("decor", "lamp", DECOR)
            label = level.casefold()
            if any(x in label for x in ("gust", "whirl", "阵风", "旋风", "疾风")):
                earn("seeds", "violet", FLOWERS)
                earn("decor", "bench", DECOR)
            if any(x in label for x in ("whirl", "旋风", "疾风")):
                earn("seeds", "bluebell", FLOWERS)
                earn("decor", "stone", DECOR)
            if _integer(result.get("best_combo")) >= 6:
                earn("badges", "wind_dancer", BADGES)
        # A clear helps already-planted seeds, but doesn't overwrite names or stages.
        advanced = False
        for pp in self.pots:
            if pp and pp["stage"] < 3 and pp["ready_at"] > 0:
                advanced = advanced or pp["ready_at"] > time.time()
                pp["ready_at"] = 0.
        self.save()
        if new:
            return self._garden_reaction("jump", f"带回了{'、'.join(new)}。去庭院看看！")
        if advanced:
            return self._garden_reaction("happy", "带回的光照暖了花盆，现在可以浇水啦。")
        if game == "catch":
            return self._garden_reaction("happy", f"风暂时歇脚了。这局 {score} 分。")
        return self._garden_reaction("happy", "跑完啦！我刚刚衣兜里还有一颗小太阳。")
