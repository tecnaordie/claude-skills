"""beats.py song.wav                      -> 3-band onset table, fitted grid T(n)=t0+p*n
   beats.py song.wav ledger.csv fps       -> distance of every cut to the nearest measured onset
Needs numpy, scipy and soundfile."""
import sys, csv, numpy as np, soundfile as sf
from scipy import signal
HOP = 5e-3
def onsets(path):
    x, sr = sf.read(path, always_2d=True); m = x.mean(1); h = round(sr*HOP); out = {}
    for k, lo, hi in (('low', 30, 130), ('mid', 250, 2500), ('high', 5000, 12000)):
        s = signal.sosfilt(signal.butter(4, [lo, hi], 'band', fs=sr, output='sos'), m); n = len(s)//h
        e = np.log10(np.sqrt((s[:n*h].reshape(-1, h)**2).mean(1))+2e-3); a = np.convolve(e, np.ones(3)/3, 'same')
        d = np.zeros_like(a); d[4:] = a[4:]-a[:-4]; p, q = signal.find_peaks(np.maximum(d, 0), height=.12, distance=14)
        out[k] = (p*HOP-.01, q['peak_heights'])
    return out
def grid(t, w, lo=.35, hi=.9):
    """best period/phase for weighted onset times: maximise |sum w*exp(2pi i t/p)|"""
    P = np.arange(lo, hi, 2e-5); s = np.array([abs((w*np.exp(2j*np.pi*t/p)).sum()) for p in P]); p = P[s.argmax()]
    return p, (np.angle((w*np.exp(2j*np.pi*t/p)).sum())/(2*np.pi)*p) % p
if __name__ == '__main__':
    t = np.arange(40)*.6+.4; p, f = grid(t, np.ones(40)); assert abs(p-.6) < 1e-3 and min(abs(f-.4), .6-abs(f-.4)) < .02   # self-check
    O = onsets(sys.argv[1])
    if len(sys.argv) < 3:
        for k, (a, h) in O.items(): print(k, len(a), ' '.join(f'{x:.2f}:{y:.1f}' for x, y in zip(a, h)))
        print('grid period %.5f phase %.3f  (check half/double tempo by eye on the spectrogram)' % grid(*O['low']))
    else:
        al = np.sort(np.concatenate([a for a, _ in O.values()])); fps = float(sys.argv[3]); e = []
        for r in list(csv.DictReader(open(sys.argv[2], encoding='utf-8-sig')))[1:]:
            c = int(r['frame_in'])/fps; d = al[np.abs(al-c).argmin()]-c; e.append(d*fps)
            if abs(d*fps) > 3: print(f"shot {r['shot']} at {c:.2f}s beat {r['beat_in']}: nearest onset {d*fps:+.1f} fr ({r['transition']})")
        e = np.array(e); print(f'{len(e)} cuts, median |offset| {np.median(abs(e)):.1f} fr, within 2 fr {np.mean(abs(e)<=2):.0%}, within 3 fr {np.mean(abs(e)<=3):.0%}')
