#!/usr/bin/env python3
"""Local-only media preparation and transactional sticker asset association."""
import argparse, base64, ctypes, fcntl, hashlib, json, math, os, pathlib, shutil, signal, sqlite3, subprocess, sys, tempfile, time, uuid
from contextlib import contextmanager, closing
from pathlib import Path

MIME = 'audio/ogg; codecs=opus'
FLAG = 0x400
HOME = Path.home()
DEFAULT_ROOT = HOME / 'Library/Group Containers/group.net.whatsapp.WhatsApp.shared'
APP = HOME / 'Library/Application Support/Soundstick'
RELEASE = '0.4.0-rc4'
CACHE_FORMAT = 1
CACHE_LIMIT = 512 * 1024 * 1024
CACHE_SUFFIXES = ('.png','.webp','.ogg','.wav','-preview.mp4')
REQUIRED = {
    'ZWACDSTICKER': {'Z_PK','Z_ENT','Z_OPT','ZFLAGS','ZSOUNDASSET','ZSTICKERPACK','ZRELATIVEIMAGEPATH','ZFILEHASH'},
    'ZWACDSTICKERSOUNDASSET': {'Z_PK','Z_ENT','Z_OPT','ZDURATION','ZFILELENGTH','ZSTICKER','ZMIMETYPE','ZRELATIVEPATH','ZFILEHASH','ZWAVEFORM'},
    'ZWACDABSTRACTSTICKERPACK': {'Z_PK','ZNAME','ZPUBLISHER','ZSTICKERPACKID'},
    'Z_PRIMARYKEY': {'Z_ENT','Z_NAME','Z_MAX'},
}

def check(ok, msg):
    if not ok: raise RuntimeError(msg)

def executable(name):
    p = shutil.which(name, path=str(Path(__file__).parent / 'Runtime/bin') + ':/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:' + os.environ.get('PATH',''))
    check(p, f'{name} not found. Run: brew install ffmpeg webp')
    return p

def run(args):
    r = subprocess.run([str(x) for x in args], capture_output=True, timeout=120)
    if r.returncode: raise RuntimeError(r.stderr.decode(errors='replace')[-2500:] or f'{args[0]} failed')
    return r.stdout

def sha(data): return hashlib.sha256(data).digest()
def read_json(p): return json.loads(Path(p).read_text())
def write_json(path, obj):
    path = Path(path); tmp = path.with_suffix('.tmp')
    with open(tmp,'w') as f: json.dump(obj,f,indent=2); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,path)

def private_dir(p):
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    return p

def connect(root, mode='ro'):
    path = root / 'Sticker.sqlite'
    check(path.is_file(), f'Sticker.sqlite not found at {path}. Open WhatsApp and check folder access.')
    db = sqlite3.connect(path.resolve().as_uri()+'?mode='+mode, uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=5000')
    return db

def validate(db):
    for table, columns in REQUIRED.items():
        found = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
        check(columns <= found, f'Unsupported WhatsApp database schema: {table}')
    entities = dict(db.execute('SELECT Z_NAME,Z_ENT FROM Z_PRIMARYKEY'))
    check(entities.get('WACDSticker') == 4 and entities.get('WACDStickerSoundAsset') == 5,
          'Unsupported Core Data entity identifiers')
    # Fail closed if known sound records contradict the proven storage model.
    bad = db.execute('''SELECT count(*) FROM ZWACDSTICKERSOUNDASSET a
       JOIN ZWACDSTICKER s ON a.ZSTICKER=s.Z_PK
       WHERE s.ZSOUNDASSET=a.Z_PK AND ((s.ZFLAGS & 1024)=0 OR length(a.ZFILEHASH) != 32)''').fetchone()[0]
    check(not bad,'Existing audio stickers use an unexpected format')

def verified_executable(pid):
    if sys.platform != 'darwin': return None
    try:
        lib=ctypes.CDLL('/usr/lib/libproc.dylib',use_errno=True)
        fn=lib.proc_pidpath
        fn.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32]
        fn.restype=ctypes.c_int
        buf=ctypes.create_string_buffer(4096)
        if fn(pid,buf,len(buf))>0: return os.fsdecode(buf.value)
    except (OSError,AttributeError): pass
    return None

def whatsapp_processes():
    """Return current-user WhatsApp executable paths; unknown main PIDs block writes.

    Use a real process-table snapshot, not LaunchServices' app list. No shell,
    substring command-line matching, sudo, or signals to other users.
    """
    uid=os.geteuid()
    r=subprocess.run(['/bin/ps','-ww','-axo','pid=,uid=,comm='],capture_output=True,text=True,timeout=5)
    check(r.returncode==0,'Cannot inspect process table. No database changes made.')
    found={}
    for line in r.stdout.splitlines():
        parts=line.strip().split(None,2)
        if len(parts)!=3: continue
        try: pid,owner=int(parts[0]),int(parts[1])
        except ValueError: continue
        if owner!=uid: continue
        command=parts[2]
        if '/WhatsApp.app/Contents/' in command and command.startswith('/'):
            found[pid]=command
    # Independent main-process check also catches unrecognized executable paths.
    r=subprocess.run(['/usr/bin/pgrep','-u',str(uid),'-x','WhatsApp'],capture_output=True,text=True,timeout=5)
    check(r.returncode in (0,1),'Cannot verify WhatsApp process state. No database changes made.')
    for value in r.stdout.split():
        check(value.isdigit(),'Invalid process verification response')
        pid=int(value)
        if pid not in found:
            path=verified_executable(pid)
            found[pid]=path if path and '/WhatsApp.app/Contents/' in path else None
    return found

def quit_check():
    check(not whatsapp_processes(),'WhatsApp or a helper is still running. No database changes made. Close it and retry.')

def wait_for_exit(seconds):
    # Require two consecutive empty snapshots, including a short quiet window.
    deadline=time.monotonic()+seconds
    quiet_since=None
    while True:
        running=whatsapp_processes()
        now=time.monotonic()
        if running: quiet_since=None
        elif quiet_since is None: quiet_since=now
        elif now-quiet_since>=0.5: return True
        if now>=deadline: return False
        time.sleep(0.25)

