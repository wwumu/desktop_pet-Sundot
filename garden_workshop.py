"""A complete, optional outdoor garden-building workshop.
Uses the user's unlocked species and decor as design recipes. Runs entirely
locally. The UI owns only ecology, never other save sections.
"""
from __future__ import annotations
import copy
import math
import time
import uuid
from pathlib import Path

from shiboken6 import isValid
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QBrush, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QMenu, QDialog, QInputDialog, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

import garden_ecology as eco
from garden_environment import (GardenEnvironment, outdoor_backdrop,
    paint_outdoor_atmosphere, paint_water_ripple)

ROOT=Path(__file__).resolve().parent/"assets"
ART=ROOT/"ecology"
INK="#4c5139"
AA=QPainter.RenderHint.Antialiasing
SMOOTH=QPainter.RenderHint.SmoothPixmapTransform
COLORS={k:QColor(v[1]) for k,v in eco.SPECIES.items()}
THEME_TINT={"morning":QColor(255,235,176,12),"evening":QColor(244,177,137,34),"night":QColor(88,99,171,82)}
SITES={
    "sparrow": ("basin","pond"),"bee":("bee_house","basin"),"ladybug":(), "butterfly":(),
    "moth":("lantern","lamp"),"frog":("pond",),
}

def _box(p,r,color,stroke=None,rad=9):
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(stroke),1.) if stroke else Qt.PenStyle.NoPen)
    p.drawRoundedRect(r,rad,rad)

def _ell(p,r,color,stroke=None):
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(stroke),1.) if stroke else Qt.PenStyle.NoPen)
    p.drawEllipse(r)

def _line(p,a,b,c,w=1.4):
    pen=QPen(QColor(c),w);pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen);p.drawLine(a,b)

def _text(p,r,s,px=12,bold=False,color=INK,align=None):
    f=QFont("Microsoft YaHei UI");f.setPixelSize(max(9,int(px)));f.setBold(bold)
    p.setFont(f); p.setPen(QColor(color))
    p.drawText(r,align or Qt.AlignmentFlag.AlignCenter,
        QFontMetrics(f).elidedText(s,Qt.TextElideMode.ElideRight,max(1,int(r.width()))))

def _sprite(p,pm,r):
    if pm.isNull():return False
    scale=min(r.width()/pm.width(),r.height()/pm.height())
    w,h=pm.width()*scale,pm.height()*scale
    p.drawPixmap(QRectF(r.center().x()-w/2,r.bottom()-h,w,h),pm,QRectF(pm.rect()))
    return True

