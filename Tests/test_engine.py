import importlib.util, json, sqlite3, tempfile, unittest, subprocess
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('engine', Path(__file__).resolve().parents[1]/'Resources/engine.py')
e = importlib.util.module_from_spec(spec); spec.loader.exec_module(e)

SCHEMA='''
CREATE TABLE ZWACDABSTRACTSTICKERPACK (Z_PK INTEGER PRIMARY KEY,ZNAME VARCHAR,ZPUBLISHER VARCHAR,ZSTICKERPACKID VARCHAR);
CREATE TABLE ZWACDSTICKER (Z_PK INTEGER PRIMARY KEY,Z_ENT INTEGER,Z_OPT INTEGER,ZFLAGS INTEGER,ZSOUNDASSET INTEGER,ZSTICKERPACK INTEGER,ZRELATIVEIMAGEPATH VARCHAR,ZFILEHASH VARCHAR);
CREATE TABLE ZWACDSTICKERSOUNDASSET (Z_PK INTEGER PRIMARY KEY,Z_ENT INTEGER,Z_OPT INTEGER,ZDURATION INTEGER,ZFILELENGTH INTEGER,ZSTICKER INTEGER,ZMIMETYPE VARCHAR,ZRELATIVEPATH VARCHAR,ZFILEHASH BLOB,ZWAVEFORM BLOB);
CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER PRIMARY KEY,Z_NAME VARCHAR,Z_MAX INTEGER);
INSERT INTO Z_PRIMARYKEY VALUES(4,'WACDSticker',452),(5,'WACDStickerSoundAsset',2);
INSERT INTO ZWACDABSTRACTSTICKERPACK VALUES(143,'Test · abcd1234','Soundstick','soundstick.abcd1234');
INSERT INTO ZWACDSTICKER VALUES(449,4,1,0,NULL,143,'pack/first.webp',NULL),(450,4,1,1,NULL,143,'pack/second.webp',NULL);
'''
def solid_webp(path,color):
    with tempfile.TemporaryDirectory() as d:
        png=Path(d)/'fixture.png'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'color=c={color}:s=512x512','-frames:v','1','-threads','1',png])
        e.encode_static(png,path)

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
        self.root=self.base/'whatsapp'; self.work=self.base/'project'; self.work.mkdir()
        (self.root/'stickers/SoundStickerAudio').mkdir(parents=True); (self.root/'stickers/pack').mkdir()
        db=sqlite3.connect(self.root/'Sticker.sqlite'); db.executescript(SCHEMA); db.commit(); db.close()
        # Distinct byte sequences suffice to exercise exact matching; codec tested separately.
        for name,data in [('first.webp',b'RIFF sample one WEBP'),('second.webp',b'RIFF sample two WEBP')]: (self.root/'stickers/pack'/name).write_bytes(data)
        audio=self.work/'0.ogg'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=2','-c:a','libopus',str(audio)],check=True)
        d=audio.read_bytes(); self.manifest={'version':1,'name':'Test · abcd1234','identifier':'soundstick.abcd1234','items':[{'image_hash':e.sha(b'RIFF sample one WEBP').hex(),'audio':'0.ogg','audio_hash':e.sha(d).hex(),'audio_size':len(d),'duration':2},{'image_hash':e.sha(b'RIFF sample two WEBP').hex(),'audio':None}]}
        e.write_json(self.work/'manifest.json',self.manifest)
    def tearDown(self): self.tmp.cleanup()
    def rows(self):
        with e.connect(self.root) as db: return [tuple(r) for r in db.execute('SELECT Z_PK,ZFLAGS,ZSOUNDASSET FROM ZWACDSTICKER ORDER BY Z_PK')]
    def test_attach_and_rollback(self):
        r=e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(r['attached'],1); self.assertEqual(self.rows(),[(449,1024,3),(450,1,None)])
        with e.connect(self.root) as db:
            a=db.execute('SELECT Z_PK,Z_ENT,ZSTICKER,ZFILEHASH,ZDURATION,ZMIMETYPE FROM ZWACDSTICKERSOUNDASSET').fetchone()
            self.assertEqual(tuple(a),(3,5,449,bytes.fromhex(self.manifest['items'][0]['audio_hash']),2,e.MIME))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        self.assertTrue((Path(r['backup'])/'Sticker.sqlite').exists())
        self.assertEqual(e.rollback(self.root,Path(r['journal']),False)['rolled_back'],1)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
    def test_audio_path_outside_project_refused(self):
        outside=self.base/'outside.ogg'
        outside.write_bytes((self.work/'0.ogg').read_bytes())
        self.manifest['items'][0]['audio']='../outside.ogg'
        e.write_json(self.work/'manifest.json',self.manifest)
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
    def test_running_whatsapp_blocks_attachment(self):
        with patch.object(e,'whatsapp_processes',return_value={123:'/Applications/WhatsApp.app/Contents/MacOS/WhatsApp'}):
            with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',True)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
        self.assertFalse((self.base/'backup').exists())
    def test_restart_before_commit_rolls_back(self):
        with patch.object(e,'quit_check',side_effect=[None,None,None,RuntimeError('WhatsApp restarted')]):
            with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',True)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
        self.assertFalse(list((self.root/'stickers/SoundStickerAudio').iterdir()))
    def test_committed_journal_failure_reports_success(self):
        original=e.write_json
        def fail_final(path,obj):
            if obj.get('state')=='committed': raise OSError('disk error')
            return original(path,obj)
        with patch.object(e,'write_json',side_effect=fail_final):
            r=e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(r['attached'],1); self.assertIn('warning',r)
        self.assertEqual(e.read_json(r['journal'])['state'],'pending')
        self.assertEqual(e.rollback(self.root,Path(r['journal']),False)['rolled_back'],1)
    def test_import_state_waiting_then_ready(self):
        self.assertEqual(e.import_state(self.root,self.work),{'state':'ready','matched':1})
        self.manifest['identifier']='not.imported'; e.write_json(self.work/'manifest.json',self.manifest)
        self.assertEqual(e.import_state(self.root,self.work),{'state':'waiting'})
    def test_import_state_duplicate_refused(self):
        with e.connect(self.root,'rw') as db:
            db.execute("INSERT INTO ZWACDABSTRACTSTICKERPACK VALUES(144,'Test · abcd1234','Soundstick','soundstick.abcd1234.duplicate')")
        with self.assertRaisesRegex(RuntimeError,'Multiple imports'): e.import_state(self.root,self.work)
    def test_first_audio_directory_created(self):
        (self.root/'stickers/SoundStickerAudio').rmdir()
        r=e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(r['attached'],1)
        self.assertTrue((self.root/'stickers/SoundStickerAudio'/self.manifest['items'][0]['audio_hash']).is_file())
    def test_recover_committed_and_rolled_back(self):
        base=self.base/'backup'; r=e.attach(self.root,self.work,base,False)
        j=Path(r['journal']); saved=e.read_json(j); saved['state']='pending'; e.write_json(j,saved)
        before=self.rows(); report=e.recovery(self.root,self.work,base)['backups']
        self.assertEqual(len(report),1); self.assertEqual(report[0]['state'],'applied'); self.assertEqual(self.rows(),before)
        e.rollback(self.root,j,False)
        self.assertEqual(e.recovery(self.root,self.work,base)['backups'][0]['state'],'not-applied')
    def test_recover_missing_audio_needs_review(self):
        base=self.base/'backup'; r=e.attach(self.root,self.work,base,False)
        (self.root/'stickers/SoundStickerAudio'/self.manifest['items'][0]['audio_hash']).unlink()
        self.assertEqual(e.recovery(self.root,self.work,base)['backups'][0]['state'],'needs-review')
    def test_recovery_manifest_mismatch_not_resumed(self):
        base=self.base/'backup'; e.attach(self.root,self.work,base,False)
        self.manifest['identifier']='other'; e.write_json(self.work/'manifest.json',self.manifest)
        self.assertEqual(e.recovery(self.root,self.work,base)['backups'],[])
    def test_recovery_not_applied_after_abort(self):
        base=self.base/'backup'
        with e.connect(self.root,'rw') as db:
            db.execute("CREATE TRIGGER fail_update BEFORE UPDATE OF ZSOUNDASSET ON ZWACDSTICKER BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): e.attach(self.root,self.work,base,False)
        self.assertEqual(e.recovery(self.root,self.work,base)['backups'][0]['state'],'not-applied')
    def test_redacted_diagnostics(self):
        with patch.object(e,'APP',self.base):
            e.record_event('attach','failed',1.25)
            events=e.read_json(self.base/'Diagnostics.json'); events[0]['private_path']=str(self.root)
            e.write_json(self.base/'Diagnostics.json',events)
            report=e.diagnostics(self.root)
            self.assertEqual(report['recent_operations'],[{'operation':'attach','outcome':'failed','elapsed_ms':1250}])
            self.assertNotIn(str(self.root),json.dumps(report)); self.assertEqual(report['schema'],'compatible')
    def test_verify_import_read_only(self):
        before=self.rows()
        report=e.status(self.root,self.work)
        self.assertEqual(report['matched'],1)
        self.assertEqual(self.rows(),before)
        self.assertFalse(list((self.root/'stickers/SoundStickerAudio').iterdir()))
    def test_verify_missing_pack(self):
        self.manifest['identifier']='soundstick.not-imported'
        e.write_json(self.work/'manifest.json',self.manifest)
        with self.assertRaises(RuntimeError): e.status(self.root,self.work)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
    def test_wrong_hash_refuses(self):
        self.manifest['items'][0]['image_hash']='00'*32; e.write_json(self.work/'manifest.json',self.manifest)
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
        self.assertFalse(list((self.root/'stickers/SoundStickerAudio').iterdir()))
    def test_duplicate_attach_refuses(self):
        e.attach(self.root,self.work,self.base/'backup',False)
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(self.rows(),[(449,1024,3),(450,1,None)])
    def test_changed_sticker_refuses_rollback(self):
        r=e.attach(self.root,self.work,self.base/'backup',False)
        with e.connect(self.root,'rw') as db: db.execute('UPDATE ZWACDSTICKER SET ZFLAGS=1025 WHERE Z_PK=449')
        with self.assertRaises(RuntimeError): e.rollback(self.root,Path(r['journal']),False)
        self.assertEqual(self.rows(),[(449,1025,3),(450,1,None)])
    def test_schema_refuses(self):
        with e.connect(self.root,'rw') as db: db.execute('UPDATE Z_PRIMARYKEY SET Z_ENT=9 WHERE Z_ENT=5')
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
    def test_transaction_failure_cleans_new_file(self):
        with e.connect(self.root,'rw') as db:
            db.execute("CREATE TRIGGER fail_update BEFORE UPDATE OF ZSOUNDASSET ON ZWACDSTICKER BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
        self.assertFalse(list((self.root/'stickers/SoundStickerAudio').iterdir()))
    def test_multiple_assets(self):
        self.manifest['items'][1].update(self.manifest['items'][0]); self.manifest['items'][1]['image_hash']=e.sha(b'RIFF sample two WEBP').hex(); e.write_json(self.work/'manifest.json',self.manifest)
        r=e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(r['attached'],2); self.assertEqual(self.rows(),[(449,1024,3),(450,1025,4)])
        e.rollback(self.root,Path(r['journal']),False); self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
    def image_fixture(self):
        source=self.work/'0.webp'
        solid_webp(source,'red')
        self.manifest['items'][0].update(webp=source.name,image_hash=e.sha(source.read_bytes()).hex())
        second=self.root/'stickers/pack/second.webp'
        solid_webp(second,'green')
        self.manifest['items'][1]['image_hash']=e.sha(second.read_bytes()).hex()
        e.write_json(self.work/'manifest.json',self.manifest)
        with e.connect(self.root,'rw') as db:
            db.execute("UPDATE ZWACDABSTRACTSTICKERPACK SET ZSTICKERPACKID=ZSTICKERPACKID||'.ABCDEF'")
        return source
    def test_imported_webp_metadata_change(self):
        source=self.image_fixture(); raw=source.read_bytes()
        chunk=b'JUNK'+(4).to_bytes(4,'little')+b'test'
        modified=raw[:4]+(len(raw)+len(chunk)-8).to_bytes(4,'little')+raw[8:]+chunk
        (self.root/'stickers/pack/first.webp').write_bytes(modified)
        self.assertNotEqual(e.sha(raw),e.sha(modified))
        self.assertEqual(e.attach(self.root,self.work,self.base/'backup',False)['attached'],1)
    def test_different_image_refuses(self):
        self.image_fixture()
        solid_webp(self.root/'stickers/pack/first.webp','blue')
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
        self.assertEqual(self.rows(),[(449,0,None),(450,1,None)])
    def test_wrong_pack_identifier_refuses(self):
        with e.connect(self.root,'rw') as db:
            db.execute("UPDATE ZWACDABSTRACTSTICKERPACK SET ZSTICKERPACKID='other.pack'")
        with self.assertRaises(RuntimeError): e.attach(self.root,self.work,self.base/'backup',False)
class MediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.app_patch=patch.object(e,"APP",self.base/"app"); self.app_patch.start(); self.addCleanup(self.app_patch.stop)
    def test_transform_moves_and_crops(self):
        source=self.base/'source.png'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=red:s=512x512','-frames:v','1','-threads','1',source])
        raw=e.run(['ffmpeg','-v','error','-i',source,'-vf',e.visual_filter({'zoom':0.5,'offsetX':0.25}),'-frames:v','1','-pix_fmt','rgba','-threads','1','-f','rawvideo','pipe:1'])
        self.assertEqual(len(raw),512*512*4)
        def alpha(x,y): return raw[(y*512+x)*4+3]
        self.assertEqual(alpha(200,256),0)
        self.assertEqual(alpha(300,256),255)
        self.assertEqual(alpha(300,80),0)
    def test_animated_pack_and_audio(self):
        video=self.base/'video.mp4'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=160x240:rate=25','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','2','-c:v','libx264','-c:a','aac',video])
        spec=self.base/'draft.json'; out=self.base/'out'
        e.write_json(spec,{'name':'Animation','items':[{'image':str(video),'audio':str(video),'animated':True,'length':1.5,'frame':0.2,'rotation':1,'zoom':0.9,'mirrored':True,'crop':True}]})
        e.prepare(spec,out)
        self.assertTrue(e.read_json(out/'pack.json')['animated_sticker_pack'])
        chunks=e.animated_chunks(out/'0.webp'); self.assertTrue(chunks)
        self.assertGreater(sum(k==b'ANMF' for k,v in chunks),1)
        self.assertLessEqual((out/'0.webp').stat().st_size,500000)
        self.assertTrue((out/'0-preview.mp4').is_file())
        self.assertAlmostEqual(e.duration(out/'0.ogg'),e.duration(out/'0-preview.mp4'),delta=0.15)
        raw=(out/'0.webp').read_bytes(); extra=b'JUNK'+(4).to_bytes(4,'little')+b'test'
        changed=self.base/'changed.webp'; changed.write_bytes(raw[:4]+(len(raw)+len(extra)-8).to_bytes(4,'little')+raw[8:]+extra)
        self.assertEqual(e.animated_chunks(changed),chunks)
    def test_batch_static_animated_and_silent(self):
        image=self.base/'static.png'; video=self.base/'video.mp4'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=160x240','-frames:v','1','-threads','1',image])
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=160x240:rate=25','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','2','-c:v','libx264','-c:a','aac',video])
        spec=self.base/'draft.json'; out=self.base/'batch'
        items=[{'id':'one','image':str(image),'animated':False}, {'id':'two','image':str(video),'audio':str(video),'animated':True,'length':1.2}, {'id':'three','image':str(image),'animated':False,'zoom':0.5}]
        e.write_json(spec,{'name':'Mixed','items':items})
        packs=e.prepare_batch(spec,out)['packs']
        self.assertEqual(len(packs),2)
        self.assertEqual([p['draftIDs'] for p in packs],[['one','three'],['two']])
        self.assertEqual([p['audioCount'] for p in packs],[0,1])
        payloads=[e.read_json(Path(p['directory'])/'pack.json') for p in packs]
        self.assertEqual([p['animated_sticker_pack'] for p in payloads],[False,True])
        self.assertEqual([len(p['stickers']) for p in payloads],[2,1])
        self.assertNotEqual(payloads[0]['identifier'],payloads[1]['identifier'])
        self.assertFalse((out/'static'/'0.ogg').exists())
        self.assertTrue((out/'animated'/'0.ogg').is_file())
    def test_static_image_with_nonzero_timestamp(self):
        image=self.base/'still.png'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=160x240','-frames:v','1','-threads','1',image])
        spec=self.base/'draft.json'; out=self.base/'out'
        e.write_json(spec,{'items':[{'id':'one','image':str(image),'frame':1.5}]})
        e.prepare_batch(spec,out)
        self.assertTrue((out/'static/0.png').is_file())
        self.assertEqual(len(e.decoded_rgba(out/'static/0.webp')),512*512*4)
    def test_static_frame_at_video_end(self):
        video=self.base/'video.mp4'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=160x240:rate=5','-t','1','-c:v','libx264',video])
        spec=self.base/'draft.json'; out=self.base/'out'
        e.write_json(spec,{'items':[{'id':'one','image':str(video),'frame':1.0}]})
        e.prepare_batch(spec,out)
        self.assertTrue((out/'static/0.png').is_file())
        self.assertEqual(len(e.decoded_rgba(out/'static/0.webp')),512*512*4)
    def test_missing_render_rejected_before_encoder(self):
        with self.assertRaisesRegex(RuntimeError,'Rendered PNG is missing'):
            e.encode_static(self.base/'missing.png',self.base/'out.webp')
    def test_video_without_sound_auto_silent(self):
        video=self.base/'silent.mp4'
        e.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=128x128:rate=10','-t','1','-c:v','libx264',video])
        spec=self.base/'draft.json'; out=self.base/'out'
        e.write_json(spec,{'items':[{'id':'one','image':str(video),'audio':str(video),'animated':False}]})
        report=e.prepare_batch(spec,out)
        self.assertEqual(report['packs'][0]['audioCount'],0)
        self.assertIsNone(e.read_json(out/'static/manifest.json')['items'][0]['audio'])
    def test_batch_duplicate_ids_rejected(self):
        spec=self.base/'draft.json'
        e.write_json(spec,{'items':[{'id':'same'},{'id':'same'}]})
        with self.assertRaises(RuntimeError): e.prepare_batch(spec,self.base/'out')
if __name__=='__main__': unittest.main(verbosity=2)
