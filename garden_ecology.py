"""Pure, offline ecology for Sundot's freely arranged outdoor workshop.

Growth is monotonic; there are no deadlines, damage, purchases or lost plants.
Layout is independent of original indoor pots; existing seed/decor entries are
permanent design licenses, not a finite resource to consume.
"""
from __future__ import annotations
import math
import time
import uuid
from typing import Any

COLS, ROWS = 5, 4
COUNT = COLS * ROWS
SPECIES = {
    "sunflower": ("向日葵", "#e9b23f", "sun"),
    "daisy": ("奶油雏菊", "#f7e7aa", "sun"),
    "violet": ("铃兰紫", "#af94cb", "shade"),
    "poppy": ("晚霞罂粟", "#e98c74", "sun"),
    "bluebell": ("薄雾风铃", "#83b6d3", "shade"),
    "moonflower": ("月光花", "#e7dcef", "moon"),
}
THEMES = {
    "morning": ("晴日", "东边晴、墙边半阴。", "#efd99a"),
    "evening": ("暮光", "暖光移到西边，东角留下凉荫。", "#f3c4a5"),
    "night": ("月夜", "中央花圃洒着月光，适合月光花。", "#bfc4e8"),
}
LIGHTS = {"sun": ("日照", "#dec675"), "shade": ("半阴", "#9db1aa"), "moon": ("月光", "#b8a9d2")}
VARIANTS = {
    "apricot": ("蜜杏", "daisy", ("daisy", "sunflower"), "#f2b675", "相邻的雏菊与向日葵都开花，同时解锁铃兰紫种子。"),
    "lavender": ("星雾", "bluebell", ("violet", "bluebell"), "#b6a5e1", "让铃兰紫与薄雾风铃相邻盛开。"),
    "blush": ("晨霞", "moonflower", ("moonflower", "poppy"), "#e9a8b6", "月夜中，让月光花和晚霞罂粟相邻盛开。"),
    "buttermilk": ("蜜奶", "sunflower", ("sunflower", "poppy"), "#efdb95", "让向日葵和晚霞罂粟相邻盛开。"),
}
HABITATS = {
    "path": ("石径", "#d3c6a9", "初始可自由铺设"),
    "basin": ("清水碟", "#8db5bb", "初始可自由布置"),
    "bench": ("花间长椅", "#abb983", "完成第一个花圃构图，或庭院已拥有长椅"),
    "nectar": ("花蜜亭", "#eab477", "两种花在花圃盛开"),
    "pond": ("小池塘", "#81b5ad", "完成水边休憩构图"),
    "bee_house": ("蜜蜂小屋", "#c99a60", "首次有蜜蜂造访"),
    "lantern": ("暖光灯", "#ebbb72", "三种花在花圃盛开，或庭院已拥有蘑菇灯"),
}
INDOOR = {"bed": "月牙猫窝", "ball": "毛线团", "book": "夹花绘本", "lamp": "蘑菇灯",
          "bench": "晒太阳长椅", "bells": "风铃", "kettle": "露珠水壶", "stone": "月牙踏石"}
VISITORS = {
    "sparrow": ("灰雀", "清水碟附近有一朵盛开的花。", "它把水珠甩成了一串小珍珠。"),
    "bee": ("蜜蜂邮差", "日照里的向日葵附近放一碟清水。", "收到了蜂蜜气味的来信！"),
    "ladybug": ("瓢虫园丁", "让至少两种盛开的花相邻。", "慢慢走也能把花叶看得清楚。"),
    "butterfly": ("翩翩蝶", "雏菊、铃兰紫或薄雾风铃，与另一种花相邻盛开。", "翅膀像一封会飞的花瓣信。"),
    "moth": ("月白飞蛾", "月夜，月光花旁有暖光灯。", "它来借一盏不会烧到翅膀的光。"),
    "frog": ("雨后小蛙", "小池塘旁有铃兰紫或薄雾风铃盛开。初访解锁薄雾风铃种子。", "一声轻轻的呱，原来池塘会回话。"),
}
ORDERS = {
    "sun_trail": ("晴天小径", "至少两朵盛开的花，且其中一朵贴着石径。", "解锁花间长椅、奶油雏菊种子"),
    "two_colors": ("不一样的晴天", "任意两种不同的花在花圃开过。", "解锁花蜜亭"),
    "water_rest": ("水边小憩", "让清水碟与任意长椅相邻。", "解锁小池塘"),
    "three_colors": ("三色花簇", "三种不同的花同时盛开。", "解锁暖光灯、晚霞罂粟种子"),
    "palette": ("自己的颜色", "发现一种由邻居花朵相遇得到的花色。", "彩页收藏"),
    "welcome": ("庭院交友记", "见过任意四种访客。", "朋友明信片"),
    "moon_meadow": ("月光散步", "在花圃邂逅月白飞蛾。", "月夜纪念"),
}
STAGE_LABELS = ("种下", "嫩芽", "花苞", "盛开")

