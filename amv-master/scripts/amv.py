"""Ledger-driven AMV engine.  prep (retime + interpolate + upscale, cached per shot) -> render (GPU camera/FX/transitions).
All lengths are in units of output height, all times in frames, so 720p preview, 1080p and 4K are the same edit."""
import os
for _v in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'): os.environ.setdefault(_v, '12' if os.environ.get('AMV_FAST') else '4')      # before numpy and torch load
import subprocess as sp, numpy as np, json, hashlib, math, sys, os, csv, time
from pathlib import Path
import torch, torch.nn.functional as F
# model wrappers are not shipped (see README): put yours in scripts/backends or point AMV_BACKENDS at them
sys.path.insert(0, os.environ.get('AMV_BACKENDS') or str(Path(__file__).parent/'backends'))
FT = '12' if os.environ.get('AMV_FAST') else '4'
def ahead(gen, n=3):
    """run a generator n items ahead in a thread, so decoding overlaps the GPU work"""
    import queue, threading
    q = queue.Queue(n); end = object()
    def go():
        try:
            for x in gen: q.put(x)
            q.put(end)
        except BaseException as e: q.put(e)
    threading.Thread(target=go, daemon=True).start()
    while (x := q.get()) is not end:
        if isinstance(x, BaseException): raise x
        yield x
class Feed:
    """write frames to an encoder pipe from a thread, in order"""
    def __init__(s, pipe, n=4):
        import queue, threading
        s.p, s.q, s.err = pipe, queue.Queue(n), None; s.t = threading.Thread(target=s.go, daemon=True); s.t.start()
    def go(s):
        while (x := s.q.get()) is not None:
            if not s.err:
                try: s.p.stdin.write(x)
                except BaseException as e: s.err = e
    def write(s, x):
        if s.err: raise s.err
        s.q.put(x)
    def close(s):
        s.q.put(None); s.t.join()
        if s.err: raise s.err
        s.p.stdin.close(); assert s.p.wait() == 0
def gentle(threads=4, cores=0x3F):
    """below-normal priority and 6 of 12 logical CPUs for this process and every ffmpeg it starts, few CPU threads"""
    import ctypes, cv2
    if os.environ.get('AMV_FAST'): torch.cuda.set_per_process_memory_fraction(.6); torch.set_num_threads(12); cv2.setNumThreads(12); return      # full speed: normal priority, all CPUs
    k = ctypes.windll.kernel32; k.GetCurrentProcess.restype = ctypes.c_void_p; k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000); assert k.SetProcessAffinityMask(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.c_size_t(cores))
    torch.cuda.set_per_process_memory_fraction(.5); torch.set_num_threads(threads); cv2.setNumThreads(2)
def free_gb():
    """commit memory other programs have left, in GB"""
    import ctypes
    class M(ctypes.Structure): _fields_ = [('n', ctypes.c_ulong), ('load', ctypes.c_ulong)]+[(x, ctypes.c_ulonglong) for x in ('tp', 'ap', 'tc', 'ac', 'tv', 'av', 'x')]
    m = M(); m.n = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return m.ac/2**30
def rest(hot=76, cool=68, need=3.5):
    """give cached VRAM back, wait while the GPU is hot or the PC is short of memory (10 min at most)"""
    torch.cuda.empty_cache(); t0 = time.time()
    while free_gb() < need and time.time()-t0 < 600: time.sleep(5)
    T = lambda: float(sp.run(['nvidia-smi', '--query-gpu=temperature.gpu', '--format=csv,noheader'], stdout=sp.PIPE, text=True).stdout.split()[0])
    if T() > hot:
        while T() > cool: time.sleep(4)
SW = 64/27                      # picture aspect of the wide canvas (2.37:1)
M709 = 'in_color_matrix=bt709:in_range=tv:out_range=pc'

