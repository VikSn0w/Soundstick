import sys, tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Resources'))
import engine as e

class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.base=Path(tmp.name)
        p=patch.object(e,'APP',self.base/'app'); p.start(); self.addCleanup(p.stop)
        self.image=self.base/'source.png'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=96x96','-frames:v','1','-threads','1',self.image])
        self.audio=self.base/'source.ogg'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=2','-c:a','libopus',self.audio])
        self.item={'id':'one','image':str(self.image),'audio':str(self.audio),'length':1.2}
        self.n=0
    def prepare(self,items,name='Test'):
        self.n+=1; spec=self.base/f'spec{self.n}.json'; out=self.base/f'out{self.n}'
        e.write_json(spec,{'name':name,'items':items}); return e.prepare_batch(spec,out),out/'static'
    def test_reuse_with_new_pack_and_metadata(self):
        r,a=self.prepare([self.item]); self.assertEqual(r['cache_hits'],0)
        with patch.object(e,'render_sticker',side_effect=AssertionError('unexpected render')):
            r,b=self.prepare([dict(self.item,id='two',emoji='😊')],name='Renamed')
        self.assertEqual(r['cache_hits'],1)
        self.assertNotEqual(e.read_json(a/'pack.json')['identifier'],e.read_json(b/'pack.json')['identifier'])
        self.assertEqual(e.read_json(b/'pack.json')['stickers'][0]['emojis'],['😊'])
        for suffix in ('.png','.webp','.ogg','.wav'):
            self.assertEqual((a/('0'+suffix)).read_bytes(),(b/('0'+suffix)).read_bytes())
        (b/'0.ogg').write_bytes(b'changed project')
        r,c=self.prepare([self.item]); self.assertEqual(r['cache_hits'],1)
        self.assertEqual((a/'0.ogg').read_bytes(),(c/'0.ogg').read_bytes())
    def test_only_changed_sticker_renders_and_reorder(self):
        second=dict(self.item,id='two',zoom=0.5)
        self.prepare([self.item,second])
        changed=dict(second,zoom=0.7)
        with patch.object(e,'render_sticker',wraps=e.render_sticker) as render:
            r,b=self.prepare([changed,self.item]); self.assertEqual(render.call_count,1)
        self.assertEqual((r['cache_hits'],r['cache_misses']),(1,1))
        manifest=e.read_json(b/'manifest.json')['items']; self.assertEqual(manifest[1]['audio'],'1.ogg')
        self.assertEqual(manifest[1]['audio_hash'],e.file_digest(b/'1.ogg'))
    def test_source_change_even_same_size_mtime(self):
        self.prepare([self.item]); old=self.image.stat()
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=red:s=96x96','-frames:v','1','-threads','1',self.image])
        os.utime(self.image,ns=(old.st_atime_ns,old.st_mtime_ns))
        r,_=self.prepare([self.item]); self.assertEqual(r['cache_misses'],1)
    def test_damaged_entry_regenerates(self):
        self.prepare([self.item]); root=e.APP/'Cache/PreparedStickers'
        next(root.glob('*/media.ogg')).write_bytes(b'broken')
        r,b=self.prepare([self.item]); self.assertEqual(r['cache_misses'],1)
        self.assertTrue((b/'0.ogg').read_bytes().startswith(b'OggS'))
        r,_=self.prepare([self.item]); self.assertEqual(r['cache_hits'],1)
    def test_cache_size_limit(self):
        with patch.object(e,'CACHE_LIMIT',1):
            self.prepare([self.item]); r,_=self.prepare([self.item]); self.assertEqual(r['cache_misses'],1)
    def test_animation_reuse(self):
        video=self.base/'clip.mp4'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=128x128:rate=25','-f','lavfi','-i','sine=frequency=440','-t','2','-c:v','libx264','-c:a','aac',video])
        item={'id':'a','image':str(video),'audio':str(video),'animated':True,'length':1.2}
        r,_=self.prepare([item]); self.assertEqual(r['cache_misses'],1)
        with patch.object(e,'render_sticker',side_effect=AssertionError('unexpected render')):
            r,_=self.prepare([item]); self.assertEqual(r['cache_hits'],1)
        p=Path(r['packs'][0]['directory']); self.assertTrue(e.animated_chunks(p/'0.webp')); self.assertTrue((p/'0-preview.mp4').is_file())
