"""Real-ESRGAN animevideov3 (4x) and BiRefNet general lite (subject mask). Run get_models.py first."""
from pathlib import Path
import cv2
import numpy as np
import torch
from torch import nn

MODELS = Path(__file__).parent/'models'


class Anime(nn.Module):
    def __init__(self):
        super().__init__()
        layers = [nn.Conv2d(3, 64, 3, 1, 1), nn.PReLU(64)]
        for _ in range(16):
            layers += [nn.Conv2d(64, 64, 3, 1, 1), nn.PReLU(64)]
        self.body = nn.Sequential(*layers, nn.Conv2d(64, 48, 3, 1, 1))
        state = torch.load(MODELS/'realesr-animevideov3.pth', weights_only=True, map_location='cpu')
        self.load_state_dict(state['params'])
        self.eval().half().cuda()


def mask_model(name):
    """return mask(bgr_image) -> float array 1920x1080 in 0..1"""
    import onnxruntime as ort
    if hasattr(ort, 'preload_dlls'):
        ort.preload_dlls()                             # use the CUDA libraries that ship with PyTorch
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.log_severity_level = 3
    cuda = {'cudnn_conv_algo_search': 'DEFAULT', 'do_copy_in_default_stream': '1', 'arena_extend_strategy': 'kSameAsRequested',
            'cudnn_conv_use_max_workspace': '0', 'gpu_mem_limit': str(6*2**30)}
    session = ort.InferenceSession(str(MODELS/f'{name}.onnx'), sess_options=options, providers=[('CUDAExecutionProvider', cuda)])
    assert session.get_providers()[0] == 'CUDAExecutionProvider', 'onnxruntime-gpu could not use CUDA'

    def mask(image):
        x = cv2.resize(image, (1024, 1024))[:, :, ::-1].astype('f')/255
        x = (x-[.485, .456, .406])/[.229, .224, .225]
        m = session.run(None, {session.get_inputs()[0].name: x.transpose(2, 0, 1)[None].astype('f')})[-1][0, 0]
        if m.max() > 1.01 or m.min() < -.01:
            m = 1/(1+np.exp(-np.clip(m, -40, 40)))
        return cv2.resize(m, (1920, 1080))
    return mask