class Project:
    """src: name -> (path, fps, vf crop or '', (w,h) native picture). beat(n) -> seconds. kick(n) -> strength 0..1.3"""
    def __init__(s, src, beat, total, fps, audio, shots, kick, cache, sync=((.75, 1.), (2.5, 1.))):
        s.src, s.beat, s.total, s.fps, s.audio, s.kick, s.cache, s.sync = src, beat, total, fps, audio, kick, Path(cache), sync
        s.shots = shots; s.cache.mkdir(parents=True, exist_ok=True)
        for i, k in enumerate(shots):
            k['i'] = i
            k['f0'] = 0 if i == 0 else round(beat(k['n'])*fps)
            k['f1'] = total if i+1 == len(shots) else round(beat(shots[i+1]['n'])*fps)
            k['n1'] = (k['f1']/fps-beat(0))/(beat(1)-beat(0))
            p = k['pts']; k['anch'] = [(k['n'], p[0])]+[tuple(q) for q in p[1:-1]]+[(k['n1'], p[-1])]
    def src_times(s, k):
        from scipy.interpolate import PchipInterpolator
        x = [beat*1. for beat, _ in k['anch']]; y = [t for _, t in k['anch']]
        n = (np.arange(k['f0'], k['f1'])/s.fps-s.beat(0))/(s.beat(1)-s.beat(0))
        f = PchipInterpolator(x, y) if len(x) > 2 else (lambda q: np.interp(q, x, y))
        avg = abs(y[-1]-y[0])/max(1e-6, (x[-1]-x[0])*(s.beat(1)-s.beat(0)))
        if len(x) == 2 and k.get('ramp', s.kick(round(k['n'])) > .5) and avg < .97:      # one speed curve per shot: enter fast, settle into slow motion
            v0 = min(1/avg, 1.6); f = lambda q: (lambda u: y[0]+(y[1]-y[0])*(v0*u+(1-v0)*u*u))((q-x[0])/(x[1]-x[0]))
        return np.clip(f(np.clip(n, x[0], x[-1])), min(y), max(y))
    def check(s):
        """Ledger lint: continuity, speed <= 1x, no reused source window."""
        bad = 0; win = []
        for k in s.shots:
            d = k['f1']-k['f0']; t = s.src_times(k)
            v = np.diff(t).max()*s.fps if d > 1 else 0
            if d < 6: print('SHORT', k['i'], d); bad += 1
            if v > 1.06: print('FAST', k['i'], k['n'], round(v, 2)); bad += 1
            for q in win if not k.get('re') else []:
                o = min(q[2], t.max())-max(q[1], t.min())
                if q[0] == k['src'] and o > .08: print('REUSE', k['i'], q[3], round(o, 2)); bad += 1
            win.append((k['src'], t.min(), t.max(), k['i']))
        assert s.shots[0]['f0'] == 0 and all(a['f1'] == b['f0'] for a, b in zip(s.shots, s.shots[1:]))
        print(len(s.shots), 'shots,', bad, 'warnings'); return bad
    def scan(s):
        """list frame-difference jumps (native cuts, flicker) inside each shot's source window"""
        for k in s.shots:
            pa, fps, vf, _ = s.src[k['src']]; q = s.src_times(k)*fps; a = int(q.min()+1e-6)
            g = read(pa, a, int(math.ceil(q.max()-1e-6))-a+1, fps, vf, 240, 102).astype(np.int16)
            d = np.array([0]+[float(np.abs(g[i]-g[i-1]).mean()) for i in range(1, len(g))]); m = np.median(d[d > .3]) if (d > .3).any() else 0
            j = [(round((a+i)/fps, 3), round(d[i])) for i in range(1, len(g)) if d[i] > max(22, 3.2*m)]
            if j: print(k['i']+1, 'beat', k['n'], k['src'], k['pts'][0], k['pts'][-1], 'jumps', j[:8])
    def ledger(s, path):
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f); w.writerow('shot,frame_in,frame_out,time_in,beat_in,beats,source,src_in,src_out,speed,anchors,camera,transition,hits,letterbox,note'.split(','))
            for k in s.shots:
                d = (k['f1']-k['f0'])/s.fps; p = k['pts']
                w.writerow([k['i']+1, k['f0'], k['f1'], f"{k['f0']/s.fps:.3f}", k['n'], round(k['n1']-k['n'], 2), k['src'], p[0], p[-1],
                            f"{(p[-1]-p[0])/d:.2f}", ' '.join(f'{a}={b}' for a, b in p[1:-1]), k['cam'], k['tr'], k['hits'], k['bar'], k['note']])

def shot(n, src, pts, cam, tr='cut', hits=(), bar=0, note='', **kw):
    return dict(n=n, src=src, pts=pts, cam=cam, tr=tr, hits=hits, bar=bar, note=note, **kw)

