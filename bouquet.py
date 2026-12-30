"""寄花与记忆：Sundot 的离线花束工坊。Original deterministic arrangement puzzles."""
from __future__ import annotations
import json
import os
import tempfile
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from random import Random, SystemRandom
from typing import Callable, Iterator

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeyEvent, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)


@dataclass(frozen=True)
class Flower:
    name: str
    family: str
    color: str
    crop: tuple[int, int, int, int]


FLOWERS = {
    "sunflower": Flower("向日葵", "warm", "#e2a32b", (114,43,232,190)),
    "poppy": Flower("虞美人", "warm", "#df805b", (80,27,188,137)),
    "daisy": Flower("小雏菊", "pale", "#e8d9ae", (144,71,150,113)),
    "moonflower": Flower("月光花", "pale", "#e2cce1", (80,40,201,173)),
    "violet": Flower("紫罗兰", "cool", "#a79acb", (193,92,110,112)),
    "bluebell": Flower("风铃草", "cool", "#87a9d2", (203,41,148,108)),
}
FAMILIES = {"warm":"暖色","pale":"浅色","cool":"冷色"}
IDS = tuple(FLOWERS)


@dataclass(frozen=True)
class Customer:
    name: str
    animal: str
    request: str
    reply: str
    paper: str
    ribbon: str


CUSTOMERS = {
    "rabbit": Customer("兔兔弥弥","rabbit","窗台上的第一封信，想送给远方的朋友。","我把它放到窗边了。风一吹，像朋友在挥手。","#f2dfc9","#bf8f88"),
    "fox": Customer("小狐狸灯灯","fox","今晚读书的小灯，想有一束花做邻居。","读到最后一页时，抬头就能看见这些颜色。","#ead0aa","#b47750"),
    "hedgehog": Customer("刺猬绒绒","hedgehog","给总爱等我的伙伴，扎一束不扎人的花吧。","今天祂抱住花时没有被扎到！是个很好的开始。","#e7ddba","#9b8f5e"),
    "owl": Customer("猫头鹰墨墨","owl","月亮刚升起来，送我一束清静的颜色吧。","把花放在夜灯旁，今晚读书的影子也软了。","#e8d9e8","#9680ad"),
    "bear": Customer("熊熊麦芽","bear","野餐结束之后，还想带一点好天气回家。","明天拿出野餐篮，就会闻到今天的味道。","#efdfaf","#bf9661"),
    "bird": Customer("小鸟叽叽","bird","给新搭好的窝添点暖意，不要太拥挤就好。","两片羽毛夹在花间，已经在窝里藏好啦。","#d9e4ce","#788c70"),
    "cat": Customer("小猫团团","cat","我的朋友今天很累，想给她一点特别的春天。","她笑的时候，花束被她抱得紧紧的。","#f1d9cf","#a97578"),
    "deer": Customer("小鹿薄荷","deer","林间小径又开了，想把它的颜色留在房里。","散步回来再看这束花，好像小径跟进了家里。","#dfe5d1","#889e72"),
}
CUSTOMER_IDS = tuple(CUSTOMERS)


@dataclass(frozen=True)
class Level:
    name: str
    count: int
    salt: int


LEVELS = {
    "tutorial": Level("初次寄花",3,0),
    "easy": Level("晨光",4,0xD49),
    "normal": Level("花信",5,0x49C1),
    "hard": Level("暮色",6,0xB5DE),
}


def family(fid):
    return FLOWERS[fid].family if isinstance(fid,str) and fid in FLOWERS else None


SLOTS = tuple("①②③④⑤⑥")


def position(i: int) -> str:
    return f"第 {SLOTS[i]} 位"


@dataclass(frozen=True)
class Rule:
    kind:str
    a:str|int
    b:str|int
    c:str=""

    def label(self):
        if self.kind=="count":
            return f"{FAMILIES[self.a]}花恰好 {self.b} 枝"
        if self.kind=="species":
            return f"{FLOWERS[self.a].name}恰好 {self.b} 枝"
        if self.kind=="slot":
            return f"{position(self.a)}放{FLOWERS[self.b].name}"
        if self.kind=="family":
            return f"{position(self.a)}放{FAMILIES[self.b]}花"
        i,j=int(self.a),int(self.b)
        comp={"same":"同色系","different":"不同色系","species_same":"同品种","species_different":"不同品种"}[self.c]
        return f"{SLOTS[i]} 与 {SLOTS[j]} {comp}"

    def status(self,values):
        """-1 contradictory, 0 incomplete, 1 currently satisfied."""
        if self.kind in ("count","species"):
            found=sum((family(value) if self.kind=="count" else value)==self.a for value in values)
            if found>int(self.b) or found+values.count(None)<int(self.b):
                return -1
            return int(found==int(self.b))
        if self.kind in ("slot","family"):
            item=values[int(self.a)]
            if item is None: return 0
            return 1 if (family(item) if self.kind=="family" else item)==self.b else -1
        left,right=values[int(self.a)],values[int(self.b)]
        if left is None or right is None: return 0
        same=left==right if self.c.startswith("species") else family(left)==family(right)
        return 1 if same==(self.c in ("same","species_same")) else -1


@dataclass(frozen=True)
class Order:
    level:str
    seed:int
    customer:str
    stock:tuple[int,...]
    required:tuple[Rule,...]
    bonus:Rule
    witness:tuple[str,...]

    @property
    def slots(self): return LEVELS[self.level].count
    @property
    def challenge_id(self): return f"bouquet:v1:{self.level}:{self.seed:08x}"


def _solutions(order:Order,include_bonus=False)->Iterator[tuple[str,...]]:
    values=[None]*order.slots
    left=list(order.stock)
    checks=order.required+((order.bonus,) if include_bonus else ())
    def search(index):
        if index==order.slots:
            if all(r.status(values)==1 for r in checks): yield tuple(values)
            return
        for i,fid in enumerate(IDS):
            if not left[i]: continue
            left[i]-=1
            values[index]=fid
            if all(r.status(values)!=-1 for r in checks): yield from search(index+1)
            values[index]=None
            left[i]+=1
    yield from search(0)