def signal_whatsapp(sig):
    snapshot=whatsapp_processes()
    # An unidentified PID is not safe to signal. Fail closed instead.
    check(all(path is not None for path in snapshot.values()),
          'Cannot identify a WhatsApp executable safely. Quit it manually and retry. No database changes made.')
    sent=[]
    for pid,path in snapshot.items():
        if whatsapp_processes().get(pid)!=path: continue
        try: os.kill(pid,sig)
        except ProcessLookupError: continue
        except PermissionError as exc: raise RuntimeError('Cannot stop WhatsApp. No database changes made.') from exc
        sent.append(pid)
    return sent

def shutdown_whatsapp():
    """Called only after explicit user approval and a normal AppKit quit request."""
    if wait_for_exit(8): return 'graceful'
    signal_whatsapp(signal.SIGTERM)
    if wait_for_exit(3): return 'terminated'
    signal_whatsapp(signal.SIGKILL)
    check(wait_for_exit(6),'WhatsApp did not stop or restarted automatically. No database changes made.')
    return 'force-killed'

@contextmanager
def exclusive_operation():
    # Serialize database operations across Soundstick instances, including quit.
    folder=private_dir(APP)
    with open(folder/'operation.lock','a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc: raise RuntimeError('Another Soundstick operation is running. Try again when it finishes.') from exc
        try: yield
        finally: fcntl.flock(lock,fcntl.LOCK_UN)

def safe_image(root, rel):
    if not rel: return None
    base=(root/'stickers').resolve(); path=(base/rel).resolve()
    if base not in path.parents or not path.is_file(): return None
    return path

def duration(path):
    return float(run([executable('ffprobe'),'-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',path]).strip())

def bounded(value, lo, hi):
    value=float(value)
    check(math.isfinite(value), 'Invalid editor value')
    return min(hi,max(lo,value))

def visual_filter(item):
    # Coordinates are fractions of the 512px canvas; positive x/y move right/down.
    zoom=bounded(item.get('zoom',1),0.25,4)
    x=round(bounded(item.get('offsetX',0),-1,1)*512)
    y=round(bounded(item.get('offsetY',0),-1,1)*512)
    turn=int(item.get('rotation',0))%4
    filters=['format=rgba']
    if turn==1: filters+=['transpose=clock']
    elif turn==2: filters+=['hflip','vflip']
    elif turn==3: filters+=['transpose=cclock']
    if item.get('mirrored',False): filters+=['hflip']
    mode='increase' if item.get('crop',False) else 'decrease'
    # Normal media uses the same fit/fill sizing as the editor.
    filters += [f'scale=512:512:force_original_aspect_ratio={mode}',
                f"scale=w='max(1,round(iw*{zoom}))':h='max(1,round(ih*{zoom}))'",
                'pad=w=iw+2048:h=ih+2048:x=1024:y=1024:color=black@0',
                f'crop=512:512:x=(iw-512)/2-({x}):y=(ih-512)/2-({y}):exact=1',
                'setsar=1']
    return ','.join(filters)

def extract_static_frame(item, image, frame, png):
    """Render a real PNG, including still images and the tail of a video."""
    ff=executable('ffmpeg')
    info=read_json_text(run([executable('ffprobe'),'-v','error','-select_streams','v:0',
        '-show_entries','format=format_name,duration:stream=duration','-of','json',image]))
    streams=info.get('streams',[])
    check(streams, f'No visual stream in {image.name}')
    fmt=info.get('format',{})
    formats=fmt.get('format_name','').split(',')
    still=(any(f.endswith('_pipe') or f in ('image2','image2pipe','gif','apng','ico') for f in formats)
           or image.suffix.lower() in ('.png','.jpg','.jpeg','.heic','.heif','.avif','.tif','.tiff','.bmp','.webp','.gif','.ico','.svg'))
    if still:
        frame=0.0
    length=None
    if not still:
        for value in (streams[0].get('duration'),fmt.get('duration')):
            try:
                value=float(value)
                if math.isfinite(value) and value>0: length=value; break
            except (TypeError,ValueError): pass
        if length is not None:
            frame=min(frame,max(0,length-0.001))
    attempts=[frame]
    # Accurate seeking can find no frame in the final fraction of a clip.
    # Only retry close to the known end, and only with nearby earlier frames.
    if length is not None and length-frame <= 0.5:
        attempts += [max(0,frame-d) for d in (0.05,0.1,0.25,0.5)]
    for t in dict.fromkeys(attempts):
        png.unlink(missing_ok=True)
        seek=['-ss',str(t)] if t>0 else []
        run([ff,'-v','error','-y',*seek,'-i',image,'-map','0:v:0','-frames:v','1',
             '-vf',visual_filter(item),'-threads','1',png])
        if png.is_file() and png.stat().st_size>8:
            with png.open('rb') as f:
                if f.read(8)==b'\x89PNG\r\n\x1a\n': return
    raise RuntimeError(f'Could not render a frame from {image.name} at {frame:.3f}s. '
                       'Choose an earlier frame or reselect the source media.')


def preview_frame(image, frame):
    """Return a downscaled source frame without editor transforms or DB access."""
    image=Path(image).resolve()
    check(image.is_file(),'Preview source file is missing. Reselect the media.')
    frame=bounded(frame,0,1e9)
    info=read_json_text(run([executable('ffprobe'),'-v','error','-select_streams','v:0',
        '-show_entries','format=start_time,duration:stream=start_time,duration','-of','json',image]))
    streams=info.get('streams',[])
    check(streams,'No video stream found in the selected media.')
    def number(value, default):
        try:
            n=float(value)
            return n if math.isfinite(n) else default
        except (ValueError,TypeError): return default
    fmt=info.get('format',{})
    start=max(0,number(streams[0].get('start_time'),0)-number(fmt.get('start_time'),0))
    length=number(streams[0].get('duration'),None)
    end=start+length if length is not None and length>0 else number(fmt.get('duration'),None)
    t=max(start,frame)
    if end is not None and end>start:
        t=min(t,max(start,end-0.001))
    attempts=[t]
    if t-start<0.5: attempts.extend([0,start])
    if end is not None and end-t<=0.5:
        attempts.extend(max(start,t-d) for d in (0.05,0.1,0.25,0.5))
    with tempfile.TemporaryDirectory(prefix='soundstick-preview-') as tmp:
        out=Path(tmp)/'frame.png'
        last_error=''
        for seek in dict.fromkeys(attempts):
            out.unlink(missing_ok=True)
            try:
                r=subprocess.run([executable('ffmpeg'),'-nostdin','-v','error','-y','-ss',str(seek),
                    '-i',str(image),'-map','0:v:0','-frames:v','1',
                    '-vf','scale=1024:1024:force_original_aspect_ratio=decrease,setsar=1',
                    '-threads','1',str(out)],capture_output=True,timeout=10)
                if r.returncode:
                    last_error=r.stderr.decode(errors='replace')[-500:]
                    continue
                if out.is_file():
                    data=out.read_bytes()
                    if len(data)>8 and data.startswith(b'\x89PNG\r\n\x1a\n'):
                        return {'png':base64.b64encode(data).decode('ascii'),'seek':seek}
            except subprocess.TimeoutExpired:
                last_error='Frame decoding timed out.'
                break
    raise RuntimeError('No decodable preview frame at the selected time. '+last_error)


def encode_static(png,dest):
    check(png.is_file() and png.stat().st_size>8, f'Rendered PNG is missing: {png.name}')
    webp=shutil.which('cwebp',path=str(Path(__file__).parent / 'Runtime/bin')+':/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:'+os.environ.get('PATH',''))
    for q in (90,80,70,60,50,40,30,20,10,5):
        if webp: run([webp,'-quiet','-q',str(q),'-m','6',png,'-o',dest])
        else: run([executable('ffmpeg'),'-v','error','-y','-i',png,'-frames:v','1','-c:v','libwebp','-quality',str(q),dest])
        if dest.stat().st_size <= 100*1024: break
    check(dest.stat().st_size <= 100*1024,'Static WebP exceeds conservative 100 KiB target')

def animated_chunks(path):
    data=Path(path).read_bytes()
    if len(data)<12 or data[:4]!=b'RIFF' or data[8:12]!=b'WEBP': return None
    pos=12; chunks=[]
    while pos+8<=len(data):
        kind=data[pos:pos+4]; n=int.from_bytes(data[pos+4:pos+8],'little'); end=pos+8+n
        if end>len(data): return None
        if kind==b'VP8X' and n==10: chunks.append((kind,data[pos+12:end]))
        if kind in (b'ANIM',b'ANMF'): chunks.append((kind,data[pos+8:end]))
        pos=end+(n%2)
    if not any(k==b'ANMF' for k,v in chunks): return None
    return chunks

def encode_animation(item,image,frame,png,dest,work):
    ff=executable('ffmpeg'); length=bounded(item.get('length',3),1,5)
    # 80ms per frame, exact timeline shared with the audio clip.
    count=max(2,round(length*12.5))
    with tempfile.TemporaryDirectory(prefix='frames-',dir=work) as tmp:
        folder=Path(tmp)
        run([ff,'-v','error','-y','-ss',str(frame),'-i',image,'-t',str(length),'-an','-vf','fps=25/2,'+visual_filter(item),'-frames:v',str(count),'-threads','1',folder/'%03d.png'])
        frames=sorted(folder.glob('*.png'))
        check(len(frames)>=2,'Animation requires at least two video frames')
        shutil.copyfile(frames[0],png)
        encoder=shutil.which('img2webp',path=str(Path(__file__).parent / 'Runtime/bin')+':/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:'+os.environ.get('PATH',''))
        for q in (75,60,45,30,20,10,5):
            if encoder:
                args=[encoder,'-loop','0']
                for f in frames: args+=['-lossy','-q',str(q),'-m','4','-d','80',f]
                run(args+['-o',dest])
            else:
                run([ff,'-v','error','-y','-framerate','25/2','-i',folder/'%03d.png','-c:v','libwebp_anim','-quality',str(q),'-loop','0','-threads','1',dest])
            if dest.stat().st_size <= 500000: break
        check(dest.stat().st_size <= 500000,'Animated WebP is too large; shorten the clip or reduce visual complexity.')
        chunks=animated_chunks(dest)
        check(chunks and sum(k==b'ANMF' for k,v in chunks)>=2,'Encoder did not produce an animated WebP')
        # Separate local preview, not part of the WhatsApp payload.
        run([ff,'-v','error','-y','-framerate','25/2','-i',folder/'%03d.png','-c:v','libx264','-preset','fast','-pix_fmt','yuv420p','-movflags','+faststart',dest.with_name(dest.stem+'-preview.mp4')])
    return sum(int.from_bytes(v[12:15],'little') for k,v in chunks if k==b'ANMF')/1000

def file_digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def source_identity(path):
    path=Path(path)
    check(path.is_file(),f'Source file not found: {path.name}')
    before=path.stat(); digest=file_digest(path); after=path.stat()
    check((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==
          (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),
          'Source media changed while reading; try again.')
    return {'sha256':digest,'suffix':path.suffix.lower()}

def encoder_identity():
    # Invalidate when the conversion implementation or installed encoder binaries change.
    result={'engine':file_digest(__file__),'format':CACHE_FORMAT}
    for name in ('ffmpeg','ffprobe','cwebp','img2webp'):
        try: path=Path(executable(name)).resolve(); st=path.stat()
        except (RuntimeError,OSError): result[name]=None; continue
        result[name]=[str(path),st.st_size,st.st_mtime_ns,st.st_ctime_ns]
    return result

def sticker_cache_key(item, encoders):
    settings={k:v for k,v in item.items() if k not in ('id','emoji','image','audio')}
    image=Path(item['image']); settings['image']=source_identity(image)
    audio=item.get('audio')
    settings['audio']=source_identity(audio) if audio else None
    settings['same_source']=bool(audio and Path(audio).resolve()==image.resolve())
    return sha(json.dumps({'settings':settings,'encoders':encoders},sort_keys=True,
                          separators=(',',':'),allow_nan=False).encode()).hex()

@contextmanager
def cache_lock():
    root=private_dir(APP/'Cache'/'PreparedStickers')
    with (root/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try: yield root
        finally: fcntl.flock(lock,fcntl.LOCK_UN)

def cache_suffixes(entry):
    suffixes=['.png','.webp']
    if entry['audio']: suffixes+=['.ogg','.wav']
    if entry['animated']: suffixes+=['-preview.mp4']
    return suffixes

def remap_entry(entry, i):
    entry=dict(entry)
    entry.update(png=f'{i}.png',webp=f'{i}.webp',audio=f'{i}.ogg' if entry['audio'] else None)
    if entry['audio']: entry['preview']=f'{i}.wav'
    return entry

def load_cached(key, output, i, animated):
    try:
        with cache_lock() as root:
            folder=root/key
            if not folder.is_dir() or folder.is_symlink(): return None
            record=read_json(folder/'entry.json'); entry=record['entry']; hashes=record['files']
            check(record['key']==key and entry['animated']==animated,'Invalid cached sticker')
            suffixes=cache_suffixes(entry)
            check(set(hashes)==set(suffixes),'Incomplete cached sticker')
            for suffix in suffixes:
                src=folder/('media'+suffix)
                check(src.is_file() and not src.is_symlink() and file_digest(src)==hashes[suffix], 'Cached media changed')
            check(entry['image_hash']==hashes['.webp'],'Cached image hash mismatch')
            if entry['audio']:
                check(entry['audio_hash']==hashes['.ogg'] and entry['audio_size']==(folder/'media.ogg').stat().st_size,
                      'Cached audio hash mismatch')
                check(isinstance(entry['duration'],int) and 1<=entry['duration']<=5,'Invalid cached duration')
            for suffix in suffixes: shutil.copyfile(folder/('media'+suffix),output/f'{i}{suffix}')
            os.utime(folder,None)
            return remap_entry(entry,i)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        # A missing or damaged cache is never a reason to block a valid render.
        for suffix in CACHE_SUFFIXES: (output/f'{i}{suffix}').unlink(missing_ok=True)
        return None

def prune_cache(root):
    entries=[]
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir() or len(folder.name)!=64 or any(c not in '0123456789abcdef' for c in folder.name): continue
        size=sum(p.stat().st_size for p in folder.iterdir() if p.is_file() and not p.is_symlink())
        entries.append((folder.stat().st_mtime_ns,size,folder))
    total=sum(size for _,size,_ in entries)
    for _,size,folder in sorted(entries):
        if total<=CACHE_LIMIT: break
        shutil.rmtree(folder); total-=size

def store_cached(key, output, i, entry):
    try:
        with cache_lock() as root:
            folder=root/key
            with tempfile.TemporaryDirectory(prefix='.render-',dir=root) as tmp:
                stage=Path(tmp)/'entry'; stage.mkdir(mode=0o700)
                hashes={}
                for suffix in cache_suffixes(entry):
                    dest=stage/('media'+suffix); shutil.copyfile(output/f'{i}{suffix}',dest)
                    hashes[suffix]=file_digest(dest)
                write_json(stage/'entry.json',{'key':key,'entry':remap_entry(entry,0),'files':hashes})
                if folder.is_symlink(): return
                if folder.exists(): shutil.rmtree(folder)
                os.replace(stage,folder)
                prune_cache(root)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        # Cache is disposable; prepared project files remain independent.
        pass

def render_sticker(item, output, i, animated):
    ff=executable('ffmpeg')
    image=Path(item['image']); check(image.is_file(),f'Image not found: {image.name}')
    png=output/f'{i}.png'; dest=output/f'{i}.webp'
    frame=float(item.get('frame',0)); check(math.isfinite(frame),'Invalid frame time'); frame=max(0,frame)
    clip_duration=None
    if animated:
        clip_duration=encode_animation(item,image,frame,png,dest,output)
    else:
        extract_static_frame(item,image,frame,png)
        encode_static(png,dest)
    raw=dest.read_bytes(); image_hash=sha(raw).hex()
    entry={'webp':dest.name,'png':png.name,'image_hash':image_hash,'audio':None,'animated':animated}
    if item.get('audio'):
        audio=Path(item['audio']); check(audio.is_file(),'Audio file not found')
        streams=run([executable('ffprobe'),'-v','error','-select_streams','a:0','-show_entries','stream=index','-of','csv=p=0',audio]).strip()
        if not streams and audio.resolve()==image.resolve():
            # Videos without audio can be imported as silent stickers. Explicit external audio errors remain errors.
            return entry
        check(streams,'Selected audio source has no audio stream')
        start=max(0,float(item.get('start',0))); length=float(item.get('length',3))
        if animated and item.get('syncAudio',True) and audio.resolve()==image.resolve(): start=frame
        if animated: length=min(length,clip_duration)
        check(0.9 <= length <= 5.1,'Choose 1–5 seconds for the initial compatibility range')
        ogg=output/f'{i}.ogg'; wav=output/f'{i}.wav'
        run([ff,'-v','error','-y','-ss',str(start),'-i',audio,'-t',str(length),'-vn','-map','0:a:0','-ac','1','-ar','48000','-c:a','libopus','-b:a','32k','-application','audio','-f','ogg',ogg])
        actual=duration(ogg); check(actual >= 0.9 and actual <= 5.1,'Audio selection is empty or outside the 1–5 second range')
        run([ff,'-v','error','-y','-i',ogg,'-c:a','pcm_s16le',wav])
        if animated:
            preview=output/f'{i}-preview.mp4'; muxed=output/f'{i}-preview-muxed.mp4'
            run([ff,'-v','error','-y','-i',preview,'-i',wav,'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-movflags','+faststart',muxed])
            os.replace(muxed,preview)
        raw=ogg.read_bytes()
        entry.update(audio=ogg.name, preview=wav.name, audio_hash=sha(raw).hex(), audio_size=len(raw),duration=max(1,int(actual+0.5)))
    return entry

def prepare(spec_path, output, allow_silent=False):
    spec=read_json(spec_path); output=private_dir(Path(output))
    ff=executable('ffmpeg')
    items=spec['items']; check(1 <= len(items) <= 30,'Choose 1–30 stickers')
    animated=bool(items[0].get('animated',False))
    check(all(bool(i.get('animated',False))==animated for i in items),'Static and animated stickers need separate packs.')
    pack_id='soundstick.'+uuid.uuid4().hex
    # Unique name also lets us safely locate this pack if the native importer changes the identifier.
    name=(spec.get('name','Soundstick').strip() or 'Soundstick')[:65]+' · '+pack_id[-8:]
    payload={'identifier':pack_id,'name':name,'publisher':'Soundstick','animated_sticker_pack':animated,
             'ios_app_store_link':'','android_play_store_link':'','stickers':[]}
    manifest={'version':1,'name':name,'identifier':pack_id,'items':[]}
    seen=set()
    hits=0; encoders=encoder_identity()
    for i,item in enumerate(items):
        key=sticker_cache_key(item,encoders)
        for suffix in CACHE_SUFFIXES: (output/f'{i}{suffix}').unlink(missing_ok=True)
        entry=load_cached(key,output,i,animated)
        if entry is None:
            entry=render_sticker(item,output,i,animated)
            check(sticker_cache_key(item,encoders)==key,'Source media changed during conversion; prepare again.')
            store_cached(key,output,i,entry)
        else:
            check(sticker_cache_key(item,encoders)==key,'Source media changed during cache lookup; prepare again.')
            hits+=1
        image_hash=entry['image_hash']
        check(image_hash not in seen,'Duplicate sticker images in this pack. Use distinct images or frames.')
        seen.add(image_hash)
        raw=(output/entry['webp']).read_bytes()
        emoji=item.get('emoji','🎵').strip() or '🎵'
        payload['stickers'].append({'image_data':base64.b64encode(raw).decode(),'emojis':[emoji]})
        manifest['items'].append(entry)
    check(allow_silent or any(i['audio'] for i in manifest['items']),'Add audio to at least one sticker')
    tray=output/'tray.png'
    run([ff,'-v','error','-y','-i',output/'0.png','-vf','scale=96:96','-frames:v','1','-threads','1',tray])
    payload['tray_image']=base64.b64encode(tray.read_bytes()).decode()
    write_json(output/'pack.json',payload); write_json(output/'manifest.json',manifest)
    return {'directory':str(output),'name':name,'count':len(items),'audio_count':sum(bool(i['audio']) for i in manifest['items']),'cache_hits':hits,'cache_misses':len(items)-hits}

def prepare_batch(spec_path, output):
    """Prepare homogeneous packs without changing the order within each type."""
    spec=read_json(spec_path); items=spec['items']; output=private_dir(Path(output))
    check(1 <= len(items) <= 30,'Choose 1–30 stickers')
    ids=[i.get('id') for i in items]
    check(all(isinstance(i,str) and i for i in ids) and len(set(ids))==len(ids),'Missing or duplicate draft identifiers')
    groups={}
    for item in items: groups.setdefault(bool(item.get('animated',False)),[]).append(item)
    packs=[]; hits=0
    for animated,group in groups.items():
        kind='Animated' if animated else 'Static'
        name=(spec.get('name','Soundstick').strip() or 'Soundstick')[:52]+' · '+kind if len(groups)>1 else spec.get('name','Soundstick')
        folder=private_dir(output/kind.lower()); draft=folder/'draft.json'
        write_json(draft,{'name':name,'items':group})
        result=prepare(draft,folder,allow_silent=True)
        hits+=result['cache_hits']
        packs.append({'directory':result['directory'],'name':result['name'],'draftIDs':[i['id'] for i in group],'audioCount':result['audio_count']})
    return {'packs':packs,'count':len(items),'cache_hits':hits,'cache_misses':len(items)-hits}

def decoded_rgba(path):
    ff=executable('ffmpeg')
    probe=read_json_text(run([executable('ffprobe'),'-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','json',path]))
    check(len(probe.get('streams',[]))==1 and probe['streams'][0]=={'width':512,'height':512},'Unexpected sticker dimensions')
    data=run([ff,'-v','error','-i',path,'-map','0:v:0','-frames:v','1','-pix_fmt','rgba','-threads','1','-f','rawvideo','pipe:1'])
    check(len(data)==512*512*4,'Could not decode 512 x 512 sticker')
    return data

def read_json_text(data):
    return json.loads(data)

def visually_same(a,b):
    if a==b: return True
    # Compare visible premultiplied RGB and alpha. Small lossy re-encoding
    # differences are permitted; hidden RGB in transparent pixels is ignored.
    total=large=0
    for i in range(0,len(a),4):
        aa,ba=a[i+3],b[i+3]
        d=abs(aa-ba)
        total+=d; large+=d>16
        for k in range(3):
            d=abs(a[i+k]*aa-b[i+k]*ba)/255
            total+=d; large+=d>16
    return total/len(a)<=3 and large/len(a)<=0.01

def resolve_pack(db,root,manifest,work=None):
    packs=db.execute('SELECT Z_PK,ZNAME,ZSTICKERPACKID FROM ZWACDABSTRACTSTICKERPACK WHERE ZNAME=? AND ZPUBLISHER=?',(manifest['name'],'Soundstick')).fetchall()
    ident=manifest['identifier']
    packs=[p for p in packs if p['ZSTICKERPACKID'] and (p['ZSTICKERPACKID']==ident or p['ZSTICKERPACKID'].startswith(ident+'.'))]
    check(packs,'Import this exact prepared pack in WhatsApp first. Pack missing.')
    check(len(packs)==1,'Multiple imports match this pack. Remove duplicate imports before continuing.')
    rows=db.execute('SELECT * FROM ZWACDSTICKER WHERE ZSTICKERPACK=?',(packs[0]['Z_PK'],)).fetchall()
    check(len(rows)==len(manifest['items']),'Imported sticker count differs from prepared pack')
    hashes={}; paths={}; decoded={}
    for r in rows:
        p=safe_image(root,r['ZRELATIVEIMAGEPATH'])
        paths[r['Z_PK']]=p
        if p:
            h=sha(p.read_bytes()).hex(); hashes.setdefault(h,[]).append(r)
        else:
            h=r['ZFILEHASH'] or ''
            try:
                h=bytes.fromhex(h).hex() if len(h)==64 else base64.b64decode(h,validate=True).hex()
            except Exception: h=''
            if len(h)==64: hashes.setdefault(h,[]).append(r)
    matches=[]
    for item in manifest['items']:
        candidates=hashes.get(item['image_hash'],[])
        if not candidates and work is not None and item.get('webp'):
            source=(work/item['webp']).resolve()
            check(work.resolve() in source.parents and source.is_file(),'Prepared WebP missing')
            check(sha(source.read_bytes()).hex()==item['image_hash'],'Prepared WebP changed')
            expected_anim=animated_chunks(source) if item.get('animated') else None
            expected=None if expected_anim else decoded_rgba(source)
            for r in rows:
                key=r['Z_PK']; path=paths[key]
                if path is None: continue
                if expected_anim is not None:
                    # Compare all animation frames and timing, not just a still frame.
                    # Fail closed if WhatsApp actually re-encodes the animation.
                    if animated_chunks(path)==expected_anim: candidates.append(r)
                else:
                    if animated_chunks(path): continue
                    if key not in decoded: decoded[key]=decoded_rgba(path)
                    if visually_same(expected,decoded[key]): candidates.append(r)
        check(len(candidates)==1,'Could not uniquely verify imported WebP bytes or decoded image. No changes made.')
        matches.append((item,candidates[0]))
    check(len({r['Z_PK'] for _,r in matches})==len(matches),'Ambiguous sticker mapping. No changes made.')
    pairs=[]
    for item,r in matches:
        if item['audio']:
            check(r['ZSOUNDASSET'] in (None,0) and not (r['ZFLAGS'] or 0)&FLAG,'Sticker already has audio')
            check(r['Z_ENT']==4,'Unexpected sticker entity')
            pairs.append((item,r))
    return pairs

def status(root,work=None):
    with closing(connect(root)) as db:
        validate(db)
        info={'schema':'compatible with observed schema','audio_assets':db.execute('SELECT count(*) FROM ZWACDSTICKERSOUNDASSET').fetchone()[0]}
        if work:
            info['matched']=len(resolve_pack(db,root,read_json(work/'manifest.json'),work))
    return info

def attach(root,work,journal_base=APP/'Backups',require_quit=True):
    if require_quit: quit_check()
    manifest=read_json(work/'manifest.json'); check(manifest['version']==1,'Unsupported project format')
    folder=(root/'stickers/SoundStickerAudio').resolve()
    check((root/'stickers').resolve() in folder.parents,'Unexpected audio directory')
    check((root/'stickers').is_dir() and not (root/'stickers/SoundStickerAudio').is_symlink(),'Unexpected or missing sticker storage folder')
    check(not folder.exists() or folder.is_dir(),'Unexpected audio storage path')
    backup=private_dir(journal_base/('attach-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]))
    db=connect(root,'rw'); created=set(); committed=False; audio_bytes={}
    try:
        validate(db)
        with sqlite3.connect(backup/'Sticker.sqlite') as dst: db.backup(dst)
        db.execute('BEGIN IMMEDIATE')
        pairs=resolve_pack(db,root,manifest,work)
        if require_quit: quit_check()
        old_max=db.execute('SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_ENT=5').fetchone()[0] or 0
        asset_id=max(old_max,db.execute('SELECT COALESCE(MAX(Z_PK),0) FROM ZWACDSTICKERSOUNDASSET').fetchone()[0])
        journal={'version':1,'root':str(root.resolve()),'state':'pending','work':str(work.resolve()),'identifier':manifest['identifier'],'manifest_hash':sha((work/'manifest.json').read_bytes()).hex(),'created_ns':time.time_ns(),'records':[]}
        # Validate all inputs and record rollback information before changes.
        for item,row in pairs:
            source=(work/item['audio']).resolve()
            check(work.resolve() in source.parents and source.is_file(),'Prepared audio missing or outside project')
            data=source.read_bytes(); digest=sha(data); filename=digest.hex()
            audio_bytes[filename]=data
            check(filename==item['audio_hash'] and len(data)==item['audio_size'],'Prepared audio changed')
            check(data.startswith(b'OggS') and b'OpusHead' in data[:256],'Invalid Ogg/Opus audio')
            asset_id+=1; destination=folder/filename
            check(not destination.is_symlink(),'Unexpected audio symlink')
            if destination.exists(): check(destination.read_bytes()==data,'Audio hash collision')
            journal['records'].append({'sticker':row['Z_PK'],'asset':asset_id,'sticker_pack':row['ZSTICKERPACK'],'sticker_path':row['ZRELATIVEIMAGEPATH'],'old_flags':row['ZFLAGS'],'old_opt':row['Z_OPT'],'old_link':row['ZSOUNDASSET'],'new_flags':(row['ZFLAGS'] or 0)|FLAG,'filename':filename,'created':not destination.exists(),'audio':item['audio'],'duration':item['duration'],'size':len(data)})
        write_json(backup/'journal.json',journal)
        if require_quit: quit_check()
        folder.mkdir(mode=0o700,exist_ok=True)
        for rec in journal['records']:
            destination=folder/rec['filename']
            if not destination.exists():
                with destination.open('xb') as f:
                    created.add(destination); f.write(audio_bytes[rec['filename']]); f.flush(); os.fsync(f.fileno())
            db.execute('''INSERT INTO ZWACDSTICKERSOUNDASSET (Z_PK,Z_ENT,Z_OPT,ZDURATION,ZFILELENGTH,ZSTICKER,ZMIMETYPE,ZRELATIVEPATH,ZFILEHASH,ZWAVEFORM)
                          VALUES (?,5,1,?,?,?,?,?,?,NULL)''',(rec['asset'],rec['duration'],rec['size'],rec['sticker'],MIME,rec['filename'],bytes.fromhex(rec['filename'])))
            db.execute('UPDATE ZWACDSTICKER SET ZSOUNDASSET=?,ZFLAGS=?,Z_OPT=COALESCE(Z_OPT,0)+1 WHERE Z_PK=?',(rec['asset'],rec['new_flags'],rec['sticker']))
        db.execute('UPDATE Z_PRIMARYKEY SET Z_MAX=? WHERE Z_ENT=5',(asset_id,))
        check(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','SQLite integrity check failed')
        if require_quit: quit_check()
        db.commit(); committed=True
        journal['state']='committed'
        result={'attached':len(pairs),'backup':str(backup),'journal':str(backup/'journal.json')}
        try: write_json(backup/'journal.json',journal)
        except OSError: result['warning']='Audio committed, but journal finalization failed. Pending journal and backup retained; do not attach again.'
        return result
    except BaseException:
        if not committed:
            db.rollback()
            for p in created: p.unlink(missing_ok=True)
        raise
    finally: db.close()

def rollback(root,journal_path,require_quit=True):
    if require_quit: quit_check()
    j=read_json(journal_path)
    check(j['version']==1 and j['root']==str(root.resolve()) and j['state'] in ('pending','committed'),'Invalid or already rolled back journal')
    db=connect(root,'rw'); folder=root/'stickers/SoundStickerAudio'
    try:
        validate(db); db.execute('BEGIN IMMEDIATE')
        for rec in j['records']:
            s=db.execute('SELECT ZFLAGS,Z_OPT,ZSOUNDASSET,ZSTICKERPACK,ZRELATIVEIMAGEPATH FROM ZWACDSTICKER WHERE Z_PK=?',(rec['sticker'],)).fetchone()
            a=db.execute('SELECT ZSTICKER,ZFILEHASH FROM ZWACDSTICKERSOUNDASSET WHERE Z_PK=?',(rec['asset'],)).fetchone()
            check(not ('sticker_pack' in rec) or (s and s['ZSTICKERPACK']==rec['sticker_pack'] and s['ZRELATIVEIMAGEPATH']==rec['sticker_path']),'Sticker identity changed; rollback stopped.')
            check(s and a and s['ZSOUNDASSET']==rec['asset'] and s['ZFLAGS']==rec['new_flags'] and a['ZSTICKER']==rec['sticker'] and a['ZFILEHASH']==bytes.fromhex(rec['filename']),'Sticker has changed since attachment. Automatic rollback stopped; backup retained.')
        if require_quit: quit_check()
        for rec in j['records']:
            db.execute('UPDATE ZWACDSTICKER SET ZSOUNDASSET=?,ZFLAGS=?,Z_OPT=COALESCE(Z_OPT,0)+1 WHERE Z_PK=?',(rec['old_link'],rec['old_flags'],rec['sticker']))
            db.execute('DELETE FROM ZWACDSTICKERSOUNDASSET WHERE Z_PK=?',(rec['asset'],))
        # Never lower Z_MAX: later allocations may have occurred.
        check(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Integrity check failed')
        if require_quit: quit_check()
        db.commit()
        # Retain media rather than risk removing files referenced outside this DB.
        j['state']='rolled_back'
        result={'rolled_back':len(j['records']),'work':j.get('work'),'note':'Audio files and database backup retained for safety.'}
        try: write_json(journal_path,j)
        except OSError: result['warning']='Rollback committed, but journal finalization failed. Backup retained; do not repeat rollback.'
        return result
    except BaseException: db.rollback(); raise
    finally: db.close()

def journal_state(db, root, journal):
    """Classify an interrupted operation without changing database or media."""
    records=journal.get('records',[])
    if not records: return 'empty'
    states=[]
    for rec in records:
        s=db.execute('SELECT ZFLAGS,Z_OPT,ZSOUNDASSET,ZSTICKERPACK,ZRELATIVEIMAGEPATH FROM ZWACDSTICKER WHERE Z_PK=?',(rec['sticker'],)).fetchone()
        a=db.execute('SELECT ZSTICKER,ZFILEHASH,ZRELATIVEPATH,ZDURATION,ZFILELENGTH,ZMIMETYPE FROM ZWACDSTICKERSOUNDASSET WHERE Z_PK=?',(rec['asset'],)).fetchone()
        if not s: return 'needs-review'
        if 'sticker_pack' in rec and (s['ZSTICKERPACK']!=rec['sticker_pack'] or s['ZRELATIVEIMAGEPATH']!=rec['sticker_path']): return 'needs-review'
        filename=rec['filename']
        if len(filename)!=64 or any(c not in '0123456789abcdef' for c in filename): return 'needs-review'
        if (a and s['ZSOUNDASSET']==rec['asset'] and s['ZFLAGS']==rec['new_flags'] and
            a['ZSTICKER']==rec['sticker'] and a['ZFILEHASH']==bytes.fromhex(filename) and
            a['ZRELATIVEPATH']==filename and a['ZDURATION']==rec['duration'] and a['ZFILELENGTH']==rec['size'] and a['ZMIMETYPE']==MIME):
            path=root/'stickers/SoundStickerAudio'/filename
            if path.is_symlink() or not path.is_file() or sha(path.read_bytes()).hex()!=filename: return 'needs-review'
            states.append('applied')
        elif not a and s['ZSOUNDASSET']==rec['old_link'] and s['ZFLAGS']==rec['old_flags']:
            states.append('not-applied')
        else: return 'needs-review'
    if len(set(states))!=1: return 'needs-review'
    return states[0]

def recovery(root, work=None, journal_base=None):
    journal_base=journal_base or APP/'Backups'
    result=[]
    with closing(connect(root)) as db:
        validate(db)
        for path in sorted(journal_base.glob('attach-*/journal.json'),reverse=True):
            try:
                if path.is_symlink() or path.parent.is_symlink(): continue
                j=read_json(path)
                if j.get('root')!=str(root.resolve()) or j.get('version')!=1: continue
                if work is not None and (j.get('work')!=str(work.resolve()) or j.get('manifest_hash')!=sha((work/'manifest.json').read_bytes()).hex()): continue
                state=journal_state(db,root,j)
                result.append({'journal':str(path),'state':state,'recorded_state':j.get('state','unknown'),'count':len(j.get('records',[])),'created':path.parent.name})
            except (OSError,ValueError,KeyError,TypeError,AttributeError,sqlite3.Error):
                if work is None: result.append({'journal':str(path),'state':'needs-review','recorded_state':'unknown','count':0,'created':path.parent.name})
    return {'backups':result}

def record_event(command, outcome, elapsed):
    # No exception text, paths, pack names, hashes, process IDs, or sticker data.
    if command not in {'prepare','prepare-batch','attach','rollback','recovery','readiness','status','process-status'}: return
    try:
        folder=private_dir(APP)
        with open(folder/'diagnostic.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            path=folder/'Diagnostics.json'
            try: events=read_json(path)
            except (OSError,ValueError): events=[]
            if not isinstance(events,list): events=[]
            events=events[-99:]+[{'operation':command,'outcome':outcome,'elapsed_ms':max(0,int(elapsed*1000))}]
            write_json(path,events)
    except (OSError,ValueError,TypeError): pass

def diagnostics(root):
    report=readiness(root)
    try: events=read_json(APP/'Diagnostics.json')
    except (OSError,ValueError): events=[]
    # Rebuild allowlisted records, even if the local diagnostics file was altered.
    valid=[]
    if isinstance(events,list):
        for entry in events[-100:]:
            if not isinstance(entry,dict): continue
            if entry.get('operation') not in {'prepare','prepare-batch','attach','rollback','recovery','readiness','status','process-status'}: continue
            if entry.get('outcome') not in {'ok','failed'} or not isinstance(entry.get('elapsed_ms'),int): continue
            valid.append({k:entry[k] for k in ('operation','outcome','elapsed_ms')})
    report['recent_operations']=valid
    return report

def readiness(root):
    """Redacted diagnostic: no home paths, sticker hashes, media or database contents."""
    tools={}
    for n in ('ffmpeg','ffprobe','cwebp','img2webp'):
        try: tools[n]=bool(executable(n))
        except RuntimeError: tools[n]=False
    encoders=''
    if tools['ffmpeg']:
        try: encoders=run([executable('ffmpeg'),'-hide_banner','-encoders']).decode(errors='replace')
        except (RuntimeError,OSError,subprocess.TimeoutExpired): pass
    capabilities={'static':tools['cwebp'] or 'libwebp ' in encoders,'animated':tools['img2webp'] or 'libwebp_anim ' in encoders,'opus':'libopus ' in encoders,'preview':'libx264 ' in encoders and ' aac ' in encoders}
    schema='unavailable'
    try:
        with closing(connect(root)) as db: validate(db)
        schema='compatible'
    except (RuntimeError,sqlite3.Error,OSError):
        try: schema='incompatible or permission denied' if (root/'Sticker.sqlite').exists() else 'missing or permission denied'
        except OSError: schema='permission denied'
    return {'release':RELEASE,'python':'.'.join(map(str,sys.version_info[:3])),'tools':tools,'capabilities':capabilities,'schema':schema,'audio_directory':(root/'stickers/SoundStickerAudio').is_dir()}

def import_state(root,work):
    manifest=read_json(work/'manifest.json')
    with closing(connect(root)) as db:
        validate(db)
        ident=manifest['identifier']
        packs=db.execute('SELECT ZSTICKERPACKID FROM ZWACDABSTRACTSTICKERPACK WHERE ZNAME=? AND ZPUBLISHER=?',(manifest['name'],'Soundstick')).fetchall()
        matches=[p for p in packs if p[0] and (p[0]==ident or p[0].startswith(ident+'.'))]
        if not matches: return {'state':'waiting'}
        pairs=resolve_pack(db,root,manifest,work)
        return {'state':'ready','matched':len(pairs)}

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare'); p.add_argument('spec',type=Path); p.add_argument('output',type=Path)
    p=sub.add_parser('prepare-batch'); p.add_argument('spec',type=Path); p.add_argument('output',type=Path)
    p=sub.add_parser('status'); p.add_argument('work',type=Path,nargs='?')
    p=sub.add_parser('attach'); p.add_argument('work',type=Path); p.add_argument('--close-whatsapp',action='store_true')
    p=sub.add_parser('rollback'); p.add_argument('journal',type=Path); p.add_argument('--close-whatsapp',action='store_true')
    sub.add_parser('dependencies')
    sub.add_parser('readiness')
    sub.add_parser('diagnostics')
    p=sub.add_parser('import-state'); p.add_argument('work',type=Path)
    p=sub.add_parser('recovery'); p.add_argument('work',type=Path,nargs='?')
    sub.add_parser('process-status')
    p=sub.add_parser('preview-frame'); p.add_argument('image',type=Path); p.add_argument('frame',type=float); p.add_argument('output',type=Path)
    a=parser.parse_args()
    global ACTIVE_COMMAND
    ACTIVE_COMMAND=a.command
    if a.command=='prepare': result=prepare(a.spec,a.output)
    elif a.command=='prepare-batch': result=prepare_batch(a.spec,a.output)
    elif a.command=='status': result=status(a.root,a.work)
    elif a.command=='readiness': result=readiness(a.root)
    elif a.command=='diagnostics': result=diagnostics(a.root)
    elif a.command=='import-state': result=import_state(a.root,a.work)
    elif a.command=='recovery': result=recovery(a.root,a.work)
    elif a.command=='preview-frame':
        frame=preview_frame(a.image,a.frame)
        with a.output.open('xb') as f: f.write(base64.b64decode(frame['png']))
        result={'seek':frame['seek']}
    elif a.command=='process-status':
        processes=whatsapp_processes()
        result={'running':len(processes),'unidentified':sum(path is None for path in processes.values())}
    elif a.command in ('attach','rollback'):
        with exclusive_operation():
            shutdown=shutdown_whatsapp() if a.close_whatsapp else None
            result=attach(a.root,a.work) if a.command=='attach' else rollback(a.root,a.journal)
            if shutdown: result['shutdown']=shutdown
    else: result={n:executable(n) for n in ('ffmpeg','ffprobe','cwebp')}
    print(json.dumps(result))

if __name__=='__main__':
    ACTIVE_COMMAND=None; started=time.monotonic()
    try:
        main()
        if ACTIVE_COMMAND!='preview-frame': record_event(ACTIVE_COMMAND,'ok',time.monotonic()-started)
    except Exception as e:
        if ACTIVE_COMMAND!='preview-frame': record_event(ACTIVE_COMMAND,'failed',time.monotonic()-started)
        print(str(e),file=sys.stderr); sys.exit(1)
