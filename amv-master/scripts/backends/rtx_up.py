"""2x variant of the 4x anime network: the 4x pixel shuffle and a 2x box reduction folded into the last convolution."""
import torch
from torch import nn
from rtx_quality import Anime


class Upscale(Anime):
    def __init__(self):
        super().__init__()
        last = self.body[-1]
        new = nn.Conv2d(64, 12, 3, 1, 1)
        with torch.no_grad():
            new.weight.copy_(last.weight.float().reshape(3, 2, 2, 2, 2, 64, 3, 3).mean((2, 4)).reshape(12, 64, 3, 3))
            new.bias.copy_(last.bias.float().reshape(3, 2, 2, 2, 2).mean((2, 4)).reshape(12))
        self.body[-1] = new.eval().half().cuda()
