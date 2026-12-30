"""Actual shop catalog, rendered new artwork and portable persistence."""
from __future__ import annotations
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import copy
import unittest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication,QMenu
from PySide6.QtTest import QTest
from state import GameState,LIFE_WEARABLES,LIFE_DECOR_PRICES,DECOR
import test_life as state_fixture
import test_social_integration as qt_fixture

class ShopRules(unittest.TestCase):
    def setUp(self):
        self.fx=state_fixture.LifeRules();self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.s=self.fx.state

    def test_prices_ownership_placement_reload_no_unlock_or_rewards(self):
        s=self.s
        s.life["coins"]=7
        self.assertFalse(s.buy_wearable("star_clip")["ok"])
        self.assertFalse(s.buy_decor("soft_cushion")["ok"])
        self.assertEqual(s.life["coins"],7)
        self.assertFalse(s.equip_wearable("daisy_bow")["ok"])
        s.place_decor(0,"tea_table")
        self.assertIsNone(s.slots[0])
        s.life["coins"]=40
        protected={key:copy.deepcopy(s.data[key]) for key in ("badges","seeds","blooms","journal","ecology")}
        for key,price in (("star_clip",9),("daisy_bow",11)):
            before=s.life["coins"]
            self.assertEqual(LIFE_WEARABLES[key][1],price)
            self.assertTrue(s.buy_wearable(key)["ok"])
            self.assertEqual(s.life["coins"],before-price)
            self.assertEqual(s.life["equipped"],key)
            self.assertFalse(s.buy_wearable(key)["ok"])
            self.assertEqual(s.life["coins"],before-price)
        for key,price in (("soft_cushion",8),("tea_table",10)):
            before=s.life["coins"]
            self.assertEqual(LIFE_DECOR_PRICES[key],price)
            self.assertTrue(s.buy_decor(key)["ok"])
            self.assertEqual(s.life["coins"],before-price)
            self.assertFalse(s.buy_decor(key)["ok"])
            self.assertEqual(s.life["coins"],before-price)
        self.assertEqual(s.life["coins"],2)
        self.assertTrue(s.equip_wearable("star_clip")["ok"])
        s.place_decor(0,"soft_cushion");s.place_decor(1,"tea_table")
        s.place_decor(3,"soft_cushion")
        self.assertIsNone(s.slots[0])
        self.assertEqual(s.slots[1],"tea_table")
        s.place_decor(1,None)
        self.assertIn("tea_table",s.data["decor"])
        s.place_decor(2,"tea_table")
        self.assertEqual(s.life["coins"],2)
        self.assertFalse(s.buy_decor("bells")["ok"])
        self.assertFalse(s.buy_decor("stone")["ok"])
        for key,value in protected.items():
            self.assertEqual(s.data[key],value)
        restored=GameState(self.fx.path)
        self.assertEqual(restored.life["coins"],2)
        self.assertEqual(restored.life["equipped"],"star_clip")
        self.assertIn("daisy_bow",restored.life["owned"])
        self.assertEqual(restored.slots[3],"soft_cushion")
        self.assertEqual(restored.slots[2],"tea_table")
        self.assertTrue(restored.equip_wearable(None)["ok"])
        self.assertIsNone(GameState(self.fx.path).life["equipped"])

