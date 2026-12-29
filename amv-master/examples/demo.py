"""A 6-shot edit of generated test footage. No copyrighted material.
python examples/demo.py          720p preview, no models needed
python examples/demo.py --full   1080p60 with RIFE, Real-ESRGAN and BiRefNet"""
import subprocess as sp
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent/'scripts'))
import amv

WORK = ROOT/'out'
FULL = '--full' in sys.argv
WORK.mkdir(exist_ok=True)
FPS, BPM, BEATS = 60, 128, 16
BEAT = 60/BPM


def ffmpeg(*args):
    sp.run(['ffmpeg', '-y', '-v', 'error', *args], check=True)


def source(name, lavfi):
    path = WORK/(name+'.mp4')
    if not path.exists():
        ffmpeg('-f', 'lavfi', '-i', lavfi, '-t', '8', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-crf', '14', str(path))
    return str(path), 24, '', (1920, 1080)


song = WORK/'click.wav'
if not song.exists():
    ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='0.6*sin(2*PI*55*t)*exp(-12*mod(t,{BEAT}))':d=8", str(song))

sources = {'bars': source('bars', 'testsrc2=size=1920x1080:rate=24'),
           'fractal': source('fractal', 'mandelbrot=size=1920x1080:rate=24')}
shot = amv.shot
shots = [
    shot(0, 'bars', [0.0, 1.0], (1.0, .5, .5, 1.12, .5, .5)),
    shot(3, 'fractal', [0.0, 1.0], (1.1, .5, .5, 1.0, .5, .5), tr='whipL', hits=[(3, 'shake')]),
    shot(6, 'bars', [2.0, 2.7], (1.3, .35, .5, 1.45, .4, .5), tr='punch', hits=[(6, 'zoom')]),
    shot(8, 'fractal', [2.0, 3.0], (1.0, .5, .5, 1.15, .5, .5), tr='matte' if FULL else 'iris', hits=[(8, 'flash')]),
    shot(11, 'bars', [4.0, 4.7], (1.2, .6, .5, 1.05, .5, .5), tr='glitch', hits=[(11, 'rgb')]),
    shot(13, 'fractal', [5.0, 6.0], (1.0, .5, .5, 1.2, .5, .5), tr='soft', bar=1),
]

if __name__ == '__main__':
    project = amv.Project(sources, beat=lambda n: n*BEAT, total=round(BEATS*BEAT*FPS), fps=FPS, audio=str(song),
                          shots=shots, kick=lambda n: 1.0 if n % 2 == 0 else .4, cache=WORK/'cache')
    project.check()
    amv.gentle()
    out = WORK/('demo_1080p.mp4' if FULL else 'demo_preview.mp4')
    encoder = ['-c:v', 'h264_nvenc', '-preset', 'p4', '-rc', 'constqp', '-qp', '18']
    amv.render(project, str(out), 1080 if FULL else 720, fast=not FULL, enc=encoder)
    print('frames', amv.count(out), 'of', project.total)