def read(path, a, n, fps, vf, w, h):
    """n exact frames from source frame index a, BT.709 -> full range BGR."""
    q = ['ffmpeg', '-filter_threads', FT, '-threads', FT, '-v', 'error', '-ss', f'{max(0,(a-.5)/fps):.5f}', '-i', path, '-frames:v', str(n), '-vf',
         ','.join(x for x in (vf, f'scale={w}:{h}:{M709}:flags=lanczos') if x), '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
    b = np.frombuffer(sp.run(q, stdout=sp.PIPE, check=True).stdout, np.uint8)
    return b.reshape(-1, h, w, 3)

def writer(path, w, h, fps, args, audio=None, a0=0, dur=None):
    q = ['ffmpeg', '-filter_threads', FT, '-threads', FT, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-']
    if audio: q += ['-ss', f'{a0:.5f}', '-t', f'{dur:.5f}', '-i', audio, '-map', '0:v', '-map', '1:a', '-c:a', 'aac', '-b:a', '320k', '-ar', '48000']
    q += ['-vf', 'scale=in_range=pc:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd,format='+('yuv444p' if 'rext' in args else 'yuv420p')+',setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709',
          '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv', *args, '-movflags', '+faststart', path]
    return sp.Popen(q, stdin=sp.PIPE)

# ---------------------------------------------------------------- prep
_net = {}
def interp(a, b, t):
    if 'rife' not in _net:
        import rtx_motion as R; _net['rife'] = R.Motion('4.26')
    m = _net['rife']; h, w = a.shape[:2]; H, W = math.ceil(h/64)*64, math.ceil(w/64)*64
    if (m.h, m.w) != (H, W):
        m.h, m.w = H, W; m.div = torch.tensor([(W-1)/2, (H-1)/2], device='cuda')
        y, x = torch.meshgrid(torch.linspace(-1, 1, H, device='cuda'), torch.linspace(-1, 1, W, device='cuda'), indexing='ij')
        m.xy = torch.stack((x, y))[None]
    def pk(q): return F.pad(torch.from_numpy(q.copy()).cuda().permute(2, 0, 1)[None].flip(1).float()/255, (0, W-w, 0, H-h), mode='replicate').half()
    with torch.inference_mode():
        x, y = pk(a), pk(b)
        o = m.net(x, y, torch.full_like(x[:, :1], float(t)), m.div, m.xy, m.net.encode(x), m.net.encode(y))
        return (o[0, :, :h, :w].float().flip(0).permute(1, 2, 0).clamp(0, 1)*255).round().byte().cpu().numpy()

def upscale(img, W, H):
    """Real-ESRGAN anime: native 4x for ~1080p pictures, 2x for 1440p ones, blended 61/39 with bicubic, then reduced to W x H."""
    if 'up' not in _net:
        import rtx_up, rtx_quality; _net['up'] = rtx_up.Upscale(), rtx_quality.Anime()
    s = 4 if img.shape[0] < 1000 else 2; net = _net['up'][s == 4]
    with torch.inference_mode():
        x = torch.from_numpy(img).cuda().permute(2, 0, 1)[None].flip(1).half()/255
        y = F.pixel_shuffle(net.body(x), s)+F.interpolate(x, scale_factor=s, mode='nearest')
        y = .61*F.interpolate(y, size=(H, W), mode='bicubic', antialias=True, align_corners=False)+.39*F.interpolate(x, size=(H, W), mode='bicubic', align_corners=False)
        return (y[0].float().clamp(0, 1).flip(0).permute(1, 2, 0)*255).round().byte().contiguous().cpu().numpy()

TWO = ('whipL', 'whipR', 'whipU', 'whipD', 'blade', 'bladeR', 'iris', 'pupil', 'burn', 'soft', 'panels', 'matte', 'match', 'glitch', 'tail')
def handle(P, k, side, n, fast):
    """n extra live frames before/after a shot at its edge speed; prep() stops them at a native cut, so nothing leaks in."""
    t = P.src_times(k); m = min(6, len(t)-1); v = (t[m]-t[0])/m if side < 0 else (t[-1]-t[-1-m])/m
    q = np.arange(1, n+1)*v
    return prep(P, k, fast, np.maximum(t[0]-q[::-1] if side < 0 else t[-1]+q, 0), side)

def prep(P, k, fast, t=None, side=0):
    path, sfps, vf, (w, h) = P.src[k['src']]; t = P.src_times(k) if t is None else t
    key = hashlib.md5(json.dumps([k['src'], np.round(t, 4).tolist(), fast]+([side] if side else [])).encode()).hexdigest()[:12]
    out = P.cache/f"{'fast' if fast else 'uhd'}_{key}.mp4"; meta = out.with_suffix('.json')
    CW, CH = (1280, 540) if fast else (5120, 2160)
    if meta.exists(): return out, json.loads(meta.read_text())
    if fast: w, h = CW, CH
    x = t*sfps; T0 = P.src_times(k)*sfps if side else x; lo_, hi_ = x.min(), x.max()
    if side < 0: hi_ = max(hi_, T0[0])
    if side > 0: lo_ = min(lo_, T0[-1])
    a = int(lo_+1e-6); fr = read(path, a, int(math.ceil(hi_-1e-6))-a+1, sfps, vf, w, h)
    g = fr[:, ::8, ::8].astype(np.int16)
    d = [0]+[float(np.abs(g[i]-g[i-1]).mean()) for i in range(1, len(fr))]
    if side:                                                          # clamp the handle at the first jump away from the shot
        J = [i for i in range(1, len(fr)) if d[i] > 24]
        x = np.clip(x, a+(max(J, default=0) if side < 0 else 0), a+(min(J, default=len(fr))-1 if side > 0 else len(fr)-1))
    u = [i for i in range(len(fr)) if i == 0 or d[i] > .35]           # drop held frames (2D on 2s/3s)
    G = max(3, round(sfps*.09))                                        # a hold stays a hold: move only in its last ~90 ms
    tmp = str(out)+'.part.mp4'
    args = ['-c:v', 'h264_nvenc', '-preset', 'p1', '-qp', '16'] if fast else ['-c:v', 'hevc_nvenc', '-preset', 'p4', '-rc', 'constqp', '-qp', '14', '-profile:v', 'rext']
    p = Feed(writer(tmp, CW, CH, P.fps, args)); lum = []; last = None; near = 0
    import cv2
    for q in x-a:
        j = max(i for i, v in enumerate(u) if v <= q+1e-4); A = u[j]; B = u[j+1] if j+1 < len(u) else A
        s = max(A, B-G); c = 0. if B == A else min(max((q-s)/(B-s), 0), 1)
        if B > A and float(np.abs(g[A]-g[B]).mean()) > 38: c = float(c > .5); near += 1   # native cut / smear: never morph
        c = round(c, 3)
        if (A, B, c) != last:
            if c < .04: im = fr[A]
            elif c > .96: im = fr[B]
            elif fast: im = cv2.addWeighted(fr[A], 1-c, fr[B], c, 0)
            else: im = interp(fr[A], fr[B], c)
            if not fast: im = upscale(im.copy(), CW, CH)
            last = (A, B, c)
        p.write(im.tobytes())
        if len(lum) % 4 == 0: y = im[::16, ::16]@np.array([.07, .72, .21]); keep = np.percentile(y, [50, 95, 99])
        lum.append(keep)
    p.close(); os.replace(tmp, out)
    m = dict(p=np.median(lum, 0).round(2).tolist(), near=near, n=len(t)); meta.write_text(json.dumps(m)); return out, m

# ---------------------------------------------------------------- render
TR = dict(cut=(0, 0), whipL=(7, 11), whipR=(7, 11), whipU=(7, 11), whipD=(7, 11), punch=(6, 11), pull=(6, 11), match=(10, 13), slam=(14, 12), tail=(11, 13), pupil=(14, 8), spin=(6, 11), spinR=(6, 11), flash=(0, 9),
          glitch=(3, 6), blade=(4, 9), bladeR=(4, 9), iris=(8, 6), burn=(12, 14), soft=(16, 16), panels=(6, 8), matte=(12, 6), dip=(12, 14), black=(4, 6))

class R:
    def __init__(s, P, H, fast):
        s.P, s.H, s.W, s.fast = P, H, H*16//9, fast; dev = 'cuda'
        y, x = torch.meshgrid((torch.arange(s.H, device=dev)+.5)/s.H-.5, ((torch.arange(s.W, device=dev)+.5)/s.H-.5*16/9), indexing='ij')
        s.g = torch.stack((x, y), -1); s.r = (x*x+y*y).sqrt(); s.N = 14 if H < 1080 else 20 if H < 2000 else 28
        torch.manual_seed(7); s.noise = F.interpolate(torch.rand(1, 1, 7, 12, device=dev), size=(s.H, s.W), mode='bicubic')[0, 0].clamp(0, 1)
        fine = F.interpolate(torch.rand(1, 1, 40, 71, device=dev), size=(s.H, s.W), mode='bicubic')[0, 0].clamp(0, 1)
        s.noise = .85*s.noise+.15*fine; s.prev = None; s.bar = 0.
        s.vig = (1-.22*(s.r/1.02).pow(3)).clamp(0, 1)
    # --- sampling
    def view(s, tex, z, cx, cy, rot=0, ox=0, oy=0, bx=0, by=0, bz=0, br=0, rgb=0, disp=None, free=False):
        """bx,by,bz,br: blur extent (translation / log-zoom / radians). rgb: channel offset along x."""
        n = 1 if max(abs(bx), abs(by), abs(bz), abs(br)) < .002 else s.N*(2 if max(abs(bx), abs(by)) > .15 else 1)
        def cen(c, size, half): return size/2 if 2*half >= size else min(max(c*size, half), size-half)
        X, Y = (cx*SW, cy) if free else (cen(cx, SW, 8/9/z), cen(cy, 1, (.5-.125*s.bar)/z)); g = s.g if disp is None else s.g+disp; acc = 0; tex = tex.float()      # fp16 sampling coordinates quantise to >1 px at 4K: stair-stepped edges
        for i in range(n):
            u = 0 if n == 1 else i/(n-1)-.5; zz = z*math.exp(bz*u); a = rot+br*u; c, q = math.cos(a)/zz, math.sin(a)/zz
            px = g[..., 0]*c+g[..., 1]*q+X+(ox+bx*u)/z; py = -g[..., 0]*q+g[..., 1]*c+Y+(oy+by*u)/z
            G = torch.stack((px*2/SW-1, py*2-1), -1)[None]
            if rgb and abs(rgb) > .0004:
                e = 2*rgb/SW/z; o = torch.tensor([1., 0.], device='cuda')*e
                smp = torch.cat([F.grid_sample(tex[:, ch:ch+1], G+(1-ch)*o, mode='bilinear', padding_mode='reflection', align_corners=False) for ch in range(3)], 1)
            else: smp = F.grid_sample(tex, G, mode='bicubic' if n == 1 and s.H > 1100 else 'bilinear', padding_mode='reflection', align_corners=False)
            acc = acc+smp[0].float().clamp(0, 1)
        return acc/n
    def cam(s, k, f):
        c = k['cam']; u = min(max((f-k['f0'])/max(1, k['f1']-k['f0']-1), 0), 1)
        if c[0] == 'step':                                          # ('step', (n,z,cx,cy), ...) hard re-frames on hits
            z, x, y = [q[1:] for q in c[1:] if round(s.P.beat(q[0])*s.P.fps) <= max(f, k['f0'])][-1]; return z*(1+.05*u), x, y
        a, b = c[:3], c[3:] or c[:3]; b = tuple(b)+tuple(a[len(b):])
        e = 1-(1-u)**1.7; z, x, y = (p+(q-p)*e for p, q in zip(a, b)); return max(z, 1-.25*s.bar), x, y
    # --- beat-driven motion: returns zoom gain, shake x/y, rgb, plus ripple/flash/glitch
    def beatfx(s, k, f):
        P = s.P; n = (f/P.fps-P.beat(0))/(P.beat(1)-P.beat(0)); z = sx = sy = rgb = fl = gl = ro = 0.; rip = None; hero = k.get('hero')
        for m in (math.floor(n), math.floor(n)-1):
            v = P.kick(m)*(.4 if hero else 1)
            if v:
                d = f-round(P.beat(m)*P.fps)
                if d >= 0:
                    e = v*(1.35 if m % 4 == 0 else 1)*math.exp(-d/5.5); z += .032*e
                    if v >= .6: sx += .0045*e*math.sin(d*1.9+m*2.4); sy += .0065*e*math.cos(d*1.6+m); rgb += .0016*e
            if v >= .9:
                for q, w in P.sync:
                    if m % 4 == int(q):
                        d = f-round(P.beat(m+q % 1)*P.fps)
                        if d >= 0: w = w*(.4 if hero else 1)*math.exp(-d/4); z += .016*w; rgb += .0014*w
        for h in k['hits']:
            d = f-round(P.beat(h[0])*P.fps); a = h[2] if len(h) > 2 else 1
            if d < 0: continue
            e = math.exp(-d/5)*a
            if h[1] == 'zoom': z += .11*e
            elif h[1] == 'rgb': rgb += .009*e
            elif h[1] == 'shake': sx += .016*e*math.sin(d*2.1); sy += .02*e*math.cos(d*1.8); ro += .022*e*math.sin(d*1.5+1); z += .04*e
            elif h[1] == 'flash': fl += .38*math.exp(-d/3)*a
            elif h[1] == 'glitch' and d < 6: gl = max(gl, a*(1-d/6)); rgb += .006*e
            elif h[1] == 'ripple' and d < 26: rip = (d/26, a, h[3] if len(h) > 3 else (0, 0))
        return z, sx, sy, rgb, fl, gl, rip, ro
    def slices(s, amp, seed):
        q = np.random.default_rng(seed); off = q.uniform(-1, 1, 26)*(q.random(26) < .45)*amp
        row = torch.tensor(off, device='cuda', dtype=torch.float32)
        idx = ((s.g[..., 1]+.5)*26).long().clamp(0, 25); d = torch.zeros_like(s.g); d[..., 0] = row[idx]; return d
    def side(s, k, tex, f, **m):
        """one shot through its own camera + beat FX + transition motion m"""
        z, cx, cy = m.pop('cam', None) or s.cam(k, f); g, sx, sy, rgb, fl, gl, rip, ro = s.beatfx(k, f); m['rot'] = m.get('rot', 0)+ro; disp = m.pop('disp', None)
        if gl: q = s.slices(.09*gl, f//2); disp = q if disp is None else disp+q
        if rip:
            u, a, (rx, ry) = rip; r = ((s.g[..., 0]-rx)**2+(s.g[..., 1]-ry)**2).sqrt()
            w = torch.exp(-((r-u*1.35)/.09)**2)*.05*a*(1-u)*(r/.3).clamp(0, 1)**2; dv = s.g-torch.tensor([rx, ry], device='cuda')
            q = -dv/(r[..., None]+1e-3)*w[..., None]; disp = q if disp is None else disp+q
        im = s.view(tex, z*(1+g)*m.pop('z', 1), cx, cy, ox=sx+m.pop('ox', 0), oy=sy+m.pop('oy', 0), rgb=rgb+m.pop('rgb', 0), disp=disp, **m)
        L = k['lift']; im = im.clamp(0, 1); im = im*L/(1+im*(L-1)); return im+min(fl, .9)*.75*(1-im)*(.35+im)          # screen-style flash: faces keep detail
    # --- transitions
    def frame(s, f, k, tex, A=None, ta=None, B=None, tb=None):
        """k current shot. A,ta: previous shot + its last frame. B,tb: next shot + its first frame."""
        def smooth(x): x = min(max(x, 0), 1); return x*x*(3-2*x)
        nxt = B is not None and f >= B['f0']-TR[B['tr']][0]; inn = A is not None and f < k['f0']+TR[k['tr']][1]
        if nxt: own, t, d = B, B['tr'], f-B['f0']; a, b = TR[t]
        elif inn: own, t, d = k, k['tr'], f-k['f0']; a, b = TR[t]
        else: return s.side(k, tex, f)
        s_ = -1 if t in ('whipL', 'whipU', 'spinR', 'bladeR') else 1
        u = (d+a+1)/(a+1) if d < 0 else 0; v = 1-d/b if d >= 0 and b else 0
        if t == 'punch': return s.side(k, tex, f, z=1+.75*u**3, bz=.42*u*u, rgb=.008*u) if d < 0 else s.side(k, tex, f, z=1-.3*v**4, bz=.36*v**3, rgb=.008*v*v)
        if t == 'pull': return s.side(k, tex, f, z=1-.22*u**3, bz=.3*u*u) if d < 0 else s.side(k, tex, f, z=1+.95*v**4, bz=.4*v**3, rgb=.008*v*v)
        if t[:4] == 'spin':
            return (s.side(k, tex, f, rot=s_*.75*u**3, z=1+.45*u, br=.42*u*u) if d < 0 else s.side(k, tex, f, rot=-s_*.55*v**3, z=1+.4*v**1.5, br=.34*v*v))
        if t == 'flash': im = s.side(k, tex, f, z=1+.05*v**2); q = .55*v**2.4; return im+(1-im)*q*torch.tensor([1., .86, .9], device='cuda')[:, None, None]
        if t == 'slam':                                             # pre-drop: breathe out, rush to the eyes, 4 black frames, slam in
            if d >= 0: return s.side(k, tex, f, z=1+.6*v**5, bz=.4*v**4, rgb=.012*v**3)
            q = (d+a+1)/(a-3); return s.side(k, tex, f, z=1-.05*math.sin(math.pi*min(q*1.6, 1))+.55*max(q-.55, 0)**2/.2, bz=.3*max(q-.55, 0)) if d < -4 else torch.zeros_like(s.g[..., 0]).expand(3, -1, -1)
        if t == 'match':                                            # graphic match: both cameras fly to the same shape at the same screen spot
            (ax, ay, az), (bx, by, bz), q = own['match'][0], own['match'][1], (list(own['match'][2:]) or [(0, 0)])[0]; e = u**2.6 if d < 0 else v**2.8
            def fly(K, fx, fy, fz, e):
                z, cx, cy = s.cam(K, f); hx, hy = 8/9/z, (.5-.125*s.bar)/z
                cx = min(max(cx*SW, hx), SW-hx)/SW if hx*2 < SW else .5; cy = min(max(cy, hy), 1-hy) if hy < .5 else .5
                return z*(fz/z)**e, cx+(fx-q[0]/fz/SW-cx)*e, cy+(fy-q[1]/fz-cy)*e
            w = 2.6*u**1.6/(a+1) if d < 0 else 2.8*v**1.8/b; mix = smooth((d+3.5)/6)
            A_, B_ = ((k, tex), (B, tb)) if d < 0 else ((A, ta), (k, tex)); im = 0
            if mix < 1: im = im+(1-mix)*s.side(*A_, f, cam=fly(A_[0], ax, ay, az, e if d < 0 else 1.), bz=abs(math.log(az/s.cam(A_[0], f)[0]))*w*1.3, free=True)
            if mix > 0: im = im+mix*s.side(*B_, f, cam=fly(B_[0], bx, by, bz, e if d >= 0 else 1.), bz=abs(math.log(bz/s.cam(B_[0], f)[0]))*w*1.3, free=True)
            return im
        if t == 'dip': return s.side(k, tex, f)*(smooth(1-u) if d < 0 else smooth(d/b))
        if t == 'black': return s.side(k, tex, f)*(1-u if d < 0 else 1.)
        if t == 'glitch':
            e = u if d < 0 else v; im = s.side(k, tex, f, disp=s.slices(.2*e, f), rgb=.014*e, z=1+.06*e); o = (B, tb) if d < 0 else (A, ta)
            q = np.random.default_rng(f*3+1).random(26) < .38*e
            row = torch.tensor(q, device='cuda')[((s.g[..., 1]+.5)*26).long().clamp(0, 25)]
            return torch.where(row, s.side(*o, f, rgb=.02*e), im) if q.any() else im
        # two-picture transitions
        KA, TA, KB, TB = (k, tex, B, tb) if d < 0 else (A, ta, k, tex); p = (d+a+1)/(a+b+1); x, y = s.g[..., 0], s.g[..., 1]
        if t[:4] == 'whip':                                         # film-strip whip: B hangs on A's edge, same speed on both sides of the cut
            ho = t[-1] in 'LR'; W = 16/9 if ho else 1.; pos, vel = (.5*u**2.6, 1.3*u**1.6/(a+1)) if d < 0 else (1-.5*v**3.6, 1.8*v**2.6/b); vel *= .9*W; o_, b_ = ('ox', 'bx') if ho else ('oy', 'by')
            m = ((pos*W-W/2-s_*(x if ho else y))/max(vel, .004)+.5).clamp(0, 1); im = 0; e = vel/(.1625*W)
            if pos < .999 and bool((m < 1).any()): im = im+(1-m)*s.side(KA, TA, f, rgb=.004*e, **{o_: -s_*pos*W, b_: vel})
            if bool((m > 0).any()): im = im+m*s.side(KB, TB, f, rgb=.004*e, **{o_: s_*(1-pos)*W, b_: vel})
            return im
        if t[:5] == 'blade':                                        # diagonal cut: slash line, halves slide apart, B behind
            nx, ny = .42*s_, .907; dist = x*nx+y*ny; e = smooth((p-.18)/.82)**1.6*1.25
            ib = s.side(KB, TB, f, z=1.16-.16*smooth(p)); im = ib; tx, ty = ny, -nx
            for sg in (-1, 1):
                ia = s.side(KA, TA, f, disp=torch.tensor([-(sg*nx*e*.75+sg*tx*e*.35), -(sg*ny*e*.75+sg*ty*e*.35)], device='cuda').float()); im = torch.where((dist*sg > e*.75), ia, im)
            line = torch.exp(-(((dist.abs()-e*.75)/(.004+.012*(1-p))).pow(2)))*(1-p)*1.4
            head = ((x*tx+y*ty)*1. < -1+2.6*min(1, p/.22)).float(); return im+line*head*torch.tensor([1., .93, .95], device='cuda')[:, None, None]
        if t == 'pupil':                                            # fly into the eye of A, B is revealed inside the pupil
            (ax, ay), z0 = own['eye'], s.cam(KA, f)[0]; e = p**2.2; zz = z0*(6/z0)**e; hx = 8/9/z0; c0 = min(max(s.cam(KA, f)[1]*SW, hx), SW-hx)/SW; c1 = min(max(s.cam(KA, f)[2], .5/z0), 1-.5/z0)
            c = (zz, c0+(ax-c0)*smooth(p*1.6), c1+(ay-c1)*smooth(p*1.6)); vel = 2.2*p**1.2*math.log(6/z0)/(a+b+1); r = (((x-(ax-c[1])*SW*zz)/.8)**2+(y-(ay-c[2])*zz)**2).sqrt()
            R0 = .012*zz/z0*2+1.9*max(0, p-.45)**2*3.3; m = ((R0-r)/(.02+.03*p)).clamp(0, 1)*min(1, p*4); ib = s.side(KB, TB, f, z=1.5-.5*smooth(p), bz=.15*(1-p))
            return s.side(KA, TA, f, cam=c, bz=vel*1.2, free=True)*(1-m)+ib*m+torch.exp(-((r-R0)/.02)**2)*.25*(1-p)
        if t == 'tail':                                             # signature wipe: a dark tail whips across the lens, A in front of it, B behind
            X_ = (2.6*smooth(p)-1.3)*s_; vel = 2.6*6*p*(1-p)/(a+b+1); q = y*2.6+1.2-p*2.4; mid = X_+.24*torch.sin(q)-.16*y*s_; wd = .13+.07*torch.sin(y*1.7+p*3)
            u_ = (x-mid)/wd; soft_ = .05+vel*2.2; m = torch.sigmoid(-u_*s_/soft_*2); body = (torch.sigmoid((1-u_.abs())/soft_*2.2)).clamp(0, 1)
            sheen = torch.exp(-((u_+.45)/(.22+vel))**2)*.42+torch.exp(-((u_-.8)/(.12+vel*.6))**2)*.3
            col = torch.tensor([.035, .035, .06], device='cuda')[:, None, None]+sheen*torch.tensor([.75, .3, .55], device='cuda')[:, None, None]
            ia = s.side(KA, TA, f, ox=-.10*s_*p, bx=vel*.5); ib = s.side(KB, TB, f, ox=.12*s_*(1-p)**2, bx=vel*.5*(1-p), z=1.06-.06*p)
            return (ia*(1-m)+ib*m)*(1-body)+col*body
        if t == 'iris':                                             # refracting lens opens from k['at']
            ax, ay = own.get('at', (0, 0)); r = ((x-ax)**2+(y-ay)**2).sqrt(); R0 = 1.9*smooth(p)**1.7; e = torch.exp(-((r-R0)/.075)**2)
            dv = (s.g-torch.tensor([ax, ay], device='cuda').float())/(r[..., None]+1e-3)*e[..., None]*.13
            m = ((R0-r)/.006).clamp(0, 1); im = s.side(KA, TA, f, disp=dv, z=1+.1*p)*(1-m)+s.side(KB, TB, f, disp=-dv, rgb=.01*(1-p), z=1.12-.12*p)*m
            return im+(torch.exp(-((r-R0)/.012)**2)*.55*(1-p))
        if t in ('burn', 'soft'):
            ia, ib = s.side(KA, TA, f, z=1+.05*p), s.side(KB, TB, f, z=1.05-.05*p)
            if t == 'soft': q = smooth(p); return ia*(1-q)+ib*q
            key = .74*(x*-s_/(16/9)+.5)+.2*s.noise+.06*(1-ia.mean(0)); th = smooth(p)*1.25-.12; m = ((th-key)/.03+.5).clamp(0, 1); glow = (torch.exp(-((key-th)/.018)**2)+.35*torch.exp(-((key-th)/.07)**2))*math.sin(math.pi*p)
            return ia*(1-m)+ib*m+glow*torch.tensor([1., .3, .34], device='cuda')[:, None, None]*.9
        if t == 'panels':
            ia, im = s.side(KA, TA, f), None; idx = ((x/(16/9)+.5)*5).long().clamp(0, 4)
            e = torch.tensor([smooth((p*1.75-i*.17)) for i in (2, 0, 3, 1, 4)], device='cuda').float()[idx]; sg = torch.tensor([1., -1, 1, -1, 1], device='cuda')[idx]
            dsp = torch.zeros_like(s.g); dsp[..., 1] = sg*(1-e)*.55; ib = s.side(KB, TB, f, disp=dsp); m = ((y*sg+.5) < e*1.001)
            edge = torch.exp(-(((y*sg+.5)-e)/.006)**2)*(1-p)*(e < .999); return torch.where(m, ib, ia)+edge*.7
        if t == 'matte':                                            # B's subject walks in over A, background arrives on the beat
            ia = s.side(KA, TA, f, z=1+.06*max(u, 1 if d >= 0 else 0), bz=.02)
            q = 1-smooth(u)if d < 0 else 0; mot = dict(z=1+.22*q, ox=own.get('from', .5)*q**2*-1, bx=.12*q)
            ib = s.side(KB, TB, f, **mot)
            if d >= 0: return ib
            m = s.view(own['mask'][min(d+a, len(own['mask'])-1)], *( (lambda c: (c[0]*mot['z'], c[1], c[2]))(s.cam(KB, f))), ox=mot['ox'], bx=mot['bx'])[:1].clamp(0, 1)*min(1, u*2.5)
            return ia*(1-.35*u)*(1-m)+ib*m
        raise KeyError(t)
    # --- finish
    def finish(s, im, k, bar, f, gr):
        if k.get('trail') and s.prev is not None and f-k['f0'] > 2: im = torch.maximum(im, s.prev*k['trail'])
        s.prev = im.clone() if k.get('trail') else None
        lo = F.interpolate(im[None], size=(s.H//6, s.W//6), mode='area'); q = (lo-.62).clamp(0)
        kx = torch.exp(-torch.linspace(-2.2, 2.2, 31, device='cuda')**2); kx = kx/kx.sum(); w = kx[None, None].repeat(3, 1, 1)
        st = max(1, s.H//720)
        q = F.conv2d(F.pad(q, (15*st, )*4, mode='reflect'), w[:, :, None], groups=3, dilation=st); q = F.conv2d(q, w[..., None], groups=3, dilation=st)
        im = im+(.75 if k.get('hero') else .38)*F.interpolate(q, size=(s.H, s.W), mode='bilinear')[0]
        if k['tr'] == 'slam' and 0 <= f-k['f0'] < 26:                   # anamorphic streak on a drop hit
            e = math.exp(-(f-k['f0'])/7); l = (lo-.7).clamp(0).mean(1, keepdim=True); kw = torch.exp(-torch.linspace(-4, 4, 161, device='cuda').abs()); st2 = max(1, s.H//1080)
            l = F.conv2d(F.pad(l, (80*st2, 80*st2, 0, 0)), (kw/kw.sum())[None, None, None], dilation=(1, st2)); im = im+1.1*e*F.interpolate(l, size=(s.H, s.W), mode='bilinear')[0]*torch.tensor([.75, .55, 1.], device='cuda')[:, None, None]
        sat, sh, hi = gr; Y = im[0]*.21+im[1]*.72+im[2]*.07; ch = (im.amax(0)-im.amin(0))/(im.amax(0)+.02); im = Y+(im-Y)*(1+(sat*k.get('sat', 1)-1)*(1-ch) if sat*k.get('sat', 1) > 1 else sat*k.get('sat', 1))
        im = Y+(im-Y)*(1-.16*((ch-.8)/.2).clamp(0, 1)*(Y*4).clamp(0, 1))      # neon keeps shape instead of clipping a channel
        T = lambda c: torch.tensor(c, device='cuda').float()[:, None, None]
        im = im+T(sh)*(1-Y).clamp(0, 1)**3*(Y > .001)+T(hi)*Y.clamp(0, 1)**2
        im = im.clamp(0, 1.4); im = torch.where(im > .85, .85+.15*torch.tanh((im-.85)/.15), im)*s.vig
        n = torch.randn(1, 1, s.H//(2 if s.H > 1100 else 1), s.W//(2 if s.H > 1100 else 1), device='cuda'); im = im+F.interpolate(n, size=(s.H, s.W), mode='bilinear')[0]*.008
        if bar > .001: im = im*(s.g[..., 1].abs() < .5-.125*bar)
        return (im.clamp(0, 1).flip(0).permute(1, 2, 0)*255).round().byte().contiguous().cpu().numpy()

def frames_of(P, k, fast, base=None, cnt=None):
    path, m = base or k['base']; w, h = (1280, 540) if fast else (5120, 2160) if P.H > 1100 else (round(P.H*SW/2)*2, P.H)      # let ffmpeg downscale: less pipe traffic
    q = ['ffmpeg', '-filter_threads', FT, '-threads', FT, '-v', 'error', '-hwaccel', 'cuda', '-i', str(path), '-vf', f'scale={w}:{h}:{M709}:flags=area', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    p = sp.Popen(q, stdout=sp.PIPE, bufsize=0); n = w*h*3
    try:
        for _ in range(cnt or k['f1']-k['f0']):
            b = bytearray(n); mv = memoryview(b); got = 0
            while got < n:
                r = p.stdout.readinto(mv[got:]); assert r, f"short cache {path}"; got += r
            yield torch.frombuffer(b, dtype=torch.uint8).cuda().view(h, w, 3).permute(2, 0, 1)[None].half()/255
    finally:
        p.kill(); p.stdout.close(); p.wait()

def masks(P, B, fast):
    """subject mattes for the frames before a 'matte' cut, cached on disk (BiRefNet needs several GB, so run it in the prep process)"""
    import cv2
    n = TR['matte'][0]; h = handle(P, B, -1, n, fast); f = h[0].with_suffix('.mask.npy')
    if not f.exists():
        _net.clear(); torch.cuda.empty_cache()
        from rtx_quality import mask_model; mm = _net['matte'] = _net.get('matte') or mask_model('birefnet-general-lite')
        np.save(f, np.stack([(cv2.GaussianBlur(mm((q[0].float().permute(1, 2, 0)*255).byte().cpu().numpy()[..., ::-1]), (0, 0), 2.5)*255).round().clip(0, 255).astype(np.uint8) for q in frames_of(P, B, fast, h, n)]))
        del mm; _net.clear()
    return [torch.from_numpy(m).cuda().half()[None, None].repeat(1, 3, 1, 1)/255 for m in np.load(f)]      # sampled with normalised coordinates, so 1080p is enough

def render(P, out, H, fast=False, f0=0, f1=None, grade=lambda n: (1.05, (0, 0, 0), (0, 0, 0)), enc=None, jpg=None):
    """jpg: dict frame->path, dumps stills instead of writing a video."""
    f1 = f1 or P.total; P.H = H; S = [k for k in P.shots if k['f1'] > f0-20 and k['f0'] < f1+20]; s = R(P, H, fast)
    for k in S:
        k['base'] = prep(P, k, fast); fast or rest(); p95 = max(k['base'][1]['p'][1]/255, .02); T = k.get('p95', .62)
        k['lift'] = min(max(T*(1-p95)/(p95*(1-T)), 1.), k.get('maxlift', 2.2))*k.get('gain', 1)
        print('\rprep', k['i']+1, len(P.shots), end='', flush=True)
    print()
    import cv2; pipe = None
    def first(k):
        g = frames_of(P, k, fast); t = next(g); g.close(); return t
    last = None; bar = float(S[0]['bar'])
    if not jpg: pipe = Feed(writer(out, s.W, H, P.fps, enc, P.audio, f0/P.fps, (f1-f0)/P.fps))
    for j, k in enumerate(S):
        fast or rest(); B = S[j+1] if j+1 < len(S) else None; tb = [first(B)] if B else None
        if B and B['tr'] in TWO: n = TR[B['tr']][0]; tb = list(frames_of(P, B, fast, handle(P, B, -1, n, fast), n))
        if B and B['tr'] == 'matte': B['mask'] = masks(P, B, fast)
        for i, tex in enumerate(ahead(frames_of(P, k, fast))):
            f = k['f0']+i; bar += (k['bar']-bar)*(.8 if k['tr'] == 'slam' else .16 if k['bar'] < bar else .09); s.bar = bar
            if f0 <= f < f1 and (not jpg or f in jpg or k.get('trail')):
                A = S[j-1] if j else None; ha = last and last[min(i, len(last)-1)]; hb = tb and tb[min(max(f-k['f1']+len(tb), 0), len(tb)-1)]
                im = s.frame(f, k, tex, A, ha, B, hb)
                im = s.finish(im, k, bar, f, grade((f/P.fps-P.beat(0))/(P.beat(1)-P.beat(0))))
                if jpg:
                    if f in jpg: cv2.imwrite(str(jpg[f]), im, [1, 90])
                else: pipe.write(im)
            keep = tex
        last = [keep]; k.pop('mask', None)
        if B and B['tr'] in TWO: n = TR[B['tr']][1]; last = list(frames_of(P, k, fast, handle(P, k, 1, n, fast), n))
        print('\rshot', k['i']+1, '/', len(P.shots), end='', flush=True)
    if pipe: pipe.close()
    print(' done', out)

def render_parts(P, out, H, beats, fast=False, grade=None, enc=None, pdir=None, pause=0, only=None):
    """Render section by section (cuts at the shot boundaries nearest to `beats`), join without re-encoding, mux the song once.
    pdir: also write partNN.mp4 with its piece of the song, for viewing. pause: seconds between parts. only: 1-based parts to make, then stop.
    Part names are a hash of everything that shapes them, so after a fix only the affected parts render again."""
    import inspect
    if os.path.exists(out): raise FileExistsError(out+' exists: pick a new version name')
    F0 = [k['f0'] for k in P.shots]; cuts = sorted({0, P.total} | {min(F0, key=lambda f: abs(f-round(P.beat(b)*P.fps))) for b in beats}); parts = []
    code = Path(__file__).read_text(encoding='utf8')+inspect.getsource(grade)+inspect.getsource(P.kick)
    for num, (a, b) in enumerate(zip(cuts, cuts[1:]), 1):
        if only and num not in only: continue
        S = [{q: v for q, v in k.items() if q not in ('base', 'mask', 'lift', 'i')} for k in P.shots if k['f1'] > a-20 and k['f0'] < b+20]
        f = P.cache/f"part_{H}_{a:05d}_{b:05d}_{hashlib.md5(json.dumps([S, enc, fast, code], default=str).encode()).hexdigest()[:10]}.mp4"
        if not f.exists():
            tmp = str(f)+'.part.mp4'; audio, P.audio = P.audio, None
            try: render(P, tmp, H, fast, a, b, grade, enc)
            finally: P.audio = audio
            os.replace(tmp, f); time.sleep(pause)
        assert count(f) == b-a, (f, count(f), b-a); parts.append(f); print('part', num, '/', len(cuts)-1, a, b, flush=True)
        if pdir:
            os.makedirs(pdir, exist_ok=True); w = f'{pdir}/part{num:02d}.mp4'
            sp.run(['ffmpeg', '-filter_threads', FT, '-threads', FT, '-y', '-v', 'error', '-i', str(f), '-ss', f'{a/P.fps:.6f}', '-t', f'{(b-a)/P.fps:.6f}', '-i', P.audio, '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '320k', '-movflags', '+faststart', w+'.tmp.mp4'], check=True); os.replace(w+'.tmp.mp4', w); print('ready', w, flush=True)
    if only: return
    lst = P.cache/'join.txt'; lst.write_text(''.join(f"file '{f.as_posix()}'\n" for f in parts), encoding='utf8')
    sp.run(['ffmpeg', '-filter_threads', FT, '-threads', FT, '-v', 'error', '-n', '-f', 'concat', '-safe', '0', '-i', str(lst), '-i', P.audio, '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '320k',
            '-t', f'{P.total/P.fps:.6f}', '-movflags', '+faststart', out], check=True)
    pts = sorted(float(x.split(',')[0]) for x in sp.run(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', out], stdout=sp.PIPE, text=True, check=True).stdout.split())
    d = np.diff(pts); assert len(pts) == P.total and abs(d-1/P.fps).max() < 1e-3, ('bad join', len(pts), P.total, d.min(), d.max())
    print('joined', out, len(pts), 'frames, first pts', pts[0], 'seams', cuts[1:-1])

def count(f):
    return int(sp.run(['ffprobe', '-v', 'error', '-select_streams', 'v', '-count_packets', '-show_entries', 'stream=nb_read_packets', '-of', 'csv=p=0', str(f)], stdout=sp.PIPE, text=True, check=True).stdout.strip().strip(','))
