"""zlb v1 architecture. The server only loads the exported ONNX graphs."""
import torch
from torch import nn
import torch.nn.functional as F


class Block(nn.Module):
    def __init__(self, inputs, width):
        super().__init__()
        self.path = nn.Sequential(
            nn.Conv2d(inputs, width, 3, padding=1, bias=False), nn.GroupNorm(4, width), nn.SiLU(),
            nn.Conv2d(width, width, 3, padding=1, bias=False), nn.GroupNorm(4, width))
        self.skip = nn.Conv2d(inputs, width, 1) if inputs != width else nn.Identity()

    def forward(self, x):
        return F.silu(self.path(x) + self.skip(x))


class ResidualUNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.down = nn.ModuleList([Block(20, 16), Block(16, 32), Block(32, 64)])
        self.center = Block(64, 128)
        self.up = nn.ModuleList([Block(192, 64), Block(96, 32), Block(48, 16)])
        self.head = nn.Conv2d(16, 7, 1)
        # Start at persistence, then learn seven independent normalized increments.
        nn.init.zeros_(self.head.weight)
        nn.init.zeros_(self.head.bias)

    def forward(self, x):
        levels = []
        for layer in self.down:
            x = layer(x)
            levels.append(x)
            x = F.max_pool2d(x, 2)
        x = self.center(x)
        for layer in self.up:
            skip = levels.pop()
            x = F.interpolate(x, size=skip.shape[-2:], mode="bilinear", align_corners=False)
            x = layer(torch.cat((x, skip), dim=1))
        return self.head(x)
