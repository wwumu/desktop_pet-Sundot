"""Focused gameplay and Qt entry-point checks for the bouquet minigame."""
import os
import tempfile
import unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import Qt,QPoint,QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QPushButton
from bouquet import BouquetWindow,Worktable,LEVELS,new_order,solved,_slot_centers,_solutions


class BouquetModelTest(unittest.TestCase):
    def test_deterministic_orders_and_witness(self):
        for level in LEVELS:
            for seed in (0,1,7,808):
                order=new_order(level,seed)
                self.assertEqual(order,new_order(level,seed))
                self.assertTrue(solved(order,list(order.witness),True))
                self.assertEqual(len(order.witness),order.slots)
                self.assertTrue(any(order.bonus.status(route)!=1 for route in _solutions(order)))

    def test_stock_undo_bonus_and_one_delivery(self):
        order=new_order("tutorial",0)
        work=Worktable(order)
        self.assertTrue(work.place(0,"daisy"))
        self.assertFalse(work.place(1,"daisy"))
        self.assertTrue(work.undo())
        self.assertEqual(work.left("daisy"),1)
        self.assertFalse(work.can_send())
        for i,fid in enumerate(order.witness):
            self.assertTrue(work.place(i,fid))
        self.assertEqual(work.deliver()["tier"],3)
        self.assertIsNone(work.deliver())
        self.assertFalse(work.place(0,"poppy"))
        basic=Worktable(order)
        for i,fid in enumerate(("poppy","daisy","sunflower")):
            self.assertTrue(basic.place(i,fid))
        self.assertEqual(basic.deliver()["tier"],1)
        guided=Worktable(order)
        self.assertIsNotNone(guided.hint())
        for i,fid in enumerate(order.witness):
            guided.place(i,fid)
        self.assertEqual(guided.deliver()["tier"],2)


class BouquetWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_compact_scroll_keeps_canvas_and_delivery_reachable(self):
        reports=[]
        w=BouquetWindow(reports.append)
        w._load(new_order("hard",7))
        w.resize(540,495)
        w.show()
        self.app.processEvents()
        self.assertLessEqual(w.height(),500)
        self.assertGreater(w._scroll.verticalScrollBar().maximum(),0)
        self.assertGreaterEqual(w.canvas.height(),w.canvas.minimumHeight())
        for index,fid in enumerate(w.work.order.witness):
            btn=w._flower_buttons[fid]
            w._scroll.ensureWidgetVisible(btn)
            QTest.mouseClick(btn,Qt.MouseButton.LeftButton)
            w._scroll.ensureWidgetVisible(w.canvas)
            ox,oy,scale=w.canvas._geometry()
            x,y=_slot_centers(w.work.order.slots)[index]
            QTest.mouseClick(w.canvas,Qt.MouseButton.LeftButton,pos=QPoint(round(ox+x*scale),round(oy+y*scale)))
        self.assertTrue(w._send.isEnabled())
        w._scroll.ensureWidgetVisible(w._send)
        self.app.processEvents()
        viewport=w._scroll.viewport()
        upper=w._send.mapTo(viewport,QPoint(0,0))
        lower=w._send.mapTo(viewport,w._send.rect().bottomRight())
        self.assertTrue(viewport.rect().contains(upper))
        self.assertTrue(viewport.rect().contains(lower))
        QTest.mouseClick(w._send,Qt.MouseButton.LeftButton)
        self.assertEqual(len(reports),1)
        self.assertTrue(reports[0]["perfect"])
        w.close()

    def test_select_insert_remove_deliver_reopen(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent,prefix=".bouquet-test-") as d:
            path=Path(d)/"history.json"
            reports=[]
            w=BouquetWindow(reports.append,history_path=path)
            w.show()
            self.app.processEvents()
            QTest.mouseClick(w._level_buttons["hard"],Qt.MouseButton.LeftButton)
            self.assertEqual(w.work.order.slots,6)
            self.assertEqual(len(w._rule_widgets),5)
            QTest.mouseClick(w._level_buttons["tutorial"],Qt.MouseButton.LeftButton)
            self.assertEqual(w.work.order.slots,3)
            def click_slot(index,button=Qt.MouseButton.LeftButton):
                ox,oy,s=w.canvas._geometry()
                x,y=_slot_centers(w.work.order.slots)[index]
                QTest.mouseClick(w.canvas,button,pos=QPoint(round(ox+x*s),round(oy+y*s)))
            self.assertFalse(w._send.isEnabled())
            QTest.mouseClick(w._flower_buttons["sunflower"],Qt.MouseButton.LeftButton)
            click_slot(0)
            self.assertEqual(w.work.values[0],"sunflower")
            click_slot(0,Qt.MouseButton.RightButton)
            self.assertIsNone(w.work.values[0])
            self.assertEqual(w.work.left("sunflower"),2)
            for i,fid in enumerate(w.work.order.witness):
                QTest.mouseClick(w._flower_buttons[fid],Qt.MouseButton.LeftButton)
                click_slot(i)
            self.assertTrue(w._send.isEnabled())
            QTest.mouseClick(w._send,Qt.MouseButton.LeftButton)
            self.assertEqual(len(reports),1)
            self.assertTrue(reports[0]["perfect"])
            self.assertFalse(w._send.isEnabled())
            self.assertFalse(w.grab().isNull())
            key=reports[0]["challenge_id"]
            w.close()
            later=BouquetWindow(reports.append,history_path=path)
            self.assertIn(key,later._album)
            self.assertEqual(later._album[key]["flowers"],reports[0]["flowers"])
            later.show()
            later._pick("easy")
            replayed=[]
            def revisit_saved():
                for d in later.findChildren(QDialog):
                    if d.objectName()=="bouquetAlbum":
                        button=next((b for b in d.findChildren(QPushButton) if b.text()=="再读这封信"),None)
                        if button:
                            replayed.append(True)
                            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
                        else:
                            d.reject()
            QTimer.singleShot(15,revisit_saved)
            QTest.mouseClick(later._album_button,Qt.MouseButton.LeftButton)
            self.assertEqual(replayed,[True])
            self.assertEqual(later.work.order.challenge_id,key)
            self.assertTrue(all(v is None for v in later.work.values))
            later.close()
            path.write_text("{bad",encoding="utf-8")
            fresh=BouquetWindow(reports.append,history_path=path)
            self.assertEqual(fresh._album,{})
            self.assertEqual(fresh.work.order.level,"tutorial")
            fresh.close()


if __name__=="__main__":
    unittest.main()