def solved(order,values,bonus=False):
    if len(values)!=order.slots or any(not isinstance(v,str) or v not in FLOWERS for v in values): return False
    if any(values.count(fid)>quantity for fid,quantity in zip(IDS,order.stock)): return False
    return all(r.status(values)==1 for r in order.required) and (not bonus or order.bonus.status(values)==1)


def new_order(level,seed):
    if level not in LEVELS: raise ValueError("Unknown arrangement level")
    seed=int(seed)&0xFFFFFFFF
    if level=="tutorial":
        return Order(level,0,"rabbit",(2,1,1,0,1,0),(Rule("count","warm",2),Rule("slot",1,"daisy")),Rule("slot",0,"sunflower"),("sunflower","daisy","poppy"))
    n=LEVELS[level].count
    rng=Random(seed^LEVELS[level].salt)
    chosen=rng.choice(CUSTOMER_IDS)
    candidate=None
    for _ in range(28):
        stock=tuple(rng.choice((1,1,2,2,3)) for _ in IDS)
        stems=[fid for fid,q in zip(IDS,stock) for _ in range(q)]
        if len(stems)<=n: continue
        example=tuple(rng.sample(stems,n))
        groups=tuple(map(family,example))
        if len(set(groups))<2 or len(set(example))<3: continue
        group=rng.choice(sorted(set(groups)))
        fixed=rng.randrange(n); pair=rng.randrange(n-1)
        checks=[Rule("count",group,groups.count(group)),Rule("slot" if level!="easy" else "family",fixed,example[fixed] if level!="easy" else groups[fixed])]
        if level!="easy":
            checks.append(Rule("pair",pair,pair+1,"same" if groups[pair]==groups[pair+1] else "different"))
        if level=="hard":
            other=rng.choice([fid for fid in IDS if fid!=example[fixed]])
            checks.append(Rule("pair",0,n-1,"same" if groups[0]==groups[-1] else "different"))
            checks.append(Rule("species",other,example.count(other)))
        bonus_options=[Rule("slot",i,v) for i,v in enumerate(example) if i!=fixed]
        bonus_options += [Rule("pair",i,j,"species_same" if example[i]==example[j] else "species_different") for i,j in combinations(range(n),2)]
        rng.shuffle(bonus_options)
        for bonus_rule in bonus_options[:8]:
            if bonus_rule in checks: continue
            order=Order(level,seed,chosen,stock,tuple(checks),bonus_rule,example)
            candidate=order
            if any(bonus_rule.status(route)!=1 for route in _solutions(order)): return order
    if candidate is not None: return candidate
    fallback=tuple(IDS[:n])
    rules=(Rule("slot",0,fallback[0]),Rule("count","warm",2))
    return Order(level,seed,chosen,(2,)*len(IDS),rules,Rule("slot",n-1,fallback[-1]),fallback)


class Worktable:
    def __init__(self,order):
        self.order=order
        self.values=[None]*order.slots
        self.past=[]
        self.hints=0
        self.delivered=False

    def left(self,fid):
        return self.order.stock[IDS.index(fid)]-self.values.count(fid)

    def place(self,index,fid):
        if self.delivered or not 0<=index<len(self.values) or fid==self.values[index]: return False
        if fid is not None and (fid not in FLOWERS or self.left(fid)<=0): return False
        self.past.append(tuple(self.values))
        if len(self.past)>60: self.past.pop(0)
        self.values[index]=fid
        return True

    def undo(self):
        if self.delivered or not self.past: return False
        self.values[:]=self.past.pop(); return True

    def clear(self):
        if self.delivered or not any(self.values): return False
        self.past.append(tuple(self.values))
        self.values[:]=[None]*self.order.slots
        return True

    def can_send(self): return not self.delivered and solved(self.order,self.values)

    def hint(self):
        if self.delivered or solved(self.order,self.values,True): return None
        self.hints+=1
        best=self.order.witness; best_matches=-1
        filled=sum(v is not None for v in self.values)
        for option in _solutions(self.order,True):
            matches=sum(a==b for a,b in zip(self.values,option))
            if matches>best_matches:
                best_matches,best=matches,option
                if matches==filled: break
        for index,wanted in enumerate(best):
            if self.values[index]!=wanted and self.left(wanted)>0: return index,wanted
        for index,wanted in enumerate(best):
            if self.values[index] is not None and self.values[index]!=wanted: return index,""
        return None

    def deliver(self):
        if not self.can_send(): return None
        self.delivered=True
        perfect=self.order.bonus.status(self.values)==1
        tier=(3 if self.hints==0 else 2) if perfect else 1
        return {"won":True,"level":self.order.level,"difficulty":self.order.level,"seed":self.order.seed,"customer":self.order.customer,
                "challenge_id":self.order.challenge_id,"tier":tier,"score":tier,"perfect":perfect,"flowers":list(self.values),"hints":self.hints}



def col(value,alpha=255):
    c=QColor(value); c.setAlpha(alpha); return c


def pen(value,width=1.0,alpha=255):
    p=QPen(col(value,alpha)); p.setWidthF(width)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    return p


def oval(p,x,y,w,h,fill,opacity=255):
    p.setPen(Qt.PenStyle.NoPen);p.setBrush(col(fill,opacity));p.drawEllipse(QRectF(x,y,w,h))


def shape(p,points,fill,outline,width=1.0,opacity=255):
    path=QPainterPath(QPointF(*points[0]))
    for xy in points[1:]: path.lineTo(QPointF(*xy))
    path.closeSubpath()
    p.setBrush(col(fill,opacity));p.setPen(pen(outline,width));p.drawPath(path)


def folded_paper(p,points,start,end,colors,outline):
    path=QPainterPath(QPointF(*points[0]))
    for xy in points[1:]:path.lineTo(QPointF(*xy))
    path.closeSubpath()
    gradient=QLinearGradient(QPointF(*start),QPointF(*end))
    for offset,shade in colors:gradient.setColorAt(offset,col(shade))
    p.setBrush(gradient);p.setPen(pen(outline,1.1));p.drawPath(path)


