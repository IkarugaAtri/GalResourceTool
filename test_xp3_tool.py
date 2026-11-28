"""Synthetic CLI regression tests; never touch the installed game."""
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOL = pathlib.Path(__file__).with_name('xp3_tool.py')
SIGNATURE = b'XP3\r\n \n\x1a\x8bg\x01'

def chunk(tag, body):
    return tag + struct.pack('<Q', len(body)) + body

def archive(path, name='Kisaki_1.txt', payload=b'test voice payload', compressed=False, chained=False, protected=False, bad_checksum=False):
    start = 40 if chained else 19
    stored = zlib.compress(payload) if compressed else payload
    info = struct.pack('<IQQH', 0x80000000 if protected else 0, len(payload),len(stored),len(name.encode('utf-16le'))//2) + name.encode('utf-16le')
    segm = struct.pack('<IQQQ', int(compressed), start,len(payload),len(stored))
    checksum = (zlib.adler32(payload) + int(bad_checksum)) & 0xffffffff
    index = chunk(b'File',chunk(b'info',info)+chunk(b'segm',segm)+chunk(b'adlr',struct.pack('<I',checksum)))
    index_pos = start + len(stored)
    header = SIGNATURE + struct.pack('<Q',23 if chained else index_pos)
    if chained: header += b'\x01\x00\x00\x00' + b'\x80' + struct.pack('<QQ',0,index_pos)
    assert len(header)==start
    path.write_bytes(header+stored+b'\x01'+struct.pack('<QQ',len(zlib.compress(index)),len(index))+zlib.compress(index))

class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name)
        self.source=self.root/'source';self.source.mkdir();self.pack=self.source/'voice.xp3'
        self.out=self.root/'output'
    def tearDown(self):self.temp.cleanup()
    def run_cli(self,*args):
        return subprocess.run([sys.executable,str(TOOL),*map(str,args)],capture_output=True,text=True,encoding='utf-8',errors='replace')
    def test_list_compressed_chain(self):
        archive(self.pack,compressed=True,chained=True)
        r=self.run_cli('list',self.pack,'--pattern','kisaki*');self.assertEqual(r.returncode,0,r.stderr);self.assertIn('Kisaki_1.txt',r.stdout)
    def test_extract_and_repeat(self):
        archive(self.pack,compressed=True)
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertEqual(r.returncode,0,r.stderr)
        files=list(self.out.rglob('Kisaki_1.txt'));self.assertEqual(len(files),1);self.assertEqual(files[0].read_bytes(),b'test voice payload')
        files[0].write_bytes(b'keep me')
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(files[0].read_bytes(),b'keep me')
    def test_dry_run_no_output(self):
        archive(self.pack)
        r=self.run_cli('extract',self.pack,'--output',self.out,'--dry-run');self.assertEqual(r.returncode,0,r.stderr);self.assertFalse(self.out.exists())
    def test_reject_game_output(self):
        archive(self.pack)
        r=self.run_cli('extract',self.pack,'--output',self.source/'export');self.assertNotEqual(r.returncode,0);self.assertFalse((self.source/'export').exists())
    def test_reject_traversal(self):
        archive(self.pack,name='../escape.txt')
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertNotEqual(r.returncode,0);self.assertFalse((self.root/'escape.txt').exists())
    def test_protected(self):
        archive(self.pack,protected=True)
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertNotEqual(r.returncode,0);self.assertFalse(list(self.out.rglob('*.txt')))
    def test_checksum(self):
        archive(self.pack,bad_checksum=True)
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertNotEqual(r.returncode,0);self.assertFalse(list(self.out.rglob('*.txt')))
    def test_stats(self):
        archive(self.pack)
        r=self.run_cli('stats',self.source);self.assertEqual(r.returncode,0,r.stderr)
    def test_reject_reserved_name(self):
        archive(self.pack,name='CON.txt')
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertNotEqual(r.returncode,0)
    def test_reject_alternate_stream(self):
        archive(self.pack,name='safe.txt:stream')
        r=self.run_cli('extract',self.pack,'--output',self.out);self.assertNotEqual(r.returncode,0)
    def test_filter_no_match(self):
        archive(self.pack)
        r=self.run_cli('extract',self.pack,'--output',self.out,'--pattern','Other*');self.assertEqual(r.returncode,0,r.stderr);self.assertFalse(list(self.out.rglob('*.txt')))
    def test_truncated_archive(self):
        archive(self.pack)
        self.pack.write_bytes(self.pack.read_bytes()[:-3])
        r=self.run_cli('list',self.pack);self.assertNotEqual(r.returncode,0)
    def test_bad_archive(self):
        self.pack.write_bytes(b'not an archive')
        r=self.run_cli('list',self.pack);self.assertNotEqual(r.returncode,0)
if __name__=='__main__':unittest.main()