def _n(x, default=0., lo=0., hi=100.):
    try:
        n = float(x)
        return max(lo,min(hi,n)) if math.isfinite(n) else default
    except (ValueError,TypeError,OverflowError): return default

def _list(x, keys):
    if not isinstance(x,list): return []
    return list(dict.fromkeys(k for k in x if isinstance(k,str) and k in keys))

def _stamp(now):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(now))

def _flower(raw):
    if not isinstance(raw,dict) or raw.get("type")!="flower": return None
    kind=raw.get("item")
    if not isinstance(kind,str) or kind not in SPECIES: return None
    variant=raw.get("variant")
    if not isinstance(variant,str) or variant not in VARIANTS or VARIANTS[variant][1]!=kind:
        variant=None
    uid=raw.get("uid")
    if not isinstance(uid,str) or len(uid)>40 or not uid: uid=uuid.uuid4().hex
    return {"type":"flower","item":kind,"variant":variant,"progress":_n(raw.get("progress")),"uid":uid}

def flower(kind, variant=None, progress=0.):
    return _flower({"type":"flower","item":kind,"variant":variant,"progress":progress})

def _cell(raw):
    if (f:=_flower(raw)) is not None: return f
    if not isinstance(raw,dict): return None
    kind=raw.get("type"); item=raw.get("item")
    if isinstance(item,str) and ((kind=="habitat" and item in HABITATS) or
                                 (kind=="decor" and item in INDOOR)):
        return {"type":kind,"item":item}
    return None

def restore_ecology(raw=None, *, now=None):
    """Validate old/new data without mutating the passed record or saving."""
    now=time.time() if now is None else float(now)
    cells=[None]*COUNT
    # A reversible starter plot gives a visible small sample of the loop.
    cells[6]=flower("sunflower",progress=22.)
    cells[11]={"type":"habitat","item":"path"}
    cells[7]={"type":"habitat","item":"basin"}
    out=dict(version=1,theme="morning",cells=cells,stash=[],variants=[],grown=[],
             visitors={},orders=[],blueprints=[None]*3,last_update=now,tend_count=0)
    if not isinstance(raw,dict): return out
    theme=raw.get("theme")
    if isinstance(theme,str) and theme in THEMES: out["theme"]=theme
    if isinstance(raw.get("cells"),list):
        out["cells"]=[_cell(raw["cells"][i]) if i<len(raw["cells"]) else None for i in range(COUNT)]
    if isinstance(raw.get("stash"),list):
        out["stash"]=[f for raw_f in raw["stash"][:100] if (f:=_flower(raw_f)) is not None]
    for key, catalog in (("variants",VARIANTS),("grown",SPECIES),("orders",ORDERS)):
        out[key]=_list(raw.get(key),catalog)
    if isinstance(raw.get("visitors"),dict):
        out["visitors"]={k:str(v)[:40] for k,v in raw["visitors"].items() if k in VISITORS and isinstance(v,str)}
    plans=raw.get("blueprints")
    if isinstance(plans,list):
        for i,plan in enumerate(plans[:3]):
            safe=_blueprint(plan)
            if safe: out["blueprints"][i]=safe
    out["last_update"]=_n(raw.get("last_update"),now,0.,max(now,0.))
    out["tend_count"]=int(_n(raw.get("tend_count"),0.,0.,1e7))
    # Never remove a visible historical variety on load.
    for c in out["cells"]+out["stash"]:
        if c and c["type"]=="flower":
            if c.get("variant") and c["variant"] not in out["variants"]:
                out["variants"].append(c["variant"])
            if c["progress"]>=100 and c["item"] not in out["grown"]:
                out["grown"].append(c["item"])
    return out

