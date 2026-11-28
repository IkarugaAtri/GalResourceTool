import pathlib
import tempfile
import threading
import unittest
from unittest import mock
import queue
from test_xp3_tool import archive
import xp3_gui as gui

class CatalogTests(unittest.TestCase):
    def test_group_case_and_numeric_suffix(self):
        self.assertEqual(gui.voice_group('Kisaki_100.ogg'),gui.voice_group('kisaki_2.ogg'))
        self.assertNotEqual(gui.voice_group('Kisaki_1.ogg'),gui.voice_group('Kanata_1.ogg'))
        self.assertEqual(gui.voice_group('voice/Kisaki_100.ogg'),'kisaki')
        self.assertEqual(gui.voice_group('Kisaki_1266a.ogg'),'kisaki')
        self.assertEqual(gui.voice_group('Kisaki_662b.ogg'),'kisaki')
    def test_scan_recursive_and_error_reporting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);sub=root/'sys';sub.mkdir()
            archive(sub/'a.xp3',name='Kisaki_1.ogg')
            archive(sub/'b.xp3',name='Kanata_1.ogg')
            (sub/'broken.xp3').write_bytes(b'invalid')
            catalog,errors=gui.scan_catalog([str(root)],recursive=True)
            self.assertEqual(len(catalog),2)
            self.assertTrue(errors)
    def test_exact_group_filter(self):
        items=[(pathlib.Path('a.xp3'),{'name':'Kisaki_1.ogg'}),
               (pathlib.Path('b.xp3'),{'name':'KisakiOther_1.ogg'}),
               (pathlib.Path('b.xp3'),{'name':'kisaki_2.ogg'})]
        selected=gui.filter_items(items,'kisaki')
        self.assertEqual(len(selected),2)
        self.assertNotIn('KisakiOther_1.ogg',[entry['name'] for _,entry in selected])
    def test_preview_rejects_non_audio_and_input_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);pack=root/'voice.xp3';archive(pack)
            with self.assertRaises(ValueError):
                gui.preview_target(pack,{'name':'program.exe'},[pack],root.parent/'preview')
            with self.assertRaises(ValueError):
                gui.preview_target(pack,{'name':'Kisaki_1.ogg'},[pack],root/'preview')
            with self.assertRaises(ValueError):
                gui.preview_target(pack,{'name':'../escape.ogg'},[pack],root.parent/'preview')
    def test_preview_exports_before_player(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);src=root/'game';src.mkdir();pack=src/'voice.xp3'
            archive(pack,name='Kisaki_1.ogg',payload=b'OggS sample audio')
            items,errors=gui.scan_catalog([str(src)])
            self.assertFalse(errors)
            app=gui.App.__new__(gui.App);app.events=queue.Queue();app.stop=threading.Event()
            original=gui.preview_target
            def target(source,entry,packages):
                return original(source,entry,packages,root/'cache')
            with mock.patch.object(gui,'preview_target',side_effect=target), mock.patch.object(gui.os,'startfile') as player:
                app.preview_worker(items[0],[pack])
                player.assert_called_once()
                output=pathlib.Path(player.call_args.args[0])
                self.assertEqual(output.read_bytes(),b'OggS sample audio')
    def test_cancelled_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);archive(root/'a.xp3',name='Kisaki_1.ogg')
            stop=threading.Event();stop.set()
            catalog,errors=gui.scan_catalog([str(root)],recursive=True,stop=stop)
            self.assertEqual(len(catalog),0)
if __name__=='__main__':unittest.main()
