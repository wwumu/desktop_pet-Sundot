"""Illustrated garden stage and collectible scrapbook photographs.

The stage uses actual state as the source of truth. The backdrop contains no
interactive props: all plants, decorations and characters are independent layers.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QBitmap, QColor, QFont, QFontMetrics, QLinearGradient,
                          QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                          QRegion)
from PySide6.QtWidgets import QAbstractButton, QPushButton, QWidget, QSizePolicy

from garden_environment import GardenEnvironment, indoor_backdrop, paint_indoor_atmosphere

AA = QPainter.RenderHint.Antialiasing
SMOOTH = QPainter.RenderHint.SmoothPixmapTransform
C = QColor
ROOT = Path(__file__).resolve().parent / "assets"
POT_X = (.13, .325, .52, .70)
# Actual illustrated shelf lies at y .44; floor starts at .74.
DECOR_X = ((.11, .31, .51), (.21, .41, .61))
DECOR_Y = (.81, .925)
COMBOS = {"book_lamp": ("book", "lamp"), "bed_ball": ("bed", "ball"),
          "wind_stone": ("bells", "stone"), "watering": ("kettle", "book"),
          "sun_seat": ("bench",)}
INK = "#5a4736"
GOLD = "#c58f49"
LEAF = "#819268"

def pixmap(path: Path, trim: bool = False) -> QPixmap:
    pm = QPixmap(str(path)) if path.is_file() else QPixmap()
    if trim and not pm.isNull():
        im = pm.toImage()
        if im.hasAlphaChannel():
            mask = QBitmap.fromImage(im.createAlphaMask(Qt.ImageConversionFlag.ThresholdDither))
            r = QRegion(mask).boundingRect()
            if not r.isEmpty():
                pm = pm.copy(r)
    return pm

def box(p, rect, fill, stroke=None, radius=7):
    p.setPen(QPen(C(stroke), 1.0) if stroke else Qt.PenStyle.NoPen)
    p.setBrush(C(fill))
    p.drawRoundedRect(rect, radius, radius)

def line(p, x0, y0, x1, y1, color, width=1):
    p.setPen(QPen(C(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

def ellipse(p, rect, fill):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(C(fill))
    p.drawEllipse(rect)

def text(p, rect, value, px=12, color=INK, bold=False):
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(int(px))
    font.setBold(bold)
    p.setFont(font)
    p.setPen(C(color))
    value = QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, max(1, int(rect.width())))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, value)

def fitted(p, pm, rect, align_floor=True):
    if pm.isNull():
        return False
    s = min(rect.width()/pm.width(), rect.height()/pm.height())
    w, h = pm.width()*s, pm.height()*s
    target = QRectF(rect.center().x()-w/2,
                    rect.bottom()-h if align_floor else rect.center().y()-h/2, w, h)
    p.drawPixmap(target, pm, QRectF(pm.rect()))
    return True

def shadow(p, x, y, w, h, strength=46):
    g = QRadialGradient(QPointF(x, y), 1.)
    g.setColorAt(0., QColor(92, 69, 42, strength))
    g.setColorAt(.65, QColor(92, 69, 42, strength//2))
    g.setColorAt(1., QColor(92, 69, 42, 0))
    p.save()
    p.translate(x, y)
    p.scale(w, h)
    p.setPen(Qt.PenStyle.NoPen)
    g = QRadialGradient(QPointF(0,0), 1.0)
    g.setColorAt(0., QColor(92,69,42,strength))
    g.setColorAt(1., QColor(92,69,42,0))
    p.setBrush(g)
    p.drawEllipse(QRectF(-1,-1,2,2))
    p.restore()

class Art:
    def __init__(self, plant, decor, flowers, props):
        self.assets = ROOT
        self.plant_draw, self.decor_draw = plant, decor
        self.flowers, self.props = flowers, props
        self._cache = {}
        self.backdrop = pixmap(ROOT / "garden_scene.png")
        self.meadow = pixmap(ROOT / "ecology" / "backdrop.png")
        self.wind_scene = pixmap(ROOT / "catch_scene.png")
        self.seed_icon = pixmap(ROOT / "life" / "seed.png",True)
        self.cookie_icon = pixmap(ROOT / "life" / "cookie.png",True)
        atlas = pixmap(ROOT / "spritesheet-extended.png")
        self.stand = atlas.copy(6*192+45, 0, 102, 208) if not atlas.isNull() else QPixmap()
        self.seated = {"sit": pixmap(ROOT/"sitting.png", True)}
        for pose, name in (("sleep","sit_sleep"),("eat","sit_eat"),
                           ("happy","sit_happy"),("curious","sit_curious")):
            pm = pixmap(ROOT/"pet"/(name+".png"), True)
            self.seated[pose] = pm if not pm.isNull() else self.seated["sit"]
        for pose, fallback in (("life_read","curious"),("life_garden","curious"),("life_shop","happy"),("life_hungry","curious")):
            pm=pixmap(ROOT/"pet"/(pose+".png"),True)
            self.seated[pose]=pm if not pm.isNull() else self.seated[fallback]

    def get(self, name):
        if name not in self._cache:
            self._cache[name] = pixmap(ROOT/"garden"/(name+".png"), False)
        return self._cache[name]

    def plant(self, p, kind, stage, rect):
        key = kind if kind and stage >= 3 else "pot_bud" if stage == 2 else "pot_sprout" if stage == 1 else "pot_empty"
        pm = self.get(key)
        shadow(p, rect.center().x(), rect.bottom()-1, rect.width()*.36, 4.2)
        if fitted(p, pm, rect):
            if stage==0 and kind:
                side=min(rect.width(),rect.height())
                y=rect.bottom()-side*.37
                x=rect.center().x()
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(C("#f6df9a"))
                p.drawEllipse(QPointF(x-2.5,y),1.7,1.2)
                p.drawEllipse(QPointF(x+2.5,y+1.5),1.5,1.1)
            return
        factor = min(rect.width()/70., rect.height()/59.)
        p.save()
        p.translate(rect.center().x()-35*factor, rect.bottom()-59*factor)
        p.scale(factor, factor)
        self.plant_draw(p, kind, stage)
        p.restore()

    def decor(self, p, kind, rect):
        if not kind or kind not in self.props:
            return
        shadow(p, rect.center().x(), rect.bottom()-1, rect.width()*.37, 4.6)
        if fitted(p, self.get(kind), rect):
            return
        factor = min(rect.width()/48.,rect.height()/43.)
        p.save()
        p.translate(rect.center().x()-24*factor, rect.bottom()-43*factor)
        p.scale(factor, factor)
        self.decor_draw(p, kind)
        p.restore()

    def pose(self, p, pose, rect):
        pm = self.seated.get(pose, self.seated["sit"])
        if pose == "stand" or pm.isNull():
            pm = self.stand
        shadow(p, rect.center().x(), rect.bottom()-1, rect.width()*.33, 5.5)
        fitted(p, pm, rect)

    def background(self, p, rect):
        if not self.backdrop.isNull():
            p.drawPixmap(rect, self.backdrop, QRectF(self.backdrop.rect()))
            return
        # Self-contained fallback, still a spatial stage rather than a form.
        p.save()
        p.translate(rect.topLeft())
        p.scale(rect.width()/800., rect.height()/400.)
        g=QLinearGradient(0,0,0,400)
        g.setColorAt(0,C("#f2e9ca")); g.setColorAt(.5,C("#f7eac8")); g.setColorAt(1,C("#d9c49b"))
        p.fillRect(QRectF(0,0,800,400),g)
        box(p,QRectF(20,8,760,120),"#faefcf","#ccba97",13.)
        for x in range(32,779,93):
            line(p,x,13,x,124,"#dfcba3",3.)
        line(p,24,64,776,64,"#d8c49a",3.)
        for y in range(196,401,49):
            line(p,0,y,800,y,"#cbb48d",1.4)
        for x in range(-80,881,132):
            line(p,x,176,x+35,400,"#c4ad84",1.)
        box(p,QRectF(24,160,605,10),"#b99b69","#b99b69",2.)
        box(p,QRectF(32,151,588,11),"#eed0a1","#ba9b6c",3.)
        line(p,32,152,620,152,"#fff2ca",1.8)
        box(p,QRectF(44,170,8,227),"#c9ac79",None,1.)
        box(p,QRectF(599,170,8,227),"#c9ac79",None,1.)
        p.save()
        p.setOpacity(.14)
        sun=QPainterPath(QPointF(0,0));sun.lineTo(245,0);sun.lineTo(786,400);sun.lineTo(510,400);sun.closeSubpath()
        p.fillPath(sun,C("#fffbd7"))
        p.restore()
        p.restore()

class _StageTile(QAbstractButton):
    def __init__(self, stage, kind, index):
        super().__init__(stage)
        self.stage, self.kind, self.index = stage, kind, index
        self.info = None
        self.selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def update_info(self, info, selected=False):
        self.info, self.selected = info, selected
        self.setAccessibleName(self.title())
        self.setToolTip(self.title() + (" · 点击选中" if self.kind=="pot" else " · 点击更换摆件"))
        self.update()

    def title(self):
        if self.kind=="pot":
            return (self.info.get("name") or self.stage.art.flowers[self.info["kind"]][0]) if self.info else f"{self.index+1} 号空盆"
        return self.stage.art.props[self.info][0] if self.info else f"摆件位 {self.index+1}"

    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(AA); p.setRenderHint(SMOOTH)
        w,h=self.width(),self.height()
        active=self.selected or self.hasFocus() or self.underMouse()
        highlight=self.kind=="decor" and self.info in self.stage.highlight
        base=QRectF(3,2,w-6,max(4,h-19))
        if active or highlight:
            glow=QColor("#fdf9ce");glow.setAlpha(125 if highlight else 104)
            ellipse(p,QRectF(4,h-31,w-8,26),glow.name(QColor.NameFormat.HexArgb))
            ring=QPen(C("#bd9854" if highlight else LEAF),1.4)
            p.setPen(ring);p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(5,h-30,w-10,24))
        if self.kind=="pot":
            pp=self.info
            self.stage.art.plant(p,pp["kind"] if pp else None,pp["stage"] if pp else -1,base)
        elif self.info:
            self.stage.art.decor(p,self.info,base)
        else:
            p.setBrush(C("#b7b78d") if active else C("#ecd9b0"))
            p.setPen(QPen(C("#a69b77"),1.0,Qt.PenStyle.DashLine))
            p.drawEllipse(QRectF(w*.14,h*.47,w*.72,h*.26))
            m=QColor("#796e54")
            p.setPen(QPen(m,1.6,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(w*.5-4,h*.60),QPointF(w*.5+4,h*.60))
            p.drawLine(QPointF(w*.5,h*.60-4),QPointF(w*.5,h*.60+4))
        # Small, compact physical name tags; no heavy UI-card overlay.
        label=self.title()
        if self.kind=="decor" and not self.info:
            label=f"空位 {self.index+1}"
        box(p,QRectF(3,h-17,w-6,16),"#fff7e3" if active else "#ecdfc2",
            "#88956c" if active else None,6)
        text(p,QRectF(5,h-17,w-10,16),label,10,INK,self.selected)

class GardenScene(QWidget):
    def __init__(self, art, on_pot, on_decor, on_visit):
        super().__init__()
        self.art = art
        self.highlight = ()
        self.pose = "sit"
        self.flash = 0
        self.scene_name = ""
        self._visitor = ""
        self._visitor_pic = QPixmap()
        self.pots=[_StageTile(self,"pot",i) for i in range(4)]
        self.decor=[_StageTile(self,"decor",i) for i in range(6)]
        for i,b in enumerate(self.pots):
            b.clicked.connect(lambda checked=False, i=i: on_pot(i))
        for i,b in enumerate(self.decor):
            b.clicked.connect(lambda checked=False, i=i,b=b: on_decor(i,b))
        self.pet = QPushButton(self)
        self.pet.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pet.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.pet.setText("")
        self.pet.setAccessibleName("请 Sundot 来庭院玩")
        self.pet.setToolTip("点击 Sundot · 让她来玩")
        self.pet.clicked.connect(on_visit)
        # Transparent button with focus outline drawn by parent.
        self.pet.setStyleSheet("QAbstractButton{background:transparent;border:0;}QAbstractButton:focus{border:1px dashed #b7884c;border-radius:10px;}")
        self.setMinimumHeight(257)
        policy=QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._timer=QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._settle)
        self._environment = GardenEnvironment()
        self._environment_cache = {}
        self._environment_timer = QTimer(self)
        self._environment_timer.setInterval(145)
        self._environment_timer.timeout.connect(self.update)

    def set_environment(self, env):
        if env == self._environment:
            return
        self._environment = env
        self._sync_environment_timer()
        self.update()

    def _sync_environment_timer(self):
        if self.isVisible() and self._environment.indoor_moving:
            if not self._environment_timer.isActive():
                self._environment_timer.start()
        else:
            self._environment_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_environment_timer()

    def sizeHint(self):
        return QSize(530,299)

    def heightForWidth(self,w):
        return round(w*9/16)

    def _scene_rect(self):
        # Always display the original 16:9 artwork uncropped, with coordinate
        # mapping shared by painting and interactive overlays.
        w=min(float(self.width()),float(self.height())*16/9)
        h=w*9/16
        return QRectF((self.width()-w)*.5,(self.height()-h)*.5,w,h)

    def resizeEvent(self,event):
        r=self._scene_rect(); ox,oy,w,h=r.x(),r.y(),r.width(),r.height()
        for i,b in enumerate(self.pots):
            bw=round(w*.17);bh=round(h*.32)
            b.setGeometry(round(ox+w*POT_X[i]-bw/2),round(oy+h*.45-bh+18),bw,bh)
        for i,b in enumerate(self.decor):
            row=i//3
            bw=round(w*(.14 if row==0 else .16));bh=round(h*(.21 if row==0 else .22))
            b.setGeometry(round(ox+w*DECOR_X[row][i%3]-bw/2),round(oy+h*DECOR_Y[row]-bh+16),bw,bh)
        self.pet.setGeometry(round(ox+w*.73),round(oy+h*.44),round(w*.23),round(h*.51))
        super().resizeEvent(event)

    def sync(self, pots, decor, selected):
        for i,b in enumerate(self.pots): b.update_info(pots[i], i==selected)
        for i,b in enumerate(self.decor): b.update_info(decor[i])

    def set_ecology(self, summary):
        active=summary.get("active",[]) if isinstance(summary,dict) else []
        visitor=active[0] if isinstance(active,list) and active else ""
        if visitor!=self._visitor:
            self._visitor=visitor
            self._visitor_pic=pixmap(ROOT/"ecology"/(visitor+".png"),True) if visitor else QPixmap()
            self.update()

    def play(self, animation, scene_key="", title=""):
        self.pose = {"pat":"happy","happy":"happy","wave":"happy","jump":"happy","pleased":"happy",
                     "sleep":"sleep","eat":"eat","feed":"eat","curious":"curious","look":"curious"}.get(animation,"sit")
        self.pose={"book_lamp":"life_read","watering":"life_garden","bed_ball":"sleep",
                   "sun_seat":"sit","wind_stone":"happy"}.get(scene_key,self.pose)
        self.highlight=COMBOS.get(scene_key,())
        self.scene_name=title
        for b in self.decor: b.update()
        self._timer.start(3200)
        self.update()

    def _settle(self):
        self.pose="sit"; self.highlight=(); self.scene_name=""
        for b in self.decor: b.update()
        self.update()

    def hideEvent(self,event):
        self._timer.stop()
        self._environment_timer.stop()
        self._settle()
        super().hideEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(AA);p.setRenderHint(SMOOTH)
        r=self._scene_rect().adjusted(.5,.5,-.5,-.5)
        clip=QPainterPath();clip.addRoundedRect(r,12,12)
        p.setClipPath(clip)
        backdrop,variant=indoor_backdrop(ROOT,self._environment,self._environment_cache)
        if backdrop is None:
            self.art.background(p,r)
        else:
            p.drawPixmap(r,backdrop,QRectF(backdrop.rect()))
        paint_indoor_atmosphere(p,r,self._environment,variant,time.monotonic())
        w,h=r.width(),r.height()
        ox,oy=r.x(),r.y()
        if self._environment.follow and self._environment.part in ("evening","night"):
            # Glow belongs to an actually placed lamp; no new furniture or reward.
            for tile in self.decor:
                if tile.info=="lamp":
                    pos=tile.geometry().center()
                    center=QPointF(pos.x(),pos.y()-tile.height()*.17)
                    glow=QRadialGradient(center,max(24,tile.width()*.8))
                    glow.setColorAt(0.,QColor(255,223,139,102))
                    glow.setColorAt(.55,QColor(255,220,133,34))
                    glow.setColorAt(1.,QColor(255,220,133,0))
                    p.setBrush(glow);p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(center,tile.width()*.8,tile.width()*.8)
        self.art.pose(p,self.pose,QRectF(ox+w*.73,oy+h*.43,w*.25,h*.52))
        if self._visitor:
            flying=self._visitor in ("bee","butterfly","sparrow","moth")
            vr=QRectF(ox+w*(.82 if flying else .69),oy+h*(.14 if flying else .71),w*.10,h*.13)
            if not fitted(p,self._visitor_pic,vr):
                cx,cy=vr.center().x(),vr.center().y()
                if flying:
                    ellipse(p,QRectF(cx-8,cy-5,8,10),"#e1c178")
                    ellipse(p,QRectF(cx,cy-5,8,10),"#e1c178")
                    ellipse(p,QRectF(cx-1.5,cy-5,3,10),"#966e42")
                else:
                    ellipse(p,QRectF(cx-5,cy-5,10,10),"#b08a64")
                    ellipse(p,QRectF(cx-3,cy-3,2,2),"#735a40")
                    ellipse(p,QRectF(cx+2,cy-3,2,2),"#735a40")
        if self.scene_name:
            tag=QRectF(ox+w*.69,oy+h*.355,w*.30,22.)
            box(p,tag,"#fff8e1","#cfb584",8)
            text(p,tag,self.scene_name,11,"#7c5e35",True)
            for k in range(3):
                x=ox+w*(.76+k*.08);y=oy+h*(.45-(k%2)*.035)
                line(p,x-3,y,x+3,y,"#f8df96",1.5)
                line(p,x,y-3,x,y+3,"#f8df96",1.5)
        p.setClipping(False)
        p.setPen(QPen(C("#c5ae81"),1.))
        p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(r,12,12)

class MemoryArt(QAbstractButton):
    def __init__(self, art, key, image_path, found, parent=None):
        super().__init__(parent)
        self.art,self.key,self.found=art,key,found
        self.image=pixmap(ROOT/image_path) if found else QPixmap()
        self.setMinimumHeight(105)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.setFixedHeight(125)
        if found:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setAccessibleName("打开这张照片")
            self.setToolTip("点击放大照片")
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setEnabled(False)

    def _mini(self,p):
        # 240 by 120 composition: each memory differs visibly even when the
        # generated photo is not shipped. Reuse the same physical things.
        key=self.key; art=self.art
        if key.startswith("trail") or key=="path_perfect":
            if not art.meadow.isNull():
                p.drawPixmap(QRectF(0,0,240,120),art.meadow,QRectF(art.meadow.rect()))
                p.fillRect(QRectF(0,0,240,120),QColor(241,235,199,70))
            else:
                p.fillRect(QRectF(0,0,240,120),C("#dbe4bf"))
            # A winding petal path through the miniature field. A photograph
            # style memory, not a copied training-level board screenshot.
            nodes=[(18,92),(60,92),(60,55),(108,55),(108,32),(160,32),(160,74),(213,74)] if key!="path_perfect" else [(22,92),(22,62),(67,62),(67,35),(112,35),(112,68),(172,68),(172,28),(211,28)]
            for i,(x,y) in enumerate(nodes):
                shadow(p,x,y+4,15,5,60)
                ellipse(p,QRectF(x-12,y-8,24,14),"#d4c09a")
                ellipse(p,QRectF(x-11,y-9,22,12),"#f2dec1")
                if i%2==0:
                    if not fitted(p,art.seed_icon,QRectF(x-5,y-13,10,12)):
                        ellipse(p,QRectF(x-3,y-4,6,8),"#c08c45")
            art.plant(p,"sunflower",3,QRectF(180,27,59,76))
            art.pose(p,"stand",QRectF(50,40,42,75))
            if key=="path_perfect":
                ellipse(p,QRectF(192,6,28,28),"#e4bd69")
                ellipse(p,QRectF(195,9,22,22),"#f4dfa0")
                text(p,QRectF(195,10,22,20),"全",12,"#a57433",True)
            elif key=="trail_collection":
                for i in range(6): 
                    ellipse(p,QRectF(7+i*18,7,15,15),"#e4c58e")
                    text(p,QRectF(7+i*18,7,15,15),str(i+1),10,"#91663d",True)
        elif key.startswith("wind"):
            g=QLinearGradient(0,0,0,120)
            g.setColorAt(0,C("#ecdfac"));g.setColorAt(1,C("#d4e3b4"))
            if not art.wind_scene.isNull():
                p.drawPixmap(QRectF(0,0,240,120),art.wind_scene,QRectF(art.wind_scene.rect()))
            else:
                p.fillRect(QRectF(0,0,240,120),g)
                ellipse(p,QRectF(178,9,33,33),"#f6cf88")
                ellipse(p,QRectF(-40,88,190,60),"#b9ce93")
                ellipse(p,QRectF(92,99,176,42),"#9fb981")
            for i in range(8 if key in ("wind_combo","wind_gold") else 4):
                x=22+((i*43)%190); y=12+(i*17)%65
                ellipse(p,QRectF(x,y,8,13),"#dbab47" if key=="wind_gold" or i%3==0 else "#ba8d46")
                line(p,x+5,y+1,x+3,y+8,"#fff2d0",1.)
                if key=="wind_gold" and i%2==0:
                    line(p,x-2,y-3,x+2,y-3,"#fff2bd",.9)
                    line(p,x,y-5,x,y-1,"#fff2bd",.9)
            art.pose(p,"happy",QRectF(85,38,69,79))
            box(p,QRectF(92,92,52,22),"#d4af6f","#a87e50",7)
            for i in range(4): line(p,98+i*11,96,101+i*11,110,"#ead1a0",1.)
            if key=="wind_clean":
                ellipse(p,QRectF(201,7,28,26),"#dce5ae")
                text(p,QRectF(201,7,28,26),"✓",16,"#5b7951",True)
        elif key.startswith("bouquet"):
            # A physical wrapping desk, each collection photo shows a
            # distinct finished bouquet/order composition.
            art.background(p,QRectF(0,0,240,120))
            box(p,QRectF(13,62,128,47),"#e9cf9e","#b69a6e",6)
            kinds=("sunflower","daisy","violet") if key=="bouquet_master" else ("sunflower","poppy") if key=="bouquet_letters" else ("sunflower","moonflower","bluebell","daisy") if key=="bouquet_collection" else ("sunflower",)
            for i,k in enumerate(kinds):
                art.plant(p,k,3,QRectF(17+i*26,9,43,58))
            # Paper-wrapped bunch and its little ribbon, not a numeric trophy.
            wrap=QPainterPath(QPointF(58,83));wrap.lineTo(109,83);wrap.lineTo(90,104);wrap.closeSubpath()
            p.setPen(QPen(C("#c9aa77"),1));p.setBrush(C("#fff5d5"));p.drawPath(wrap)
            line(p,83,98,97,95,"#cc8e83",2.5)
            art.pose(p,"life_shop",QRectF(151,30,76,87))
        elif key.startswith("life_"):
            art.background(p,QRectF(0,0,240,120))
            if key=="life_snack":
                box(p,QRectF(29,64,83,40),"#e6ca9b","#b69a6e",6)
                fitted(p,art.cookie_icon,QRectF(43,72,32,25))
                fitted(p,art.cookie_icon,QRectF(71,64,27,26))
                art.pose(p,"eat",QRectF(150,24,77,91))
            elif key=="life_garden":
                art.plant(p,"daisy",3,QRectF(20,0,51,54))
                art.plant(p,"sunflower",3,QRectF(73,0,51,54))
                art.decor(p,"kettle",QRectF(56,70,55,44))
                art.pose(p,"life_garden",QRectF(148,25,75,90))
            else:
                art.plant(p,"poppy",3,QRectF(17,0,47,56))
                art.plant(p,"sunflower",3,QRectF(67,0,47,56))
                art.decor(p,"bench",QRectF(19,66,80,49))
                art.pose(p,"life_shop",QRectF(151,25,75,90))
        else:
            art.background(p,QRectF(0,0,240,120))
            if key in ("first_bloom","three_blooms"):
                for i,k in enumerate(("sunflower","daisy","violet") if key=="three_blooms" else ("sunflower",)):
                    art.plant(p,k,3,QRectF(20+39*i,5,52,57))
                art.pose(p,"happy",QRectF(148,33,65,80))
            else:
                combo={"book_lamp":("book","lamp"),"bed_ball":("bed","ball"),"sun_seat":("bench","kettle")}.get(key,("bench","flower"))
                for j,obj in enumerate(combo): art.decor(p,obj,QRectF(10+j*52,58,70,57))
                art.pose(p,"sleep" if key=="bed_ball" else "life_read" if key=="book_lamp" else "sit",QRectF(152,30,71,85))
                if key=="book_lamp":
                    ellipse(p,QRectF(58,50,74,57),QColor(252,213,111,55).name(QColor.NameFormat.HexArgb))

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(AA);p.setRenderHint(SMOOTH)
        r=QRectF(self.rect()).adjusted(2,2,-2,-2)
        clip=QPainterPath();clip.addRoundedRect(r,8,8);p.setClipPath(clip)
        if not self.found:
            p.fillRect(r,C("#ebe3cb"))
            # Unexposed photo rather than spoiling unreached memories.
            p.save();p.translate(r.topLeft());p.scale(r.width()/240.,r.height()/120.)
            box(p,QRectF(69,15,102,91),"#e2d5b7","#c9baa1",4)
            box(p,QRectF(81,23,78,56),"#d5c7a5",None,4)
            ellipse(p,QRectF(109,39,22,22),"#ecddbc")
            text(p,QRectF(69,77,102,25),"尚未显影",11,"#8d7b5e",True)
            p.restore()
        elif not self.image.isNull():
            # Crop to camera aspect, never visually distort artwork.
            sw,sh=self.image.width(),self.image.height()
            aspect=r.width()/max(1,r.height())
            if sw/sh>aspect: sr=QRectF((sw-sh*aspect)/2,0,sh*aspect,sh)
            else: sr=QRectF(0,(sh-sw/aspect)/2,sw,sw/aspect)
            p.drawPixmap(r,self.image,sr)
        else:
            p.save();p.translate(r.topLeft());p.scale(r.width()/240.,r.height()/120.)
            self._mini(p);p.restore()
        p.setClipping(False)
        p.setPen(QPen(C("#c8b68f"),1.));p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r,8,8)
