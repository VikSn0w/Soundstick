import importlib.util, tempfile, unittest, subprocess, base64, json
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('engine', Path(__file__).resolve().parents[1]/'Resources/engine.py')
e = importlib.util.module_from_spec(spec); spec.loader.exec_module(e)

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = Path(self.tmp.name)/'delayed.MP4'
        e.run([e.executable('ffmpeg'),'-v','error','-y','-itsoffset','0.2',
            '-f','lavfi','-i','testsrc2=size=128x192:rate=25:duration=1',
            '-f','lavfi','-i','sine=frequency=440:duration=1.5',
            '-map','0:v:0','-map','1:a:0','-c:v','mpeg4','-c:a','aac',self.video])
    def test_delayed_first_frame(self):
        r=e.preview_frame(self.video,0)
        self.assertTrue(base64.b64decode(r['png']).startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertGreaterEqual(r['seek'],0.15)
    def test_tail_and_beyond(self):
        for t in (1.49,10):
            with self.subTest(t=t):
                r=e.preview_frame(self.video,t)
                self.assertTrue(base64.b64decode(r['png']).startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertLess(r['seek'],1.3)
    def test_missing_source(self):
        with self.assertRaisesRegex(RuntimeError,'source file is missing'):
            e.preview_frame(self.video.with_name('missing.mp4'),0)
    def test_preview_cli_does_not_access_whatsapp(self):
        output=self.video.with_name('preview.png')
        e.run(['python3','-S',Path(e.__file__),'--root',self.video.with_name('missing-root'),
            'preview-frame',self.video,'0',output])
        self.assertTrue(output.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
