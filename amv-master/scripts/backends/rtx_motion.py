"""RIFE 4.26 (from vs-rife) on CUDA, half precision. Run get_models.py first."""
import importlib, sys, types
from pathlib import Path
import torch

HERE = Path(__file__).parent
_pkg = types.ModuleType('vsrife_net')                  # load the network files only; vsrife/__init__ needs VapourSynth
_pkg.__path__ = [str(HERE/'vs-rife'/'vsrife')]
sys.modules[_pkg.__name__] = _pkg


class Motion:
    def __init__(self, version='4.26'):
        net = importlib.import_module('vsrife_net.IFNet_HDv3_v'+version.replace('.', '_')).IFNet()
        state = torch.load(HERE/'models'/f'flownet_v{version}.pkl', weights_only=True, map_location='cpu')
        missing = net.load_state_dict({k.removeprefix('module.'): v for k, v in state.items()}, strict=False).missing_keys
        assert not missing, missing
        self.net = net.cuda().half().eval()
        self.h = self.w = self.div = self.xy = None    # the engine sets these from the picture size