def _load_alpha_sprite(path):
    """Trim only transparent margins; reject opaque/corrupt optional art."""
    image=QImage(str(path))
    if image.isNull() or not image.hasAlphaChannel() or min(image.width(),image.height())<48:
        return None
    # Bound decoded size and scanning work independently of supplied asset.
    if max(image.width(),image.height())>768:
        image=image.scaled(768,768,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    image=image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw=image.constBits()
    w,h=image.width(),image.height()
    stride=image.bytesPerLine()
    left,top,right,bottom=w,h,-1,-1
    occupied=0
    for y in range(h):
        row=bytes(raw[y*stride+3:y*stride+4*w:4])
        # Tiny transparent watercolor fringing outside the visible object
        # should not increase its layout bounds.
        if not row or max(row)<=24:
            continue
        occupied+=sum(a>24 for a in row)
        xs=[x for x,a in enumerate(row) if a>24]
        left=min(left,xs[0]);right=max(right,xs[-1])
        top=min(top,y);bottom=max(bottom,y)
    if right-left<36 or bottom-top<36 or occupied>0.94*w*h:
        return None
    margin=max(1,round(min(w,h)*.008))
    left=max(0,left-margin);top=max(0,top-margin)
    right=min(w-1,right+margin);bottom=min(h-1,bottom+margin)
    return image.copy(left,top,right-left+1,bottom-top+1)


class FlowerArt:
    """Reuse transparent garden art: crop flower crowns only during rendering."""
    def __init__(self):
        self.heads={}
        root=Path(__file__).resolve().parent/"assets"/"garden"
        for fid,flower in FLOWERS.items():
            original=QImage(str(root/(fid+".png")))
            if original.isNull(): continue
            x,y,w,h=flower.crop; sx,sy=original.width()/450,original.height()/450
            self.heads[fid]=original.copy(int(x*sx),int(y*sy),int(w*sx),int(h*sy))
        optional=root.parent/"bouquet"
        self.portraits={}
        for aid in CUSTOMER_IDS:
            art=_load_alpha_sprite(optional/(aid+".png"))
            if art is not None and .55<=art.width()/art.height()<=1.6:
                self.portraits[aid]=art
        self.wrap=_load_alpha_sprite(optional/"wrap.png")
        if self.wrap is not None and not 1.55<=self.wrap.width()/self.wrap.height()<=3.7:
            self.wrap=None
        self._tinted_wraps={}

    def draw_wrap(self,p,c):
        """Place the paper mouth over the stems; paint heads afterward."""
        if self.wrap is None:
            return False
        image=self._tinted_wraps.get(c.animal)
        if image is None:
            image=self.wrap.copy()
            # A whisper of the customer's stationery hue; retain the native
            # hand-painted folds and ribbon highlights rather than recoloring.
            tint=QPainter(image)
            tint.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
            tint.fillRect(image.rect(),col(c.paper,32))
            tint.end()
            self._tinted_wraps[c.animal]=image
        ratio=image.width()/image.height()
        w=min(244,max(206,117*ratio))
        h=min(121,w/ratio)
        p.drawImage(QRectF(140-w/2,244-h,w,h),image)
        return True

    def draw(self,p,fid,rect):
        item=self.heads.get(fid)
        if item is not None and not item.isNull():
            s=min(rect.width()/item.width(),rect.height()/item.height())
            w,h=item.width()*s,item.height()*s
            fitted=QRectF(rect.center().x()-w/2,rect.center().y()-h/2,w,h)
            # The potted source can contain neighboring petals/foliage; an
            # oval mask keeps each picked crown soft-edged in the bouquet.
            p.save()
            mask=QPainterPath()
            mask.addEllipse(fitted.adjusted(-.6,-.6,.6,.6))
            p.setClipPath(mask)
            p.drawImage(fitted,item)
            p.restore()
            return
        p.save();p.translate(rect.center())
        s=min(rect.width(),rect.height())/55;p.scale(s,s)
        for angle in range(0,360,45):
            p.save();p.rotate(angle);oval(p,-8,-25,16,20,FLOWERS[fid].color);p.restore()
        oval(p,-8,-8,16,16,"#c19c4e");p.restore()

    def icon(self,fid):
        canvas=QPixmap(65,56);canvas.fill(Qt.GlobalColor.transparent)
        p=QPainter(canvas);p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        self.draw(p,fid,QRectF(0,0,65,56));p.end();return QIcon(canvas)


def customer_stamp(c,art=None):
    canvas=QPixmap(112,112);canvas.fill(Qt.GlobalColor.transparent)
    p=QPainter(canvas);p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
    p.setPen(pen(c.ribbon,2));p.setBrush(col(c.paper));p.drawRoundedRect(QRectF(5,5,102,102),14,14)
    p.setPen(pen("#ffffff",1.5,150));p.drawRoundedRect(QRectF(10,10,92,92),11,11)
    animal=c.animal
    portrait=art.portraits.get(animal) if art is not None else None
    if portrait is not None:
        # The parchment stamp remains the same customer-specific stationery,
        # but the illustrated animal occupies the full inside of the frame.
        scale=min(89/portrait.width(),92/portrait.height())
        pw,ph=portrait.width()*scale,portrait.height()*scale
        p.drawImage(QRectF(56-pw/2,103-ph,pw,ph),portrait)
        p.setPen(pen("#fffdf1",.9,185));p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(8,8,96,96),11,11)
        p.end();return canvas
    tone={"rabbit":"#f7efd9","fox":"#dda06e","hedgehog":"#e9d4af","owl":"#bea58f","bear":"#c5a182","bird":"#e4c783","cat":"#f1d1b3","deer":"#d6ae87"}[animal]
    if animal=="rabbit":
        oval(p,32,15,19,42,tone);oval(p,61,15,19,42,tone)
        oval(p,37,20,9,30,"#d8a69e");oval(p,66,20,9,30,"#d8a69e")
    elif animal in ("cat","fox","owl"):
        shape(p,[(25,60),(20,25),(48,45)],tone,c.ribbon)
        shape(p,[(88,60),(91,25),(62,45)],tone,c.ribbon)
        shape(p,[(28,51),(26,34),(42,47)],"#f0c6b6","#e4bbad")
        shape(p,[(85,51),(85,34),(70,47)],"#f0c6b6","#e4bbad")
    elif animal in ("bear","deer"):
        oval(p,20,26,29,29,tone);oval(p,63,26,29,29,tone)
        oval(p,26,32,15,15,"#efd6b5");oval(p,71,32,15,15,"#efd6b5")
        if animal=="deer":
            p.setPen(pen("#99775c",4))
            for x,direction in ((43,-1),(68,1)):
                p.drawLine(QPointF(x,37),QPointF(x+8*direction,16))
                p.drawLine(QPointF(x+4*direction,26),QPointF(x+14*direction,22))
    elif animal=="hedgehog":
        shape(p,[(14,64),(20,46),(19,33),(32,35),(39,20),(48,28),(57,17),(66,28),(77,21),(85,36),(93,34),(98,52),(99,70),(83,85),(31,85)],"#92775c","#88705b",2)
    else:
        shape(p,[(49,44),(48,22),(61,31),(71,28),(65,48)],"#d6ab57","#c29a4c")
    oval(p,24,37,65,54,tone)
    if animal in ("fox","owl","hedgehog"):
        oval(p,26,48,38,37,"#f8e7d5");oval(p,52,48,35,37,"#f8e7d5")
    oval(p,42,56,6,8,"#554635");oval(p,65,56,6,8,"#554635")
    oval(p,34,67,12,7,"#d9a08d",150);oval(p,69,67,12,7,"#d9a08d",150)
    if animal in ("owl","bird"): shape(p,[(53,65),(61,65),(57,73)],"#d49a3c","#c8913c")
    else: oval(p,53,65,8,5,"#9e7869")
    p.setPen(pen("#9f8d6f",1.6));p.drawArc(QRectF(46,69,20,10),180*16,180*16)
    p.end();return canvas