def neighbors(i):
    x,y=i%COLS,i//COLS
    return tuple(j for j in range(COUNT) if abs(j%COLS-x)+abs(j//COLS-y)==1)

def light(index, theme):
    x,y=index%COLS,index//COLS
    if theme=="night": return "moon" if 0<x<COLS-1 else "shade"
    if theme=="evening": return "sun" if x>=2 and y>0 else "shade"
    return "sun" if x<=2 and y>0 else "shade"

def is_flower(c,mature=False):
    return bool(c and c["type"]=="flower" and (not mature or c["progress"]>=100))

def stage(c):
    progress=c["progress"]
    return 3 if progress>=100 else 2 if progress>=62 else 1 if progress>=23 else 0

def title(c):
    if not c: return "空地"
    if c["type"]=="flower":
        return (VARIANTS[c["variant"]][0]+" · " if c.get("variant") else "")+SPECIES[c["item"]][0]
    if c["type"]=="decor": return INDOOR[c["item"]]
    return HABITATS[c["item"]][0]

def _item(c,kinds):
    return bool(c and c["type"]!="flower" and c["item"] in kinds)

def _near(cells,i,keys):
    return any(_item(cells[j],keys) for j in neighbors(i))

def habitats_available(data, decor=()):
    out={"path","basin"}
    orders=data["orders"]
    if "sun_trail" in orders or "bench" in decor: out.add("bench")
    if "two_colors" in orders or len(data["grown"])>=2: out.add("nectar")
    if "water_rest" in orders: out.add("pond")
    if "bee" in data["visitors"]: out.add("bee_house")
    if "three_colors" in orders or "lamp" in decor: out.add("lantern")
    return out

def _matures(data):
    return [(i,c) for i,c in enumerate(data["cells"]) if is_flower(c,True)]

def _pairs(data):
    cells=data["cells"]
    pairs=[]
    for i,c in _matures(data):
        for j in neighbors(i):
            if j>i and is_flower(cells[j],True):
                pairs.append((i,j,frozenset((c["item"],cells[j]["item"]))))
    return pairs

def eligible_visitors(data):
    """Composition determines current visitors immediately, not a random timer."""
    cells=data["cells"]
    matured=_matures(data)
    pairs=_pairs(data)
    found=set()
    for i,c in matured:
        if _near(cells,i,{"basin","pond"}):
            found.add("sparrow")
        if c["item"]=="sunflower" and light(i,data["theme"])=="sun" and _near(cells,i,{"basin","bee_house"}):
            found.add("bee")
        if c["item"] in ("violet","bluebell") and _near(cells,i,{"pond"}):
            found.add("frog")
        if c["item"]=="moonflower" and data["theme"]=="night" and _near(cells,i,{"lantern","lamp"}):
            found.add("moth")
    if any(len(p[2])==2 for p in pairs):
        found.add("ladybug")
        if any(p[2] & {"daisy","violet","bluebell"} for p in pairs):
            found.add("butterfly")
    return [key for key in VISITORS if key in found]

def ecology_seed_rewards(data):
    """Permanent earned seed licenses. No randomness or repeated claims.
    
    Each prerequisite can be achieved using only earlier-listed species:
    starter sunflower and water -> daisy, sunflower + daisy -> violet,
    three simultaneous species -> poppy, earned pond + violet -> bluebell.
    Moonflower is the existing shared three-species bloom reward.
    """
    earned=[]
    orders=data.get("orders",())
    visitors=data.get("visitors",{})
    if visitors or "sun_trail" in orders: earned.append("daisy")
    if "apricot" in data.get("variants",()): earned.append("violet")
    if "three_colors" in orders: earned.append("poppy")
    if "frog" in visitors: earned.append("bluebell")
    return earned

def next_seed_hint(data,seeds):
    if "daisy" not in seeds:
        return "等清水碟旁的向日葵开花；访客来访可赠送雏菊。"
    if "violet" not in seeds:
        return "让向日葵与雏菊相邻盛开，发现蜜杏花色并解锁铃兰紫。"
    if "poppy" not in seeds:
        return "把三种花一同种到盛开，完成三色花簇。"
    if "bluebell" not in seeds:
        if "sun_trail" not in data.get("orders",()):
            return "两朵花盛开且至少一朵紧挨石径，完成晴天小径获得长椅。"
        if "water_rest" not in data.get("orders",()):
            return "把长椅放在清水碟旁，完成水边小憩获得小池塘。"
        return "在小池塘邻格种一株铃兰紫，等雨后小蛙来看花。"
    if "moonflower" not in seeds:
        return "累计让三种不同花朵开花，解锁月光花。"
    return "六种种子已齐。继续搭配花色、邀请访客、保存你喜欢的蓝图。"

def _evaluate(data,now):
    events=[]
    matured=_matures(data); cells=data["cells"]; pairs=_pairs(data)
    kinds={p["item"] for _,p in matured}
    for _,p in matured:
        if p["item"] not in data["grown"]:
            data["grown"].append(p["item"])
            events.append("花圃初绽："+SPECIES[p["item"]][0])
    for key, (label,species,needed,_color,_hint) in VARIANTS.items():
        if key in data["variants"] or key=="blush" and data["theme"]!="night": continue
        if any(sets==set(needed) for _,_,sets in pairs):
            data["variants"].append(key)
            events.append("发现花色："+label+" · "+SPECIES[species][0])
    for key in eligible_visitors(data):
        if key not in data["visitors"]:
            data["visitors"][key]=_stamp(now)
            events.append("新朋友："+VISITORS[key][0])
    conditions={
        "sun_trail": len(matured)>=2 and any(_near(cells,i,{"path","stone"}) for i,_ in matured),
        "two_colors": len(data["grown"])>=2,
        "water_rest": any(_item(c,{"basin","pond"}) and _near(cells,i,{"bench"}) for i,c in enumerate(cells)),
        "three_colors": len(kinds)>=3,
        "palette": bool(data["variants"]),
        "welcome": len(data["visitors"])>=4,
        "moon_meadow": "moth" in data["visitors"],
    }
    for key in ORDERS:
        if conditions[key] and key not in data["orders"]:
            data["orders"].append(key)
            events.append("构图纪念："+ORDERS[key][0]+" · "+ORDERS[key][2])
    return events

def advance(data,seeds=(),*,life_tending=0,now=None):
    """Advance growing cells and discover ecology; writes only the supplied record."""
    now=time.time() if now is None else float(now)
    delta=max(0.,min(3600., now-data.get("last_update",now)))
    data["last_update"]=max(0.,now)
    tending=int(_n(life_tending,0.,0.,1e7))
    new_tending=tending>data["tend_count"]
    if new_tending: data["tend_count"]=tending
    cells=data["cells"]
    for i,c in enumerate(cells):
        if not is_flower(c) or c["progress"]>=100: continue
        # 75–105s, more neighboring water and suitable light gently accelerate.
        rate=1.28 if light(i,data["theme"])==SPECIES[c["item"]][2] else .94
        if _near(cells,i,{"basin","pond","kettle"}): rate+=.25
        if _near(cells,i,{"nectar","bee_house"}): rate+=.15
        c["progress"]=min(100.,c["progress"]+delta*rate+(30. if new_tending else 0.))
    before=set(ecology_seed_rewards(data))
    events=_evaluate(data,now)
    new_seeds=[k for k in ecology_seed_rewards(data) if k not in before and k not in seeds]
    if new_seeds:
        events.insert(0,"花圃礼物： "+"、".join(SPECIES[k][0] for k in new_seeds)+"种子。")
    if new_tending: events.insert(0,"Sundot 整理了花圃：嫩芽获得额外成长。")
    return events

def place(data,index,kind,item,*,seeds=(),decor=(),variant=None):
    if type(index) is not int or not 0<=index<COUNT: return False,"请选择花圃的一格。"
    if data["cells"][index]: return False,"这里已有住客。拖到别处换位，或先收起它。"
    if kind=="flower":
        if item not in SPECIES or item not in seeds: return False,"这种花还没有解锁。"
        if variant and (variant not in data["variants"] or VARIANTS[variant][1]!=item):
            return False,"这种花色仍待发现。"
        saved=next((i for i,c in enumerate(data["stash"]) if c["item"]==item and c.get("variant")==variant),None)
        c=data["stash"].pop(saved) if saved is not None else flower(item,variant)
        data["cells"][index]=c
        return True,("移植回来：" if saved is not None else "种下：")+title(c)
    if kind=="habitat" and item in habitats_available(data,decor) or kind=="decor" and item in INDOOR and item in decor:
        c={"type":kind,"item":item}; data["cells"][index]=c
        return True,"放置了："+title(c)
    return False,"这种摆件还未解锁，看看构图收藏。"

def move(data,a,b):
    if not(0<=a<COUNT and 0<=b<COUNT) or a==b or not data["cells"][a]:
        return False,"拖动花朵或摆件到另一个格子。"
    data["cells"][a],data["cells"][b]=data["cells"][b],data["cells"][a]
    return True,"换了位置，花朵成长进度没有丢失。"

def remove(data,i):
    if not 0<=i<COUNT or not data["cells"][i]: return False,"这格本来就是空的。"
    c=data["cells"][i]
    if is_flower(c):
        if len(data["stash"])>=100: return False,"苗圃已满，请先移植一些花苗。"
        data["stash"].append(c)
    data["cells"][i]=None
    return True,"收回苗圃，下次种植会继续成长。" if is_flower(c) else "摆件已收起，可以放到任何空地。"

def recolor(data,i,variant):
    if not 0<=i<COUNT or not is_flower(data["cells"][i]): return False,"请先选中花朵。"
    c=data["cells"][i]
    if variant is not None and (variant not in data["variants"] or VARIANTS[variant][1]!=c["item"]):
        return False,"该品种尚未发现这个花色。"
    c["variant"]=variant
    return True,"花色已更换，成长阶段不变。"

def ecology_summary(data):
    e=data.get("ecology",data) if isinstance(data,dict) else {}
    if not isinstance(e,dict) or "cells" not in e: return {"caption":"","flowers":0,"visitors":0,"active":[]}
    count=len(_matures(e))
    return {"caption":f"花圃 {count} 朵 · 来访 {len(e['visitors'])}/6",
            "flowers":count,"visitors":len(e["visitors"]),"active":eligible_visitors(e)}

def _template(c):
    safe=_cell(c)
    if not safe:return None
    if safe["type"]=="flower":
        return {"type":"flower","item":safe["item"],"variant":safe.get("variant")}
    return safe

def _blueprint(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get("cells"),list):return None
    name="".join(c for c in str(raw.get("name") or "花圃蓝图") if c.isprintable()).strip()[:18]
    theme=raw.get("theme")
    if not isinstance(theme,str) or theme not in THEMES:theme="morning"
    return {"name":name or "花圃蓝图","theme":theme,
            "cells":[_template(raw["cells"][i]) if i<len(raw["cells"]) else None for i in range(COUNT)]}

def save_blueprint(data,index,name):
    if not 0<=index<3:return False,"没有这个蓝图槽。"
    data.setdefault("blueprints",[None]*3)[index]=_blueprint({"name":name,"theme":data["theme"],"cells":data["cells"]})
    return True,"已将当前花圃保存为蓝图。"

def erase_blueprint(data,index):
    if not 0<=index<3:return False,"没有这个蓝图槽。"
    data.setdefault("blueprints",[None]*3)[index]=None
    return True,"已清除这个蓝图，花圃保持原样。"

def apply_blueprint(data,index,*,seeds=(),decor=()):
    """Atomic layout switch. Reuses each compatible plant once; stashes leftovers."""
    import copy
    plans=data.get("blueprints",[None]*3)
    if not 0<=index<3 or not plans[index]:return False,"此槽尚未保存蓝图。"
    plan=plans[index];desired=plan["cells"];allowed=habitats_available(data,decor)
    for c in desired:
        if not c:continue
        kind,item=c["type"],c["item"]
        if (kind=="flower" and (item not in seeds or c.get("variant") and c["variant"] not in data["variants"])) or (kind=="habitat" and item not in allowed) or (kind=="decor" and item not in decor):
            return False,"蓝图中的部分花种或摆件尚不能使用，未改动现有花圃。"
    pool=[(i,copy.deepcopy(c)) for i,c in enumerate(data["cells"]) if is_flower(c)]
    pool.extend((-1,copy.deepcopy(c)) for c in data["stash"] if is_flower(c))
    result=[]
    for i,c in enumerate(desired):
        if not c or c["type"]!="flower":
            result.append(copy.deepcopy(c));continue
        item,variant=c["item"],c.get("variant")
        # Same position/variety first, then exact variety by greatest growth,
        # then a compatible species with color safely changed.
        candidates=[j for j,(_,v) in enumerate(pool) if v["item"]==item]
        if candidates:
            j=max(candidates,key=lambda j:(pool[j][1].get("variant")==variant,
                     pool[j][0]==i,pool[j][1]["progress"]))
            _old,v=pool.pop(j);v["variant"]=variant;result.append(v)
        else:result.append(flower(item,variant))
    stash=[c for _,c in pool]
    if len(stash)>100:return False,"苗圃空间不足，暂时保留现有布局。"
    data["cells"]=result;data["stash"]=stash;data["theme"]=plan["theme"]
    return True,"已载入 "+plan["name"]+"；其余花苗收入苗圃，发现和成长均保留。"


def blueprint_scene(plan):
    """A read-only composition preview, not a historical photo or save.

    Render planned flowers at full bloom only to communicate the layout.
    This returns independent dictionaries with no growth clock, UID,
    reward/visitor state, or mutable references back into a save.
    """
    safe=_blueprint(plan)
    if safe is None:
        return {"theme":"morning","cells":[None]*COUNT}
    cells=[]
    for c in safe["cells"]:
        if c is None:cells.append(None)
        elif c["type"]=="flower":cells.append(dict(c,progress=100.))
        else:cells.append(dict(c))
    return {"theme":safe["theme"],"cells":cells}
