"""Download the third-party model code and weights into scripts/backends/. Needs git. About 250 MB."""
import subprocess
import urllib.request
from pathlib import Path

BACKENDS = Path(__file__).parent/'scripts'/'backends'
VSRIFE = 'https://github.com/HolyWu/vs-rife'
COMMIT = '3488617283db7c428a83ba4a19382285da698b6a'
WEIGHTS = {
    'flownet_v4.26.pkl': VSRIFE+'/releases/download/model/flownet_v4.26.pkl',
    'realesr-animevideov3.pth': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth',
    'birefnet-general-lite.onnx': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx',
}

repo = BACKENDS/'vs-rife'
if not repo.exists():
    subprocess.run(['git', 'clone', '--quiet', VSRIFE, str(repo)], check=True)
    subprocess.run(['git', '-C', str(repo), 'checkout', '--quiet', COMMIT], check=True)
(BACKENDS/'models').mkdir(exist_ok=True)
for name, url in WEIGHTS.items():
    target = BACKENDS/'models'/name
    if not target.exists():
        print('downloading', name)
        part = target.with_suffix('.part')
        urllib.request.urlretrieve(url, part)
        part.replace(target)
print('models ready')