class PlotCanvas(QWidget):
    """Actual illustrated garden map. Only the selected and hovered tiles are outlined."""
    def __init__(self,data,on_cell,on_move,on_context):
        super().__init__()
        self.data=data;self.on_cell=on_cell;self.on_move=on_move;self.on_context=on_context
        self.selected=6;self.hover=-1;self.press=-1;self.tool=None;self.render_mode="live"
        self._down=None;self._drag=False;self._sprites={};self._tints={}
        self.backdrop=QPixmap(str(ART/"backdrop.png"));self._theme_backdrops={}
        self._environment=GardenEnvironment()
        self._environment_cache={}
        self._visual_seconds_override=None
        self._environment_timer=QTimer(self)
        self._environment_timer.setInterval(140)
        self._environment_timer.timeout.connect(self.update)
        self.setMouseTracking(True);self.setMinimumHeight(322);self.setMinimumWidth(360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setAccessibleName("花圃自由布置区，20个位置，可拖动交换")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    def set_environment(self,env):
        if env==self._environment:return
        self._environment=env
        self._sync_environment_timer()
        self.update()
    def _sync_environment_timer(self):
        if self.isVisible() and self.render_mode=="live" and self._environment.moving:
            if not self._environment_timer.isActive():self._environment_timer.start()
        else:self._environment_timer.stop()
    def showEvent(self,event):
        super().showEvent(event);self._sync_environment_timer()
    def hideEvent(self,event):
        self._environment_timer.stop();super().hideEvent(event)
    def sizeHint(self):return QSize(600,420)
    def _area(self):
        w=min(float(self.width()),float(self.height())*4/3)
        h=w*3/4
        return QRectF((self.width()-w)/2,(self.height()-h)/2,w,h)
    def _field(self):
        r=self._area()
        return QRectF(r.x()+r.width()*.08,r.y()+r.height()*.16,r.width()*.84,r.height()*.74)
    def _tile(self,i):
        r=self._field();w,h=r.width()/eco.COLS,r.height()/eco.ROWS
        return QRectF(r.x()+i%eco.COLS*w,r.y()+i//eco.COLS*h,w,h)
    def _index(self,pos):
        r=self._field()
        if not r.contains(pos):return -1
        x=int((pos.x()-r.x())/r.width()*eco.COLS)
        y=int((pos.y()-r.y())/r.height()*eco.ROWS)
        return y*eco.COLS+x if x<eco.COLS and y<eco.ROWS else -1
    def mouseMoveEvent(self,event):
        self.hover=self._index(event.position())
        if self._down is not None and (event.position()-self._down).manhattanLength()>7 and self.press>=0 and self.data["cells"][self.press]:
            self._drag=True
        self.setCursor(Qt.CursorShape.ClosedHandCursor if self._drag else
                       Qt.CursorShape.PointingHandCursor if self.hover>=0 else Qt.CursorShape.ArrowCursor)
        if self.hover>=0:
            a=self.data["cells"][self.hover]
            self.setToolTip(eco.title(a)+" · "+eco.LIGHTS[eco.light(self.hover,self.data["theme"])][0]+
                            (" · 拖动换位" if a else " · 点击布置" if self.tool else ""))
        else:self.setToolTip("")
        self.update()
    def leaveEvent(self,event):
        self.hover=-1;self.update();super().leaveEvent(event)
    def mousePressEvent(self,event):
        i=self._index(event.position())
        if event.button()==Qt.MouseButton.RightButton and i>=0:
            self.on_context(i,event.globalPosition().toPoint());return
        if event.button()==Qt.MouseButton.LeftButton:
            self.press=i;self._down=event.position();self._drag=False
            self.update()
    def mouseReleaseEvent(self,event):
        i=self._index(event.position())
        if event.button()==Qt.MouseButton.LeftButton:
            if self._drag and i>=0 and self.press>=0 and i!=self.press:
                self.on_move(self.press,i)
            elif i>=0 and self.press==i:
                self.on_cell(i)
            self._down=None;self._drag=False;self.press=-1;self.update()
    def keyPressEvent(self,event):
        i=self.selected
        dx={Qt.Key.Key_Left:-1,Qt.Key.Key_Right:1,Qt.Key.Key_Up:-eco.COLS,Qt.Key.Key_Down:eco.COLS}
        if event.key() in dx:
            self.selected=max(0,min(eco.COUNT-1,i+dx[event.key()]));self.on_cell(self.selected,observe_only=True)
        elif event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):self.on_cell(i)
        else:super().keyPressEvent(event)
    def _get(self,group,key):
        name=(group,key)
        if name not in self._sprites:self._sprites[name]=QPixmap(str(ROOT/group/(key+".png")))
        return self._sprites[name]
    def _plant(self,p,c,r):
        stage=eco.stage(c)
        key=c["item"] if stage==3 else "pot_bud" if stage==2 else "pot_sprout" if stage==1 else "pot_empty"
        pm=self._get("garden",key)
        # Runtime shader only over the upper plant; the planted pot keeps its original colors.
        if stage==3 and c.get("variant") and not pm.isNull():
            vk=(key,c["variant"])
            if vk not in self._tints:
                v=pm.copy()
                tint=QColor(eco.VARIANTS[c["variant"]][3]);tint.setAlpha(110)
                vp=QPainter(v);vp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
                vp.fillRect(0,0,v.width(),int(v.height()*.48),tint);vp.end()
                self._tints[vk]=v
            pm=self._tints[vk]
        if _sprite(p,pm,r):return
        x,y=r.center().x(),r.bottom();s=min(r.width(),r.height())/50.
        p.save();p.translate(x,y);p.scale(s,s)
        _ell(p,QRectF(-14,-4,28,5),"#59754f")
        if stage>0:
            _line(p,QPointF(0,-12),QPointF(0,-30),"#456e49",2.8)
            _ell(p,QRectF(-12,-25,13,7),"#6d9660");_ell(p,QRectF(0,-22,12,7),"#89a866")
        if stage>=2:
            color=eco.VARIANTS[c["variant"]][3] if c.get("variant") else eco.SPECIES[c["item"]][1]
            _ell(p,QRectF(-10,-38,20,14),color)
            if stage==3:
                for k in range(8):
                    rad=k*math.pi/4;_ell(p,QRectF(math.cos(rad)*8-5,math.sin(rad)*8-32-5,10,10),color)
                _ell(p,QRectF(-5,-37,10,10),"#b28e4f")
        _box(p,QRectF(-13,-13,26,13),"#c78e68","#936b49",3)
        _box(p,QRectF(-16,-15,32,5),"#d9a477",None,2)
        p.restore()
    def _habitat(self,p,item,r):
        # Shared illustrated furniture is used when possible.
        if _sprite(p,self._get("ecology",item),r):return
        key={"bench":"bench","lantern":"lamp","path":"stone"}.get(item)
        if key and _sprite(p,self._get("garden",key),r):return
        x,y=r.center().x(),r.bottom();s=min(r.width(),r.height())/60.
        p.save();p.translate(x,y);p.scale(s,s)
        _ell(p,QRectF(-22,-7,44,8),"#58764f")
        if item in ("basin","pond"):
            size=1 if item=="basin" else 1.35
            p.scale(size,.8*size)
            _ell(p,QRectF(-23,-25,46,26),"#c6c7a0","#8b9b83")
            _ell(p,QRectF(-19,-23,38,20),"#78b2bd","#6b9ea7")
            for xx,yy in ((-7,-15),(2,-8),(8,-16)):
                _line(p,QPointF(xx-4,yy),QPointF(xx+4,yy),"#d8f0de",1.4)
            if item=="pond":
                _ell(p,QRectF(-15,-13,13,8),"#7b9b69");_ell(p,QRectF(-9,-16,6,6),"#efc3cb")
        elif item=="nectar":
            _line(p,QPointF(-18,-7),QPointF(-18,-29),"#a27853",3)
            _line(p,QPointF(18,-7),QPointF(18,-29),"#a27853",3)
            _box(p,QRectF(-22,-28,44,7),"#e8b77a","#b89052",3)
            _ell(p,QRectF(-15,-22,30,17),"#cf9d58","#9f7848")
            _ell(p,QRectF(-13,-21,26,8),"#f3cf74")
        elif item=="bee_house":
            _box(p,QRectF(-19,-33,38,32),"#c89d63","#946e47",4)
            for row in range(3):
                for col in range(3):_ell(p,QRectF(-13+col*9,-26+row*8,4.5,4.5),"#775c38")
            _box(p,QRectF(-23,-37,46,7),"#ad7651","#8c674c",3)
        elif item=="bench":
            _box(p,QRectF(-23,-30,46,9),"#aeb889","#7f8a68",3)
            _box(p,QRectF(-24,-14,48,9),"#c3c894","#9f9f72",3)
            _line(p,QPointF(-17,-6),QPointF(-17,-1),"#756e50",3)
            _line(p,QPointF(17,-6),QPointF(17,-1),"#756e50",3)
        elif item=="lantern":
            _ell(p,QRectF(-17,-38,34,34),"#edd68a")
            _box(p,QRectF(-12,-29,24,26),"#e9ac52","#7e6644",4)
            _box(p,QRectF(-9,-26,18,17),"#f8dfa2",None,3)
        else:
            _ell(p,QRectF(-22,-17,44,18),"#d0c3a4","#a89b83")
            _ell(p,QRectF(-18,-15,35,11),"#e3d6b4")
        p.restore()
    def _draw_cell(self,p,c,r):
        if c["type"]=="flower":self._plant(p,c,r)
        elif c["type"]=="habitat":self._habitat(p,c["item"],r)
        elif not _sprite(p,self._get("garden",c["item"]),r):
            _box(p,r.adjusted(9,9,-9,0),"#e9d4af","#8b805c",7)
            _text(p,r,eco.INDOOR[c["item"]],10)
    def _visitor(self,p,key,r,t):
        pm=self._get("ecology",key)
        if _sprite(p,pm,r):return
        # compact recognizable fallback silhouettes; sprite assets are optional
        x,y=r.center().x(),r.center().y();s=r.height()/40.
        p.save();p.translate(x,y);p.scale(s,s)
        if key in ("bee","butterfly","moth"):
            wing="#d4e4dc" if key=="bee" else "#dda3af" if key=="butterfly" else "#eee0cb"
            _ell(p,QRectF(-17,-12,17,17),wing);_ell(p,QRectF(0,-12,17,17),wing)
            _ell(p,QRectF(-5,-9,10,19),"#cba047" if key=="bee" else "#6f6753")
            if key=="bee":
                _line(p,QPointF(-4,-3),QPointF(4,-3),"#654f39",2)
                _line(p,QPointF(-4,3),QPointF(4,3),"#654f39",2)
        elif key=="ladybug":
            _ell(p,QRectF(-12,-8,24,20),"#d56454","#693e3a")
            _line(p,QPointF(0,-7),QPointF(0,9),"#633b32",1.4)
            for xx,yy in [(-6,-3),(6,1),(-6,6)]:_ell(p,QRectF(xx-2,yy-2,4,4),"#754939")
        elif key=="frog":
            _ell(p,QRectF(-14,-6,28,19),"#8bad6b")
            _ell(p,QRectF(-12,-13,10,11),"#9bbd74");_ell(p,QRectF(2,-13,10,11),"#9bbd74")
            _ell(p,QRectF(-9,-10,4,4),"#3d5743");_ell(p,QRectF(5,-10,4,4),"#3d5743")
        else:
            _ell(p,QRectF(-15,-6,24,17),"#ab9175")
            _ell(p,QRectF(0,-13,14,14),"#9e8066")
            _ell(p,QRectF(-9,-5,13,10),"#806f59")
            _ell(p,QRectF(7,-9,3,3),"#4b4031")
            _line(p,QPointF(14,-4),QPointF(20,-2),"#d4a067",2)
        p.restore()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHints(AA|SMOOTH)
        scene=self._area();field=self._field()
        _box(p,scene,"#e5ecce","#a2ab88",12)
        theme=self.data["theme"]
        visual_theme=self._environment.outdoor_theme() if self._environment.follow else theme
        custom=None;variant=None
        if not self._environment.follow and theme!="morning":
            if theme not in self._theme_backdrops:
                self._theme_backdrops[theme]=QPixmap(str(ART/f"backdrop_{theme}.png"))
            alt=self._theme_backdrops[theme]
            if not alt.isNull():custom=alt
        backdrop=self.backdrop if custom is None else custom
        if self._environment.follow:
            backdrop,variant=outdoor_backdrop(ART,self._environment,self._environment_cache,theme)
        clip=QPainterPath();clip.addRoundedRect(scene,11,11);p.setClipPath(clip)
        if not backdrop.isNull():
            p.drawPixmap(scene,backdrop,QRectF(backdrop.rect()))
        else:
            _box(p,field.adjusted(-6,-6,6,6),"#c7d5a1","#b4c48d",8)
            for k in range(9):
                x=scene.x()+scene.width()*(.035+k*.115)
                _ell(p,QRectF(x,scene.bottom()-10,19,8),"#8bac79")
        t=self._visual_seconds_override if self._visual_seconds_override is not None else time.monotonic()
        if not self._environment.follow and custom is None:p.fillRect(scene,THEME_TINT[theme])
        if self._environment.follow and variant is None:p.fillRect(scene,THEME_TINT[visual_theme])
        paint_outdoor_atmosphere(p,scene,self._environment,variant,t)
        if visual_theme=="night":
            # Keep the actual layout intact; visual light follows the scene only.
            if not self._environment.follow and custom is None:
                y=scene.y()+scene.height()*.08;x=scene.right()-scene.width()*.095
                _ell(p,QRectF(x-13,y-10,23,23),"#f4eac1")
                _ell(p,QRectF(x-3,y-14,23,23),"#7c86a8")
                for dx,dy in ((-34,-5),(-50,5),(18,10)):
                    _line(p,QPointF(x+dx-2,y+dy),QPointF(x+dx+2,y+dy),"#f9efcd",1.1)
                    _line(p,QPointF(x+dx,y+dy-2),QPointF(x+dx,y+dy+2),"#f9efcd",1.1)
            for i,c in enumerate(self.data["cells"]):
                if c and c["type"]!="flower" and c["item"] in ("lantern","lamp"):
                    r=self._tile(i);pt=r.center()
                    glow=QRadialGradient(pt,r.width()*.8)
                    glow.setColorAt(0,QColor(255,212,99,112));glow.setColorAt(.55,QColor(255,212,99,32));glow.setColorAt(1,QColor(255,212,99,0))
                    p.setPen(Qt.PenStyle.NoPen);p.setBrush(QBrush(glow))
                    p.drawEllipse(pt,r.width()*.8,r.width()*.8)
        live=self.render_mode=="live"
        for i in range(eco.COUNT):
            r=self._tile(i)
            lum=eco.light(i,self.data["theme"])
            tone=QColor(eco.LIGHTS[lum][1]);tone.setAlpha(35 if lum=="sun" else 28)
            if live:_box(p,r.adjusted(2,2,-2,-2),tone,None,5)
            c=self.data["cells"][i]
            # Subtle targeting marks; the living scene remains primary.
            if live and c is None:
                dot=QColor("#8ea178");dot.setAlpha(125)
                _ell(p,QRectF(r.center().x()-2,r.center().y()-2,4,4),dot)
            if live and (i==self.selected or i==self.hover):
                fill=QColor("#fff3c4");fill.setAlpha(58 if i==self.selected else 43)
                stroke="#6f8a50" if i==self.selected else "#e6db9a"
                _box(p,r.adjusted(2,2,-2,-2),fill,stroke,6)
                _ell(p,QRectF(r.x()+5,r.y()+5,9,9),eco.LIGHTS[lum][1])
            draw=r.adjusted(r.width()*.08,r.height()*.05,-r.width()*.08,-r.height()*.04)
            if c:
                if self._drag and i==self.press:p.setOpacity(.48)
                self._draw_cell(p,c,draw);p.setOpacity(1.)
                if self._environment.follow and c["type"]=="habitat" and c["item"] in ("pond","basin"):
                    water_art=self._get("ecology",c["item"])
                    if not water_art.isNull():
                        ratio=min(draw.width()/water_art.width(),draw.height()/water_art.height())
                        pw,ph=water_art.width()*ratio,water_art.height()*ratio
                        # Match the fitted sprite, not the entire tile. Pond's lily pads
                        # occupy the right hand side; use open water to their left.
                        px=draw.center().x()-pw/2;py=draw.bottom()-ph
                        bounds=(.15,.62,.29,.16) if c["item"]=="pond" else (.18,.34,.60,.14)
                        surface=QRectF(px+bounds[0]*pw,py+bounds[1]*ph,
                                       bounds[2]*pw,bounds[3]*ph)
                        paint_water_ripple(p,surface,self._environment,t,i)
                if live and eco.is_flower(c) and c["progress"]<100:
                    w=r.width()*.52;x=r.center().x()-w/2;y=r.bottom()-4
                    _box(p,QRectF(x,y,w,3),"#dccfb2",None,1.5)
                    _box(p,QRectF(x,y,w*c["progress"]/100,3),"#779667",None,1.5)
                if live and eco.is_flower(c) and c.get("variant"):
                    _ell(p,QRectF(r.right()-10,r.y()+3,7,7),eco.VARIANTS[c["variant"]][3],"#faf1ca")
            elif live and self.tool and self.hover==i:
                k,item,variant=self.tool
                ghost=eco.flower(item,variant,100.) if k=="flower" else {"type":k,"item":item}
                p.setOpacity(.42);self._draw_cell(p,ghost,draw);p.setOpacity(1.)
        if self._environment.follow and not self._environment.motion:t=0.0
        occupied={}
        for j,key in enumerate(eco.eligible_visitors(self.data) if self.render_mode!="blueprint" else []):
            preferred=SITES.get(key,())
            sites=[i for item in preferred for i,c in enumerate(self.data["cells"]) if c and c.get("item")==item]
            if not sites:sites=[i for i,c in enumerate(self.data["cells"]) if eco.is_flower(c,True)]
            # Honor each creature's preferred habitat, but use another anchor or
            # corner before drawing silhouettes on top of each other.
            i=min(sites,key=lambda n:(occupied.get(n,0),sites.index(n))) if sites else j+1
            slot=occupied.get(i,0);occupied[i]=slot+1;r=self._tile(i)
            size=max(17.,min(r.width(),r.height())*(.35 if slot else .38))
            dx=math.sin(t*1.15+j*2.2)*size*.12;dy=math.sin(t*1.6+j)*size*.05
            x=r.right()-size-3 if slot%2==0 else r.left()+3
            y=r.top()+2 if slot<2 else r.bottom()-size-2
            pos=QRectF(x+dx,y+dy,size,size)
            self._visitor(p,key,pos,t)
        p.setClipping(False)
        if live:
            _box(p,QRectF(scene.x()+7,scene.y()+6,70,20),"#faf0ce",None,7)
            _text(p,QRectF(scene.x()+7,scene.y()+6,70,20),eco.THEMES[self.data["theme"]][0],11,True)


def _label(s="",muted=False):
    l=QLabel(s);l.setTextFormat(Qt.TextFormat.PlainText);l.setWordWrap(True)
    if muted:l.setStyleSheet("color:#6d7355;")
    return l

def _button(text,slot,primary=False):
    b=QPushButton(text);b.clicked.connect(slot)
    if primary:b.setProperty("primary",True)
    return b

def _scroll():
    s=QScrollArea();s.setWidgetResizable(True);s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setStyleSheet("QScrollArea {border:0;background:transparent;}");w=QWidget();v=QVBoxLayout(w)
    v.setContentsMargins(2,4,2,4);v.setSpacing(6);s.setWidget(w)
    return s,v

def _clear(v):
    while v.count():
        item=v.takeAt(0)
        if item.widget() is not None:item.widget().deleteLater()

def _card(title,desc,status,art=None,owned=True):
    f=QFrame();f.setStyleSheet("QFrame{background:#fffaf0;border:1px solid #d9ceb1;border-radius:9px;} QLabel{border:0;background:transparent;}")
    row=QHBoxLayout(f);row.setContentsMargins(9,7,9,7);row.setSpacing(8)
    if art and art.is_file():
        pm=QPixmap(str(art))
        if not pm.isNull():
            icon=QLabel();icon.setPixmap(pm.scaled(44,44,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            icon.setFixedSize(48,48);icon.setAlignment(Qt.AlignmentFlag.AlignCenter);row.addWidget(icon)
    col=QVBoxLayout();col.setSpacing(3)
    a=_label(title);a.setStyleSheet("font-weight:700;color:#48583a;" if owned else "font-weight:600;color:#817967;")
    col.addWidget(a);col.addWidget(_label(desc,True));row.addLayout(col,1)
    badge=_label(status);badge.setAlignment(Qt.AlignmentFlag.AlignCenter);badge.setStyleSheet("background:#e4ebd5;color:#526441;border-radius:6px;padding:4px;" if owned else "background:#eee6d4;color:#776c59;border-radius:6px;padding:4px;")
    row.addWidget(badge);return f

def render_plot(source,data,mode,width=480):
    """Read-only render of a detached canvas in the same artwork and geometry."""
    # The detached canvas never runs a live timer or writes state. Share caches so
    # modal previews don't repeatedly decode the same sprites.
    canvas=PlotCanvas(copy.deepcopy(data),lambda *a,**k:None,lambda *_:None,lambda *_:None)
    canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen,True)
    canvas.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
    canvas.backdrop=source.backdrop
    canvas._sprites=source._sprites;canvas._tints=source._tints
    canvas._theme_backdrops=source._theme_backdrops
    canvas.render_mode=mode;canvas.selected=-1;canvas.hover=-1
    if mode=="postcard":
        canvas._environment_cache=source._environment_cache
        canvas.set_environment(source._environment)
        canvas._visual_seconds_override=time.monotonic()
    canvas.resize(width,round(width*3/4))
    result=canvas.grab()
    canvas.deleteLater()
    return result


class BlueprintDialog(QDialog):
    """Only opened from the explicit blueprint button, no garden updates."""
    def __init__(self,workshop):
        super().__init__(workshop)
        self.workshop=workshop
        self.setObjectName("BlueprintDialog")
        self.setWindowTitle("花圃蓝图 · 三个布局槽")
        self.setModal(True)
        self.setMinimumWidth(615)
        self.setStyleSheet("""
QDialog#BlueprintDialog{background:#faf5e8;}
QFrame#BlueprintCard{background:#fffaf0;border:1px solid #ddcfac;border-radius:12px;}
QLabel#BlueprintName{font-size:14px;font-weight:700;color:#4e5b3d;}
QLabel#BlueprintCaption{font-size:11px;color:#76694e;}
QLabel#BlueprintInfo{color:#685938;background:#f7eed5;border-radius:8px;padding:7px;}
""")
        layout=QVBoxLayout(self);layout.setContentsMargins(13,13,13,12);layout.setSpacing(8)
        heading=_label("保存三片不同的花圃")
        heading.setStyleSheet("font-size:18px;font-weight:700;color:#56613c;")
        layout.addWidget(heading)
        layout.addWidget(_label("蓝图是可重用的布局示意，花朵按盛开显示，不是历史照片、实际花期或访客记录。载入只换布局，原花苗和成长进度依然保留。",True))
        self.cards=QHBoxLayout();self.cards.setSpacing(7);layout.addLayout(self.cards)
        footer=QHBoxLayout()
        self.post_btn=_button("保存当前花圃明信片",self._postcard)
        self.post_btn.setToolTip("仅保存虚拟景观画布，不含界面，不改变布局与成长。")
        footer.addWidget(self.post_btn);footer.addStretch()
        footer.addWidget(_button("返回花圃",self.reject,primary=True));layout.addLayout(footer)
        self.status=_label("明信片记录当前虚拟景观、花期与访客，仅在主动点击时保存。",True)
        self.status.setObjectName("BlueprintInfo");layout.addWidget(self.status)
        self.rebuild()
    def rebuild(self):
        _clear(self.cards)
        plans=self.workshop.data.get("blueprints",[None]*3)
        for i,plan in enumerate(plans):
            card=QFrame();card.setObjectName("BlueprintCard")
            col=QVBoxLayout(card);col.setContentsMargins(8,8,8,8);col.setSpacing(5)
            title=_label(f"{i+1:02} · "+(plan["name"] if plan else "空蓝图"))
            title.setObjectName("BlueprintName");title.setMinimumHeight(34);col.addWidget(title)
            preview=_label();preview.setFixedSize(180,135)
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pm=render_plot(self.workshop.canvas,eco.blueprint_scene(plan),"blueprint")
            if not pm.isNull():
                dpr=pm.devicePixelRatio()
                thumbnail=pm.scaled(round(180*dpr),round(135*dpr),
                    Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                thumbnail.setDevicePixelRatio(dpr)
                preview.setPixmap(thumbnail)
            else:preview.setText("预览未能绘制")
            preview.setToolTip("按盛开布局示意，不含实际花期和访客。")
            col.addWidget(preview,0,Qt.AlignmentFlag.AlignHCenter)
            desc=(f"{eco.THEMES[plan['theme']][0]} · "
                  f"花位 {sum(eco.is_flower(c) for c in plan['cells'])} · "
                  f"摆件 {sum(bool(c and c['type']!='flower') for c in plan['cells'])}") if plan else "尚未保存 · 可使用此槽"
            caption=_label(desc);caption.setObjectName("BlueprintCaption");col.addWidget(caption)
            apply=_button("载入布局",lambda checked=False,i=i:self._apply(i),primary=True)
            apply.setEnabled(bool(plan));col.addWidget(apply)
            save=_button("替换为当前…" if plan else "保存当前…",lambda checked=False,i=i:self._save(i))
            col.addWidget(save)
            erase=_button("清除蓝图",lambda checked=False,i=i:self._erase(i))
            erase.setEnabled(bool(plan));col.addWidget(erase)
            self.cards.addWidget(card,1)
    def _apply(self,i):
        w=self.workshop
        result=w._act(lambda:eco.apply_blueprint(w.data,i,seeds=w.state.data.get("seeds",()),decor=w.state.data.get("decor",())))
        if result:self.accept()
        else:self.status.setText(w.feed.text())
    def _save(self,i):
        if self.workshop._save_plan(i,self):
            self.status.setText(self.workshop.feed.text());self.rebuild()
    def _erase(self,i):
        if self.workshop._erase_plan(i,self):
            self.status.setText(self.workshop.feed.text());self.rebuild()
    def _postcard(self):
        ok,text,_path=self.workshop.save_postcard()
        self.status.setText(text)


class WorkshopWidget(QWidget):
    """Independent tab; rendering is read-only. Timer updates only while visible."""
    def __init__(self,state,on_reaction,*,on_manual_theme=None):
        super().__init__();self.state=state;self.on_reaction=on_reaction
        if not isinstance(state.data.get("ecology"),dict):
            state.data["ecology"]=eco.restore_ecology()
        self.data=state.data["ecology"];self.index=6;self.undo=[];self._sig=None
        self._dirty=False;self._last_save=time.monotonic();self._updating=False
        self.setStyleSheet("QComboBox {padding:5px 7px;border:1px solid #cbbf9c;border-radius:6px;background:#fffaf0;} QComboBox QAbstractItemView {background:#fffaf0;selection-background-color:#dfe9cf;} QWidget#FieldSummary {background:#f1f0dc;}")
        root=QVBoxLayout(self);root.setContentsMargins(0,3,0,3);root.setSpacing(5)
        title=QLabel("花圃工坊");title.setStyleSheet("font-weight:700;color:#4c5939;font-size:16px;")
        header=QHBoxLayout();header.addWidget(title);header.addStretch();self.caption=_label("",True);header.addWidget(self.caption)
        root.addLayout(header)
        self.tabs=QTabWidget();root.addWidget(self.tabs,1)
        layout=QVBoxLayout();layout.setContentsMargins(2,3,2,2);layout.setSpacing(5)
        stage=QWidget();stage.setLayout(layout);self.tabs.addTab(stage,"布置")
        top=QHBoxLayout();self.theme=QComboBox()
        for key,t in eco.THEMES.items():self.theme.addItem(t[0],key)
        self.theme.setToolTip("控制格子的生境光照。手动选择时，景观也会锁定在此主题；跟随时间天气只改变外观，不改变种植生境。")
        top.addWidget(_label("光照生境",True));top.addWidget(self.theme);top.addStretch()
        self.palette=QComboBox();self.palette.setMinimumContentsLength(13);self.palette.setToolTip("在工具箱选择种子或摆件，再点空地布置；已有物件可以拖动换位。");top.addWidget(self.palette,1)
        layout.addLayout(top)
        self.canvas=PlotCanvas(self.data,self._cell,self._move,self._menu)
        layout.addWidget(self.canvas,1)
        self.selection=_label();self.selection.setStyleSheet("color:#48583a;background:#eef0da;border-radius:7px;padding:5px;")
        layout.addWidget(self.selection)
        row=QHBoxLayout();self.remove_btn=_button("收起 / 保存花苗",self._remove)
        self.color_btn=_button("换花色",self._color);self.undo_btn=_button("撤销布置",self._undo)
        row.addWidget(self.remove_btn);row.addWidget(self.color_btn);row.addWidget(self.undo_btn)
        self.plan_btn=_button("蓝图",self._plans);row.addWidget(self.plan_btn);row.addStretch()
        self.legend=_label("",True);row.addWidget(self.legend)
        layout.addLayout(row)
        self.feed=_label("在工具箱选种子或摆件，再点空地布置；已有物件可以拖动换位。成长无需浇水打卡。",True)
        self.feed.setStyleSheet("color:#78623e;background:#faf0d8;border-radius:7px;padding:6px;")
        layout.addWidget(self.feed)
        self.seed_hint=_label("",True);self.seed_hint.setStyleSheet("color:#6c7755;font-size:11px;")
        layout.addWidget(self.seed_hint)
        for label,name in (("访客图鉴","vis_layout"),("构图纪念","orders_layout"),("花色收藏","colors_layout")):
            sc,v=_scroll();self.tabs.addTab(sc,label);setattr(self,name,v)
        self.palette.currentIndexChanged.connect(self._tool);self.theme.currentIndexChanged.connect(self._theme)
        if on_manual_theme is not None:
            self.theme.activated.connect(lambda *_: on_manual_theme())
        self.tabs.currentChanged.connect(lambda _:self.refresh())
        self.timer=QTimer(self);self.timer.setInterval(650);self.timer.timeout.connect(self._tick)
        self.refresh()
    def set_environment(self,env):
        self.canvas.set_environment(env)
    def _life_count(self):
        life=getattr(self.state,"life",{}) or {}
        return life.get("completed",{}).get("garden",0) if isinstance(life,dict) else 0
    def _save(self):
        self.state.save();self._dirty=False;self._last_save=time.monotonic()
        if getattr(self.state,"save_warning",""):
            self.feed.setText(self.state.save_warning)
    def _event(self,events,say=False):
        if not events:return
        # Unlike desktop popups this only updates the open field; explicit user actions can speak.
        self.feed.setText("  ·  ".join(events[:3]))
        if say:self.on_reaction("happy",events[0])
    def _advance(self,say=False):
        old=tuple((c.get("progress") if c and c["type"]=="flower" else None) for c in self.data["cells"])
        events=eco.advance(self.data,self.state.data.get("seeds",()),life_tending=self._life_count())
        new=tuple((c.get("progress") if c and c["type"]=="flower" else None) for c in self.data["cells"])
        self._dirty=self._dirty or new!=old or bool(events)
        self._event(events,say)
        if events or self._dirty and time.monotonic()-self._last_save>=15:self._save()
        return events
    def showEvent(self,event):
        super().showEvent(event);self._advance();self.refresh();self.timer.start()
    def hideEvent(self,event):
        self.timer.stop()
        if self._dirty:self._save()
        super().hideEvent(event)
    def _tick(self):
        if not self.isVisible():self.timer.stop();return
        self._advance();self.refresh()
    def _snapshot(self):
        return (copy.deepcopy(self.data["cells"]),copy.deepcopy(self.data["stash"]),self.data["theme"])
    def _record(self,snap):
        self.undo.append(snap);self.undo=self.undo[-10:]
    def _act(self,fn,*,select=None):
        self._advance();snap=self._snapshot();ok,text=fn()
        if select is not None:self.index=select
        self.feed.setText(text)
        if ok:
            self._record(snap);events=eco.advance(self.data,self.state.data.get("seeds",()),life_tending=self._life_count())
            self._event(events,True);self._save()
        self.refresh();return ok
    def _undo(self):
        if not self.undo:return
        self._advance()
        cells,stash,theme=copy.deepcopy(self.undo[-1])
        live={x["uid"]:x for x in self.data["cells"]+self.data["stash"] if eco.is_flower(x)}
        old={x["uid"] for x in cells+stash if eco.is_flower(x)}
        extras=[copy.deepcopy(x) for k,x in live.items() if k not in old]
        if len(stash)+len(extras)>100:
            self.feed.setText("苗圃空间不足，先移植一些花苗再撤销。");return
        self.undo.pop();stash.extend(extras)
        live={k:v["progress"] for k,v in live.items()}
        for c in cells+stash:
            if eco.is_flower(c):c["progress"]=max(c["progress"],live.get(c["uid"],0.))
        self.data["cells"]=cells;self.data["stash"]=stash;self.data["theme"]=theme
        self.data["last_update"]=time.time()
        self.feed.setText("已撤销。发现过的花色、访客和开花进度不会倒退。")
        self._save();self.refresh()
    def _plans(self):
        dialog = BlueprintDialog(self)
        try:
            dialog.exec()
        finally:
            if isValid(dialog):
                dialog.deleteLater()
    def _save_plan(self,i,parent=None):
        old=self.data.get("blueprints",[None]*3)[i]
        title="替换花圃蓝图" if old else "保存花圃蓝图"
        name,ok=QInputDialog.getText(parent or self,title,
            "布局名称（仅存位置和光照；实际花朵不会清除）：",
            text=old["name"] if old else f"花圃 {i+1}")
        if not ok:return False
        result,text=eco.save_blueprint(self.data,i,name)
        self.feed.setText(text)
        if result:self._save()
        return result
    def _erase_plan(self,i,parent=None):
        yes=QMessageBox.question(parent or self,"清除蓝图","只清除这个布局记录，不会改动现在的小花圃。",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if yes!=QMessageBox.StandardButton.Yes:return False
        result,text=eco.erase_blueprint(self.data,i);self.feed.setText(text)
        if result:self._save()
        return result
    def save_postcard(self):
        """Explicit action only: isolated copy of actual living canvas, no UI."""
        try:
            folder=self.state.path.parent/"postcards"
            folder.mkdir(parents=True,exist_ok=True)
            name="Sundot_花圃_"+time.strftime("%Y%m%d-%H%M%S")+"_"+uuid.uuid4().hex[:6]+".png"
            output=folder/name
            image=render_plot(self.canvas,self.data,"postcard",960)
            if image.isNull():
                return False,"没能绘制这张明信片。",None
            image=image.toImage()
            image.setText("Description","Sundot 虚拟景观明信片 · "+self.canvas._environment.caption())
            temp=folder/("."+uuid.uuid4().hex+".tmp")
            try:
                if not image.save(str(temp),"PNG"):
                    return False,"PNG 保存失败；请检查目录是否可写。",None
                temp.rename(output)
            finally:
                if temp.exists():temp.unlink()
            return True,f"已保存到 {folder.parent.name}/postcards/{name}",output
        except (OSError,RuntimeError) as exc:
            return False,f"未能保存明信片：{exc}",None

    def _tool(self,*_):
        if self._updating:return
        self.canvas.tool=self.palette.currentData();self.canvas.update()
    def _theme(self,*_):
        if self._updating:return
        key=self.theme.currentData()
        if key not in eco.THEMES or key==self.data["theme"]:return
        def change():
            self.data["theme"]=key
            return True,"换了光照主题："+eco.THEMES[key][1]+" 已长出的花朵不受影响。"
        self._act(change)
    def _cell(self,index,observe_only=False):
        self.index=index
        if not observe_only and self.palette.currentData() and not self.data["cells"][index]:
            kind,item,variant=self.palette.currentData()
            self._act(lambda:eco.place(self.data,index,kind,item,seeds=self.state.data.get("seeds",()),
                decor=self.state.data.get("decor",()),variant=variant),select=index)
        else:self.refresh()
    def _move(self,a,b):
        self._act(lambda:eco.move(self.data,a,b),select=b)
    def _remove(self):
        self._act(lambda:eco.remove(self.data,self.index))
    def _color(self):
        c=self.data["cells"][self.index]
        if not eco.is_flower(c):return
        menu=QMenu(self)
        menu.addAction("原本的颜色",lambda:self._act(lambda:eco.recolor(self.data,self.index,None)))
        for key in self.data["variants"]:
            if eco.VARIANTS[key][1]==c["item"]:
                menu.addAction(eco.VARIANTS[key][0],lambda k=key:self._act(lambda:eco.recolor(self.data,self.index,k)))
        try:
            menu.exec(self.color_btn.mapToGlobal(self.color_btn.rect().bottomLeft()))
        finally:
            if isValid(menu):
                menu.deleteLater()
    def _menu(self,i,point):
        self.index=i;self.refresh();menu=QMenu(self)
        if self.data["cells"][i]:
            menu.addAction("收起到苗圃 / 收纳",self._remove)
            if eco.is_flower(self.data["cells"][i]):menu.addAction("选择花色",self._color)
        else:menu.addAction("选择工具箱中的种子或摆件",lambda:self.palette.showPopup())
        try:
            menu.exec(point)
        finally:
            if isValid(menu):
                menu.deleteLater()
    def _rebuild(self):
        d=self.data;seeds=tuple(self.state.data.get("seeds",()));decor=tuple(self.state.data.get("decor",()))
        active=eco.eligible_visitors(d)
        sig=(seeds,decor,tuple(d["variants"]),tuple(d["orders"]),tuple(d["visitors"]),tuple(d["grown"]),tuple(active))
        if sig==self._sig:return
        self._sig=sig;old=self.palette.currentData();self._updating=True;self.palette.clear()
        self.palette.addItem("观察 / 拖动已有物件",None)
        for key,meta in eco.SPECIES.items():
            if key in seeds:
                self.palette.addItem("种花 · "+meta[0],("flower",key,None))
                for vid in d["variants"]:
                    if eco.VARIANTS[vid][1]==key:
                        self.palette.addItem("花色 · "+eco.VARIANTS[vid][0]+" "+meta[0],("flower",key,vid))
        for k in eco.HABITATS:
            if k in eco.habitats_available(d,decor):self.palette.addItem("布置 · "+eco.HABITATS[k][0],("habitat",k,None))
        for k in decor:
            if k in eco.INDOOR:self.palette.addItem("摆件 · "+eco.INDOOR[k],("decor",k,None))
        i=next((j for j in range(self.palette.count()) if self.palette.itemData(j)==old),0);self.palette.setCurrentIndex(i);self._updating=False
        self.canvas.tool=self.palette.currentData()
        _clear(self.vis_layout)
        self.vis_layout.addWidget(_label("访客不受打卡限制：满足环境就会出现。离开也是它的自由。",True))
        self.vis_layout.addWidget(_label("当前来访："+("、".join(eco.VISITORS[k][0] for k in active) or "等待花开"),True))
        for k,meta in eco.VISITORS.items():
            found=k in d["visitors"];desc=meta[1]+("\n"+meta[2] if found else "")
            self.vis_layout.addWidget(_card(meta[0],desc,"在场" if k in active else "见过" if found else "未见",ART/(k+".png"),found))
        self.vis_layout.addStretch()
        _clear(self.orders_layout)
        self.orders_layout.addWidget(_label("构图是建议，不是任务期限。满足条件立即留档；全都能慢慢来。独自在花圃中也能依次收齐所有花种。",True))
        self.orders_layout.addWidget(_label("园艺种子路线：初访／晴天小径→雏菊；蜜杏花色→铃兰紫；三色花簇→罂粟；雨后小蛙→风铃；三种花开过→月光花。",True))
        for k,meta in eco.ORDERS.items():
            done=k in d["orders"];self.orders_layout.addWidget(_card(meta[0],meta[1]+"\n"+meta[2],"留档" if done else "建议",None,done))
        self.orders_layout.addStretch()
        _clear(self.colors_layout)
        self.colors_layout.addWidget(_label("相邻花朵见面时发现新花色。发现后可永久播种或给同种花换色，不清除成长。",True))
        for k,meta in eco.VARIANTS.items():
            found=k in d["variants"];self.colors_layout.addWidget(_card(meta[0]+" · "+eco.SPECIES[meta[1]][0],meta[4],
                "已发现" if found else "未发现",ROOT/"garden"/(meta[1]+".png"),found))
        self.colors_layout.addWidget(_label("苗圃中已有开花记录："+("、".join(eco.SPECIES[x][0] for x in d["grown"]) or "等待第一朵花"),True))
        self.colors_layout.addStretch()
    def refresh(self):
        if self._updating:return
        self._rebuild()
        self._updating=True;self.theme.setCurrentIndex(max(0,self.theme.findData(self.data["theme"])));self._updating=False
        self.canvas.selected=self.index;self.canvas.update()
        summary=eco.ecology_summary(self.data);self.caption.setText(summary["caption"])
        hint=eco.next_seed_hint(self.data,self.state.data.get("seeds",()))
        self.seed_hint.setText("园艺线索 · "+hint);self.caption.setToolTip(hint)
        c=self.data["cells"][self.index]
        lum=eco.light(self.index,self.data["theme"]);desc=eco.LIGHTS[lum][0]
        if eco.is_flower(c):
            grow=eco.STAGE_LABELS[eco.stage(c)];bonus=" · 光照适宜" if eco.SPECIES[c["item"]][2]==lum else " · 慢慢长"
            label=eco.title(c)+" · "+grow+f" {int(c['progress'])}% · "+desc+bonus
        else:label=eco.title(c)+" · "+desc
        self.selection.setText(f"第 {self.index//eco.COLS+1} 排 / {self.index%eco.COLS+1} 列　"+label)
        self.remove_btn.setEnabled(bool(c));self.color_btn.setEnabled(eco.is_flower(c) and any(eco.VARIANTS[k][1]==c["item"] for k in self.data["variants"]))
        self.undo_btn.setEnabled(bool(self.undo))
        active=summary["active"]
        self.legend.setText(f"在场 {len(active)} · 苗圃 {len(self.data['stash'])}")