class ShopQt(unittest.TestCase):
    def setUp(self):
        self.fx=qt_fixture.SocialIntegration()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.s,self.p,self.app=self.fx.state,self.fx.pet,self.fx.app
        self.fx.rest()
    def capture(self):
        p=self.p
        p._bubble.dismiss()
        self.fx.drain()
        p._rest="sitting";p._glance=None;p._offset=0.
        p._spark_timer.stop();p._spark_started=0.;p._spark_kind=""
        p._return_to_rest();p.repaint()
        im=p.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        self.assertFalse(im.isNull())
        return im.size(),bytes(im.bits())
    def test_actual_shop_buttons_wearable_pixels_and_garden_menu_render(self):
        s,p,app=self.s,self.p,self.app
        s.life["coins"]=40;app.sync_pet_life()
        for name in ("star_clip","daisy_bow"):
            pm=p._art.life_icons.get(name)
            self.assertTrue(pm and not pm.isNull(),name)
            self.assertTrue(pm.toImage().hasAlphaChannel())
        base=self.capture()
        app.open_life_tab(2)
        panel=app.panels["life"]
        scroll=panel.tabs.currentWidget()
        # Actual UI buys and equips both using player-visible buttons.
        captured=[]
        for key,price in (("star_clip",9),("daisy_bow",11)):
            choose=panel.wear_rows[key][1]
            self.assertTrue(choose.isEnabled(),key)
            scroll.ensureWidgetVisible(choose);self.fx.qt.processEvents()
            before=s.life["coins"]
            QTest.mouseClick(choose,Qt.MouseButton.LeftButton)
            self.assertEqual(s.life["coins"],before-price)
            self.assertEqual(s.life["equipped"],key)
            self.assertEqual(p._life_wearable,key)
            self.assertFalse(choose.isEnabled())
            product=self.capture()
            self.assertEqual(product[0],base[0])
            self.assertNotEqual(product[1],base[1],key+" not rendered")
            captured.append(product)
        self.assertNotEqual(captured[0][1],captured[1][1])
        scroll.ensureWidgetVisible(panel.remove_wearable)
        QTest.mouseClick(panel.remove_wearable,Qt.MouseButton.LeftButton)
        self.assertIsNone(s.life["equipped"])
        self.assertEqual(self.capture(),base)
        # Both genuinely authored decor images are present, purchased once.
        for key,price in (("soft_cushion",8),("tea_table",10)):
            buy=panel.decor_rows[key][1]
            scroll.ensureWidgetVisible(buy);self.fx.qt.processEvents()
            self.assertTrue(buy.isEnabled(),key)
            before=s.life["coins"]
            QTest.mouseClick(buy,Qt.MouseButton.LeftButton)
            self.assertEqual(s.life["coins"],before-price)
            self.assertIn(key,s.data["decor"])
            self.assertFalse(buy.isEnabled())
        self.assertEqual(s.life["coins"],2)
        panel.close()
        app.open_panel("garden")
        garden=app.panels["garden"]
        for key in ("soft_cushion","tea_table"):
            art=garden._art.get(key)
            self.assertFalse(art.isNull())
            self.assertTrue(art.toImage().hasAlphaChannel())
        def pix(tile):
            im=tile.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            return bytes(im.bits())
        def choose_tile(index,text):
            selected=[]
            def click_menu():
                popup=QApplication.activePopupWidget()
                if isinstance(popup,QMenu):
                    act=next((a for a in popup.actions() if a.text().startswith(text)),None)
                    if act:
                        act.trigger()
                        selected.append(True)
                    popup.close()
            QTimer.singleShot(0,click_menu)
            QTest.mouseClick(garden.scene.decor[index],Qt.MouseButton.LeftButton)
            self.assertTrue(selected,"garden menu choice "+text)
        tile=garden.scene.decor[0]
        before=pix(tile)
        choose_tile(0,DECOR["soft_cushion"][0])
        self.assertEqual(s.slots[0],"soft_cushion")
        self.assertEqual(tile.info,"soft_cushion")
        self.assertNotEqual(before,pix(tile))
        choose_tile(1,DECOR["tea_table"][0])
        self.assertEqual(s.slots[1],"tea_table")
        self.assertEqual(garden.scene.decor[1].info,"tea_table")
        self.assertEqual(garden.decor_tiles[1].key,"tea_table")
        choose_tile(0,"收起摆件")
        self.assertIsNone(s.slots[0])
        self.assertIn("soft_cushion",s.data["decor"])
        self.assertEqual(s.life["coins"],2)
        choose_tile(2,DECOR["soft_cushion"][0])
        self.assertEqual(s.slots[2],"soft_cushion")
        restored=GameState(s.path)
        self.assertEqual(restored.slots[1],"tea_table")
        self.assertEqual(restored.slots[2],"soft_cushion")
        self.assertEqual(restored.life["coins"],2)
        self.assertIn("star_clip",restored.life["owned"])
        self.assertIn("daisy_bow",restored.life["owned"])

if __name__=="__main__":
    unittest.main()
