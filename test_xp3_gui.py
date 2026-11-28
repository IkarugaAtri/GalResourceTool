import pathlib
import queue
import tempfile
import threading
import unittest
import tkinter as tk
from xp3_gui import App
from test_xp3_tool import archive

class GuiTests(unittest.TestCase):
    def test_window_constructs(self):
        root=tk.Tk()
        try:
            root.withdraw();app=App(root);root.update_idletasks()
            self.assertEqual(app.pattern.get(),'*')
            self.assertTrue(app.recursive.get())
            self.assertGreaterEqual(len(app.actions),5)
            self.assertEqual(str(app.group_box.cget('state')),'readonly')
        finally:root.destroy()
    def test_worker_extract_repeat_and_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);src=base/'game';src.mkdir();pack=src/'voice.xp3'
            archive(pack,compressed=True,chained=True)
            app=App.__new__(App);app.events=queue.Queue();app.stop=threading.Event()
            out=base/'exports'
            app.worker([str(src)],False,'Kisaki*',5,str(out),False)
            self.assertFalse(out.exists())
            app.worker([str(src)],False,'Kisaki*',5,str(out),True)
            self.assertEqual(len(list(out.rglob('Kisaki_1.txt'))),1)
            app.worker([str(src)],False,'Kisaki*',5,str(out),True)
            self.assertEqual(len(list(out.glob('*.json'))),2)
            self.assertEqual(next(out.rglob('Kisaki_1.txt')).read_bytes(),b'test voice payload')
    def test_worker_rejects_source_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);pack=base/'voice.xp3';archive(pack)
            app=App.__new__(App);app.events=queue.Queue();app.stop=threading.Event()
            out=base/'exports'
            app.worker([str(pack)],False,'*',None,str(out),True)
            self.assertFalse(out.exists())
            events=[]
            while not app.events.empty():events.append(app.events.get_nowait())
            self.assertTrue(any(k=='done' and '失败' in v for k,v in events))
if __name__=='__main__':unittest.main()