def _slot_centers(n):
    return {3:((58,94),(140,52),(222,94)),4:((42,104),(104,60),(176,60),(238,104)),
            5:((36,117),(87,75),(140,42),(193,75),(244,117)),
            6:((31,126),(72,79),(117,47),(163,47),(208,79),(249,126))}[n]


class BouquetCanvas(QWidget):
    chosen=Signal(int)
    removed=Signal(int)

    def __init__(self,art,parent=None,*,readonly=False):
        super().__init__(parent)
        self.art=art;self.readonly=readonly;self.order=None;self.values=()
        self.active=-1;self.hover=-1;self.delivered=False
        self.setMinimumSize(235,220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMouseTracking(not readonly)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if readonly else Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("花束插花台")
        self.setAccessibleDescription("选择花材再点击编号花位；右键取回。方向键选择花位，回车放入，退格取回。")

    def sizeHint(self): return QSize(280,252)

    def set_work(self,order,values,delivered=False):
        self.order,self.values,self.delivered=order,tuple(values),bool(delivered)
        if self.active>=order.slots:self.active=-1
        self.update()

    def _geometry(self):
        s=min(self.width()/280,self.height()/252)
        return (self.width()-280*s)/2,(self.height()-252*s)/2,s

    def _hit(self,pos):
        if self.order is None:return -1
        x,y,s=self._geometry();sx,sy=(pos.x()-x)/s,(pos.y()-y)/s
        i,(px,py)=min(enumerate(_slot_centers(self.order.slots)),key=lambda item:(item[1][0]-sx)**2+(item[1][1]-sy)**2)
        r=25 if self.order.slots>=5 else 30
        return i if (px-sx)**2+(py-sy)**2<=(r+4)**2 else -1

    def mouseMoveEvent(self,event):
        self.hover=self._hit(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.hover>=0 and not self.delivered else Qt.CursorShape.ArrowCursor)
        self.update()

    def leaveEvent(self,event):
        self.hover=-1;self.update();super().leaveEvent(event)

    def mousePressEvent(self,event):
        index=self._hit(event.position())
        if not self.readonly and not self.delivered and index>=0:
            self.active=index;self.setFocus(Qt.FocusReason.MouseFocusReason)
            if event.button()==Qt.MouseButton.LeftButton:self.chosen.emit(index)
            elif event.button()==Qt.MouseButton.RightButton:self.removed.emit(index)
            self.update();event.accept()
        else:super().mousePressEvent(event)

    def keyPressEvent(self,event):
        if self.readonly or self.delivered or self.order is None:return super().keyPressEvent(event)
        key=event.key()
        if key in (Qt.Key.Key_Left,Qt.Key.Key_Right):
            self.active=(self.active+(-1 if key==Qt.Key.Key_Left else 1))%self.order.slots;self.update()
        elif key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
            self.active=max(self.active,0);self.chosen.emit(self.active)
        elif key in (Qt.Key.Key_Backspace,Qt.Key.Key_Delete):
            if self.active>=0:self.removed.emit(self.active)
        else:return super().keyPressEvent(event)
        event.accept()

    def paintEvent(self,event):
        if self.order is None:return
        p=QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        x,y,s=self._geometry();p.translate(x,y);p.scale(s,s)
        order=self.order;c=CUSTOMERS[order.customer];centers=_slot_centers(order.slots)
        p.setBrush(col("#f7ecd7",200));p.setPen(pen("#e2d3b2",1.1));p.drawRoundedRect(QRectF(4,3,272,246),18,18)
        oval(p,63,226,154,12,"#d4c39f",120)
        for x,y in ((18,16),(255,22),(16,226),(254,226)):oval(p,x,y,5,5,"#d8c3aa",130)
        for i,(x,y) in enumerate(centers):
            fid=self.values[i]
            stem=QPainterPath(QPointF(x,y+8));stem.cubicTo(QPointF(x+(140-x)*.15,150),QPointF(140+(x-140)*.29,180),QPointF(140,223))
            p.setPen(pen("#748457" if fid else "#c8c1a3",3.1 if fid else 1.8,255 if fid else 170))
            p.setBrush(Qt.BrushStyle.NoBrush);p.drawPath(stem)
            if fid:
                p.save();p.translate(x+(140-x)*.22,y+(210-y)*.38);p.rotate(-34 if i%2==0 else 36)
                oval(p,-9,-2,22,9,"#98a66b");p.restore()
        if not self.art.draw_wrap(p,c):
            folded_paper(p,[(29,146),(109,157),(141,211),(171,157),(250,146),(182,224),(141,242),(99,224)],
                          (140,142),(140,242),[(0,"#e7cb9b"),(.43,c.paper),(1,"#c9a775")],"#c7a985")
            folded_paper(p,[(33,146),(136,179),(141,239),(100,218)],
                          (47,145),(134,216),[(0,"#fff1d4"),(.5,"#eed9b3"),(1,"#ddbc8f")],"#d5b995")
            folded_paper(p,[(246,146),(142,177),(141,239),(181,218)],
                          (240,150),(148,217),[(0,"#fff1df"),(.48,c.paper),(1,"#c5a683")],"#caaf91")
            p.setPen(pen("#fff5dd",2.1,175));p.drawLine(QPointF(46,151),QPointF(135,184));p.drawLine(QPointF(234,152),QPointF(146,183))
            oval(p,102,201,41,17,c.ribbon);oval(p,139,201,40,17,c.ribbon)
            shape(p,[(135,211),(124,233),(139,229),(143,214)],c.ribbon,c.ribbon)
            shape(p,[(144,211),(156,232),(146,228)],c.ribbon,c.ribbon)
            oval(p,134,200,15,16,c.ribbon)
            p.setPen(pen("#fff6d7",1.5,170));p.drawArc(QRectF(108,205,25,8),15*16,140*16)
        r=24 if order.slots>=5 else 30
        font=QFont("Microsoft YaHei UI",9);font.setWeight(QFont.Weight.DemiBold);p.setFont(font)
        for i,(x,y) in enumerate(centers):
            fid=self.values[i];node=QRectF(x-r,y-r,r*2,r*2)
            border="#b48c4f" if i in (self.active,self.hover) else "#b8af8f"
            if not self.delivered:
                p.setBrush(col("#fff8e7",170 if not fid else 115));outline=pen(border,2 if i in (self.active,self.hover) else 1.15)
                if not fid:outline.setDashPattern([3.1,3.1])
                p.setPen(outline);p.drawEllipse(node)
            if fid:self.art.draw(p,fid,node.adjusted(-1,-1,1,1))
            if not self.delivered:
                oval(p,x-9,y+r-8,18,18,"#f9efd6");p.setPen(pen("#866b47"))
                p.drawText(QRectF(x-10,y+r-8,20,18),Qt.AlignmentFlag.AlignCenter,str(i+1))
        if self.delivered:
            for x,y in ((23,84),(248,57),(224,185)):
                oval(p,x-3,y-3,6,6,"#d3ae54");p.setPen(pen("#d7b65d",1.8))
                p.drawLine(QPointF(x-8,y),QPointF(x+8,y));p.drawLine(QPointF(x,y-8),QPointF(x,y+8))
        p.end()



# Bouquet workshop UI below.
_STYLE = """
QDialog#bouquetGame,QDialog#bouquetAlbum,QWidget#bouquetContent,QScrollArea#bouquetScroll { background:#fbf5e9; color:#554735; }
QScrollArea#bouquetScroll { border:0; }
QScrollBar:vertical { width:11px; background:#f2ebd9; border-radius:5px; margin:2px 1px; }
QScrollBar::handle:vertical { background:#c6b98a; min-height:22px; border-radius:4px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0px; }
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background:transparent; }
QLabel { background:transparent; color:#584a39; font-size:12px; }
QLabel#eyebrow { color:#8f7c5e; font-size:11px; font-weight:700; }
QLabel#headline { color:#544434; font-size:27px; font-weight:800; }
QLabel#person { color:#684d35; font-size:15px; font-weight:800; }
QLabel#caption { color:#837357; font-size:11px; }
QLabel#section { font-size:13px; font-weight:800;color:#6e623f; }
QFrame#letter { border:1px solid #e4d2af; background:#fffaf0; border-radius:13px; }
QFrame#rules { border:1px solid #ebdec2; background:#fff9eb;border-radius:13px; }
QLabel[rule="pending"] { color:#7e715b; border-radius:6px; background:#f4edda; padding:3px 5px; }
QLabel[rule="bad"] { color:#9e6451; border-radius:6px; background:#f6e8df; padding:3px 5px; }
QLabel[rule="met"] { color:#647445; border-radius:6px; background:#e7ead3; padding:3px 5px; }
QLabel#notice { padding:7px 10px; border-radius:10px; border:1px solid #e2d9bd; background:#f0edd9; }
QLabel#notice[tone="gold"] { color:#825923; background:#fbebc5; border-color:#e9d29b; }
QLabel#notice[tone="rose"] { color:#8c594b; background:#faeae2; border-color:#e8ccc0; }
QPushButton { color:#574934; background:#fff9ec; border:1px solid #ddcfb3;
border-radius:9px; padding:6px 8px; font-size:12px; }
QPushButton:hover { background:#f6e7c9; border-color:#c09d65; }
QPushButton:focus { border:2px solid #ac9467; padding:5px 7px; }
QPushButton:disabled { color:#a79c86; background:#f3eee2; border-color:#e8e0ce; }
QPushButton[role="main"] { color:#fffbe8; background:#748154; border-color:#687447; font-weight:800; }
QPushButton[role="main"]:hover { background:#626d45; }
QPushButton[role="main"]:disabled { color:#9c927a; background:#edeadb; border-color:#ded7bf; }
QPushButton[role="tab"]:checked {
background:#e3e8d0; color:#4f613f; border-color:#a3ad7c; font-weight:700; }
QPushButton[role="stock"] { text-align:left; padding:5px 11px; background:#fff9ed; }
QPushButton[role="stock"]:checked { background:#f4e7c4; border:1.5px solid #c9a25c; }
QPushButton[role="stock"]:disabled { color:#b2a692; background:#f3efe5; border-color:#e8decc; }
QListWidget { background:#fffaf0; border:1px solid #ded2b8; border-radius:10px; padding:4px; color:#594b37; }
QListWidget::item { padding:8px 4px;border-radius:5px; }
QListWidget::item:selected { background:#e6eacd; color:#515f3c; }
"""


class _BouquetContentLayout(QVBoxLayout):
    """Scroll-area viewport follows the authored logical design height."""
    def hasHeightForWidth(self):
        return False


class BouquetWindow(QDialog):
    def __init__(
        self,
        on_result: Callable[[dict], None],
        parent: QWidget | None = None,
        *,
        history_path: Path | None = None,
    ):
        super().__init__(parent)
        self._on_result = on_result
        self._art = FlowerArt()
        self._rng = SystemRandom()
        self._history_path = Path(history_path) if history_path is not None else None
        self._album: dict[str, dict] = {}
        self._last_seeds: dict[str, int] = {}
        self._last_level = "tutorial"
        self._read_history()
        self.setObjectName("bouquetGame")
        self.setWindowTitle("寄花与记忆 · Sundot 花束工坊")
        self.setModal(False)
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(490, 430)
        self.resize(548, 650)

        # High DPI/small screens: preserve illustrated workspace and legible
        # controls rather than squeezing or moving bottom operations off-screen.
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        self._scroll=QScrollArea(self)
        self._scroll.setObjectName("bouquetScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._content=QWidget()
        self._content.setObjectName("bouquetContent")
        # The original window was designed at 650 logical px; keep that
        # complete arrangement as scrollable content on smaller screens.
        # QLabel's conservative word-wrap sizeHint must not enlarge the
        # normal viewport and introduce an unnecessary scrollbar.
        self._content.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
        self._content.setMinimumHeight(650)
        root = _BouquetContentLayout(self._content)
        root.setContentsMargins(13, 11, 13, 11)
        # Four-pixel gutters preserve the full 220px canvas without the
        # content container exceeding its authored 650px design height.
        root.setSpacing(4)
        outer.addWidget(self._scroll)

        heading = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eye = QLabel("SUNDOT 花园手帖  /  花信")
        eye.setObjectName("eyebrow")
        title = QLabel("寄花与记忆")
        title.setObjectName("headline")
        titles.addWidget(eye)
        titles.addWidget(title)
        heading.addLayout(titles,1)
        self._album_button = QPushButton()
        self._album_button.setAutoDefault(False)
        self._album_button.clicked.connect(self._show_album)
        heading.addWidget(self._album_button)
        root.addLayout(heading)

        self._difficulty = QButtonGroup(self)
        self._level_buttons = {}
        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        for level, spec in LEVELS.items():
            button = QPushButton(spec.name)
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setProperty("role","tab")
            button.clicked.connect(lambda _checked=False, level=level: self._pick(level))
            button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            self._difficulty.addButton(button)
            self._level_buttons[level] = button
            tabs.addWidget(button)
        root.addLayout(tabs)

        letter = QFrame()
        letter.setObjectName("letter")
        letter_layout = QHBoxLayout(letter)
        letter_layout.setContentsMargins(8,5,10,5)
        letter_layout.setSpacing(9)
        self._stamp = QLabel()
        self._stamp.setFixedSize(72,72)
        letter_layout.addWidget(self._stamp)
        letter_text = QVBoxLayout()
        letter_text.setSpacing(2)
        self._person = QLabel()
        self._person.setObjectName("person")
        self._request = QLabel()
        self._request.setWordWrap(True)
        self._letter_code = QLabel()
        self._letter_code.setObjectName("caption")
        letter_text.addWidget(self._person)
        letter_text.addWidget(self._request)
        letter_text.addWidget(self._letter_code)
        letter_layout.addLayout(letter_text,1)
        root.addWidget(letter)

        center = QHBoxLayout()
        center.setSpacing(8)
        self.canvas = BouquetCanvas(self._art)
        self.canvas.chosen.connect(self._slot_clicked)
        self.canvas.removed.connect(self._take_back)
        center.addWidget(self.canvas, 3)
        rules_card = QFrame()
        rules_card.setObjectName("rules")
        rules_card.setMinimumWidth(182)
        rules_layout = QVBoxLayout(rules_card)
        rules_layout.setContentsMargins(8,7,8,7)
        rules_layout.setSpacing(3)
        note = QLabel("来信纸条")
        note.setObjectName("section")
        rules_layout.addWidget(note)
        self._rules_container = QVBoxLayout()
        self._rules_container.setSpacing(3)
        rules_layout.addLayout(self._rules_container)
        rules_layout.addStretch(1)
        bonus_title = QLabel("再加一点心意 · 可选")
        bonus_title.setObjectName("caption")
        rules_layout.addWidget(bonus_title)
        self._bonus = QLabel()
        self._bonus.setWordWrap(True)
        rules_layout.addWidget(self._bonus)
        center.addWidget(rules_card,2)
        root.addLayout(center,1)

        top_stock = QHBoxLayout()
        heading_stock = QLabel("练习花材盘")
        heading_stock.setObjectName("section")
        top_stock.addWidget(heading_stock)
        free = QLabel("用完可取回 · 不消耗庭院花朵")
        free.setObjectName("caption")
        top_stock.addStretch()
        top_stock.addWidget(free)
        root.addLayout(top_stock)

        self._selected: str | None = None
        self._flower_buttons = {}
        flower_group = QButtonGroup(self)
        grid = QGridLayout()
        grid.setSpacing(5)
        for index, fid in enumerate(IDS):
            button = QPushButton()
            button.setProperty("role", "stock")
            button.setIcon(self._art.icon(fid))
            button.setIconSize(QSize(44, 42))
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, fid=fid: self._select(fid))
            flower_group.addButton(button)
            self._flower_buttons[fid] = button
            grid.addWidget(button,index//3,index%3)
        self._flower_group = flower_group
        root.addLayout(grid)

        self._notice = QLabel()
        self._notice.setObjectName("notice")
        self._notice.setWordWrap(True)
        self._notice.setMinimumHeight(36)
        root.addWidget(self._notice)

        buttons = QHBoxLayout()
        buttons.setSpacing(5)
        self._hint = QPushButton("提示")
        self._undo = QPushButton("撤回")
        self._reset = QPushButton("重搭")
        self._new = QPushButton("下一封")
        self._send = QPushButton("送出花束")
        self._send.setProperty("role","main")
        for button in (self._hint,self._undo,self._reset,self._new,self._send):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        self._hint.clicked.connect(self._get_hint)
        self._undo.clicked.connect(self._back_step)
        self._reset.clicked.connect(self._reset_work)
        self._new.clicked.connect(self._next_order)
        self._send.clicked.connect(self._deliver)
        root.addLayout(buttons)

        footer = QLabel("先选花材，再点编号花位；右键取回。提示不扣库存，只影响金章。")
        footer.setObjectName("caption")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setWordWrap(True)
        root.addWidget(footer)
        self._scroll.setWidget(self._content)
        self._pick(self._last_level)

    def _tell(self, text, tone="plain"):
        self._notice.setText(text)
        if self._notice.property("tone") != tone:
            self._notice.setProperty("tone",tone)
            self._notice.style().unpolish(self._notice)
            self._notice.style().polish(self._notice)

    def _pick(self, level):
        self._level_buttons[level].setChecked(True)
        old = getattr(self,"work",None)
        if old and old.order.level == level:
            self.canvas.setFocus()
            return
        if level not in self._last_seeds:
            self._last_seeds[level] = 0 if level == "tutorial" else self._rng.getrandbits(32)
        self._load(new_order(level,self._last_seeds[level]))

    def _load(self, order):
        self.work = Worktable(order)
        self._last_seeds[order.level] = order.seed
        self._last_level = order.level
        self._level_buttons[order.level].setChecked(True)
        person = CUSTOMERS[order.customer]
        self._stamp.setPixmap(customer_stamp(person,self._art).scaled(self._stamp.size(),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        self._person.setText(person.name + "　寄来一封信")
        self._request.setText(person.request)
        self._letter_code.setText(f"{LEVELS[order.level].name}  ·  {order.seed:08X}  ·  {order.slots} 枝插花")
        self._rule_widgets=[]
        while self._rules_container.count():
            item = self._rules_container.takeAt(0)
            old_widget=item.widget()
            if old_widget:
                old_widget.hide()
                old_widget.setParent(None)
                old_widget.deleteLater()
        for rule in order.required:
            row=QLabel()
            row.setWordWrap(True)
            self._rules_container.addWidget(row)
            self._rule_widgets.append(row)
        self.canvas.active = -1
        self.canvas.hover = -1
        self._select(next(fid for fid,q in zip(IDS,order.stock) if q),refresh=False)
        self._tell("教学：第②位是小雏菊，左右都放暖色花。先选择花材，再点相应花位。"
                   if order.level=="tutorial" else "挑花、插花，读懂小纸条。满足每项必选条件就可以寄出。")
        self._refresh()
        self.canvas.setFocus()
        self._write_history()

    def _select(self, fid, refresh=True):
        if self.work.delivered or self.work.left(fid) <= 0:
            return
        self._selected = fid
        self._flower_buttons[fid].setChecked(True)
        if refresh:
            self._tell(f"选好了{FLOWERS[fid].name}。再点击花束中的编号花位。")
            self.canvas.setFocus()

    def _slot_clicked(self,index):
        if self._selected is None or self.work.delivered:
            return
        fid=self._selected
        if self.work.place(index,fid):
            self._tell(f"把{FLOWERS[fid].name}放在{position(index)}。纸条随花束变化。")
            self._refresh()
        elif self.work.left(fid)<=0 and self.work.values[index]!=fid:
            self._tell("这类花已经插完啦，换一种，或者右键取回一枝。","rose")

    def _take_back(self,index):
        old=self.work.values[index] if 0<=index<len(self.work.values) else None
        if old and self.work.place(index,None):
            self._select(old,refresh=False)
            self._tell(f"把{FLOWERS[old].name}取回来啦。")
            self._refresh()

    def _back_step(self):
        if self.work.undo():
            self._tell("把刚刚的小决定改回来。")
            self._refresh()
        self.canvas.setFocus()

    def _reset_work(self):
        if self.work.delivered:
            self._load(self.work.order)
        elif self.work.clear():
            self._tell("回到空花束，重新慢慢搭配。")
            self._refresh()
        self.canvas.setFocus()

    def _next_order(self):
        level=self.work.order.level
        if level=="tutorial":
            self._pick("easy")
            return
        seed=self._rng.getrandbits(32)
        if seed==self.work.order.seed:
            seed=(seed+1)&0xFFFFFFFF
        self._load(new_order(level,seed))

    def _get_hint(self):
        result=self.work.hint()
        if result is None:
            self._tell("这束花已经有完整的心意了，可以寄出。","gold")
        else:
            index,fid=result
            self.canvas.active=index
            if fid:
                self._select(fid,refresh=False)
                self._tell(f"小提示：试把{FLOWERS[fid].name}放在{position(index)}。可继续自己推理。","gold")
            else:
                self._tell(f"小提示：先右键取回{position(index)}的花，腾出可用花材。","gold")
        self._refresh()
        self.canvas.setFocus()

    def _rule_text(self,widget,rule):
        state=rule.status(self.work.values)
        role={1:"met",0:"pending",-1:"bad"}[state]
        symbol={1:"✓",0:"·",-1:"×"}[state]
        widget.setText(f"{symbol}  {rule.label()}")
        if widget.property("rule")!=role:
            widget.setProperty("rule",role)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def _refresh(self):
        work=self.work
        self.canvas.set_work(work.order,work.values,work.delivered)
        for widget,rule in zip(self._rule_widgets,work.order.required):
            self._rule_text(widget,rule)
        self._rule_text(self._bonus,work.order.bonus)
        for fid,button in self._flower_buttons.items():
            flower=FLOWERS[fid]
            remain=work.left(fid)
            button.setText(f"{flower.name}\n{FAMILIES[flower.family]} · 余 {remain}")
            button.setEnabled(remain>0 and not work.delivered)
            button.setToolTip(f"{flower.name} · {FAMILIES[flower.family]} · 剩 {remain} 枝")
        self._send.setEnabled(work.can_send())
        self._hint.setEnabled(not work.delivered and not solved(work.order,work.values,True))
        self._undo.setEnabled(bool(work.past) and not work.delivered)
        self._reset.setEnabled(bool(any(work.values)) or work.delivered)
        self._reset.setText("再做一次" if work.delivered else "重搭")
        self._send.setText("已寄出" if work.delivered else "送出花束")
        self._album_button.setText(f"回忆册  {len(self._album)}")
        self._album_button.setEnabled(bool(self._album))

    def _deliver(self):
        result=self.work.deliver()
        if result is None:
            return
        customer=CUSTOMERS[result["customer"]]
        key=result["challenge_id"]
        if key not in self._album or self._album[key]["tier"]<result["tier"]:
            self._album.pop(key,None)
            if len(self._album)>=24:
                self._album.pop(next(iter(self._album)))
            self._album[key] = {
                "level":result["level"], "seed":result["seed"], "tier":result["tier"],
                "flowers":result["flowers"], "hints":result["hints"],
            }
            self._write_history()
        badge={1:"心意",2:"满枝",3:"金葵"}[result["tier"]]
        self._tell(f"「{badge}」花信已收好。{customer.reply}","gold")
        self._refresh()
        self._on_result(result)

    def _show_album(self):
        if not self._album:
            return
        dialog=QDialog(self)
        dialog.setObjectName("bouquetAlbum")
        dialog.setWindowTitle("花信回忆册")
        dialog.resize(640,410)
        dialog.setStyleSheet(_STYLE)
        page=QVBoxLayout(dialog)
        headline=QLabel("曾经寄出的花束")
        headline.setObjectName("headline")
        page.addWidget(headline)
        subtitle=QLabel("每张花信都是一份留念。选一张，可再次搭配同一封信。")
        subtitle.setWordWrap(True)
        page.addWidget(subtitle)
        body=QHBoxLayout()
        listing=QListWidget()
        listing.setMinimumWidth(200)
        listing.setIconSize(QSize(40,40))
        entries=list(reversed(list(self._album.values())))
        for item in entries:
            order=new_order(item["level"],item["seed"])
            person=CUSTOMERS[order.customer]
            name=person.name
            badge={1:"心意",2:"满枝",3:"金葵"}[item["tier"]]
            postcard=QListWidgetItem(QIcon(customer_stamp(person,self._art)),f"{name} · {badge}\n{LEVELS[order.level].name} · {order.seed:08X}")
            listing.addItem(postcard)
        body.addWidget(listing,2)
        preview=QVBoxLayout()
        art=BouquetCanvas(self._art,readonly=True)
        preview.addWidget(art,1)
        reply=QLabel()
        reply.setWordWrap(True)
        reply.setObjectName("notice")
        preview.addWidget(reply)
        body.addLayout(preview,3)
        page.addLayout(body,1)
        actions=QHBoxLayout()
        actions.addStretch(1)
        revisit=QPushButton("再读这封信")
        revisit.setProperty("role","main")
        close=QPushButton("合上回忆册")
        actions.addWidget(revisit)
        actions.addWidget(close)
        page.addLayout(actions)

        def select(row):
            if row<0 or row>=len(entries):
                return
            entry=entries[row]
            order=new_order(entry["level"],entry["seed"])
            art.set_work(order,entry["flowers"],True)
            reply.setText(CUSTOMERS[order.customer].reply)

        def replay():
            row=listing.currentRow()
            if row>=0:
                entry=entries[row]
                dialog.accept()
                self._load(new_order(entry["level"],entry["seed"]))
        listing.currentRowChanged.connect(select)
        listing.setCurrentRow(0)
        revisit.clicked.connect(replay)
        close.clicked.connect(dialog.reject)
        dialog.exec()

    def _read_history(self):
        path=self._history_path
        if path is None:
            return
        try:
            if path.stat().st_size>96*1024:
                return
            data=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,ValueError,RecursionError):
            return
        if not isinstance(data,dict) or data.get("version")!=1:
            return
        seeds=data.get("seeds")
        if isinstance(seeds,dict):
            for level in LEVELS:
                seed=seeds.get(level)
                if type(seed) is int and 0<=seed<=0xFFFFFFFF:
                    self._last_seeds[level]=0 if level=="tutorial" else seed
        chosen=data.get("last_level")
        if isinstance(chosen,str) and chosen in LEVELS:
            self._last_level=chosen
        album=data.get("album")
        if not isinstance(album,list):
            return
        for item in album[-24:]:
            if not isinstance(item,dict):
                continue
            level,seed=item.get("level"),item.get("seed")
            arrangement,hints=item.get("flowers"),item.get("hints")
            if (
                not isinstance(level,str) or level not in LEVELS
                or type(seed) is not int or not 0<=seed<=0xFFFFFFFF
                or not isinstance(arrangement,list) or len(arrangement)!=LEVELS[level].count
                or type(hints) is not int or not 0<=hints<=999999
            ):
                continue
            order=new_order(level,seed)
            if not solved(order,arrangement):
                continue
            perfect=order.bonus.status(arrangement)==1
            tier=(3 if hints==0 else 2) if perfect else 1
            key=order.challenge_id
            if key not in self._album or self._album[key]["tier"]<tier:
                self._album[key]={"level":level,"seed":order.seed,"flowers":arrangement,"tier":tier,"hints":hints}

    def _write_history(self):
        path=self._history_path
        if path is None:
            return
        name=None
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            data={"version":1,"last_level":self._last_level,"seeds":self._last_seeds,"album":list(self._album.values())[-24:]}
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,
                                             prefix=path.name+".",suffix=".tmp",delete=False) as file:
                name=file.name
                json.dump(data,file,ensure_ascii=False,separators=(",",":"))
                file.flush()
                os.fsync(file.fileno())
            os.replace(name,path)
        except OSError:
            pass
        finally:
            if name is not None:
                try:
                    os.unlink(name)
                except OSError:
                    pass


if __name__=="__main__":
    app=QApplication([])
    widget=BouquetWindow(print)
    widget.show()
    raise SystemExit(app.exec())


