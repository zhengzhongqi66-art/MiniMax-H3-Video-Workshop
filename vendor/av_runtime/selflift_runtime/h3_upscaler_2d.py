"""H3 2D Conv v1 inference, adapted from LBH-123-AI (MIT, see NOTICE).

The released weights use 2D residual blocks with *shared* temporal convolutions.
No global skip, coordinate channels, or generic image upscaling is applied.
"""
import torch
from torch import nn
from torch.nn import functional as F
from einops import rearrange


def normalization(channels):
    return nn.GroupNorm(32 if channels >= 32 else channels, channels)

def zero_module(module):
    for p in module.parameters():
        p.detach().zero_()
    return module

class FourierScaleEmbedding2D(nn.Module):
    """scale_h / scale_w 的 Fourier 编码，可选拼接【锐度档位】的 Fourier 编码。

    【2026-11-05 新增 tier_dim】与训练脚本 Q-latent-2d-v15 的 EnhancedScaleEmbedding 逐位对齐：
      输入 = [ sin/cos(scale_h) *16 频 → 32 维 ]
             [ sin/cos(scale_w) *16 频 → 32 维 ]
             [ sin/cos((tier-1)) *16 频 → 32 维 ]   ← tier_dim=32 时才存在
    tier_dim=0 时输入仍是 4*freq（64 维），**旧权重行为完全不变**；
    tier_dim=32 时是 96 维（e25 及之后带档位的权重）。
    """

    def __init__(self, embed_dim, num_frequencies=16, tier_dim=0):
        super().__init__()
        self.num_frequencies = num_frequencies
        self.tier_dim = int(tier_dim)
        in_dim = 4 * num_frequencies + self.tier_dim
        self.linear = nn.Sequential(
            nn.Linear(in_dim, embed_dim),
            nn.SiLU(),
            nn.Linear(embed_dim, embed_dim)
        )
        # 仅对"新建模型"有意义：档位通道零初始化 → 等价于无档位。加载权重后这些列会被覆盖。
        if self.tier_dim > 0:
            with torch.no_grad():
                self.linear[0].weight[:, 4 * num_frequencies:].zero_()

    def forward(self, scale_h, scale_w, tier=None):
        # 【对齐 v12】与训练脚本 EnhancedScaleEmbedding 完全一致：
        #   1) 支持 float/int 输入（训练里 scale_h 是 Python float）
        #   2) 相位不乘 π —— 乘 π 后 scale*freq*π 在「倍率相差偶数整数」时恰为 π 的整数倍，
        #      sin 恒 0、cos 恒 ±1，高频分量整体塌缩（1.2x/3.2x、2.0x/4.0x 无法区分）
        #   3) 三角函数在 fp32 下计算，算完再回到权重 dtype
        dev = self.linear[0].weight.device
        if isinstance(scale_h, (float, int)): scale_h = torch.tensor([float(scale_h)], device=dev)
        if isinstance(scale_w, (float, int)): scale_w = torch.tensor([float(scale_w)], device=dev)
        scale_h = scale_h.to(device=dev, dtype=torch.float32)
        scale_w = scale_w.to(device=dev, dtype=torch.float32)
        if scale_h.dim() == 0: scale_h = scale_h.unsqueeze(0)
        if scale_w.dim() == 0: scale_w = scale_w.unsqueeze(0)

        freqs = 2.0 ** torch.arange(self.num_frequencies, device=dev).float()
        emb_h = torch.cat([torch.sin(scale_h.unsqueeze(1) * freqs.unsqueeze(0)),
                           torch.cos(scale_h.unsqueeze(1) * freqs.unsqueeze(0))], dim=1)
        emb_w = torch.cat([torch.sin(scale_w.unsqueeze(1) * freqs.unsqueeze(0)),
                           torch.cos(scale_w.unsqueeze(1) * freqs.unsqueeze(0))], dim=1)

        emb = torch.cat([emb_h, emb_w], dim=1)

        if self.tier_dim > 0:
            # 与训练脚本一致：相位用 (tier-1)，档位 1 是规范零点。
            # tier=None 表示"调用方没指定" → 按 t1 处理（相位 0），
            # 不能按 0 处理（那会变成 tier=0，是训练里根本不存在的档位，属于分布外输入）。
            if tier is None:
                t = torch.ones(1, device=dev)
            elif isinstance(tier, (float, int)):
                t = torch.tensor([float(tier)], device=dev)
            else:
                t = tier.to(device=dev, dtype=torch.float32)
                if t.dim() == 0: t = t.unsqueeze(0)
            t = t - 1.0
            emb = torch.cat([emb,
                             torch.sin(t.unsqueeze(1) * freqs.unsqueeze(0)),
                             torch.cos(t.unsqueeze(1) * freqs.unsqueeze(0))], dim=1)

        # 拼接后转回输入 dtype（如 fp16），以匹配 self.linear 的权重 dtype
        return self.linear(emb.to(self.linear[0].weight.dtype))


class TemporalConv(nn.Module):
    # 【对齐 v12】参数名必须是 dwconv / pwconv，否则 strict=False 下加载不到权重
    # （dwconv 是随机初始化，静默 mismatch 会直接毁掉输出）
    def __init__(self, ch, ks=5):
        super().__init__()
        self.norm = normalization(ch)
        self.dwconv = nn.Conv3d(ch, ch, (ks, 1, 1), padding=(ks // 2, 0, 0), groups=ch)
        self.pwconv = nn.Conv3d(ch, ch, 1)
        nn.init.zeros_(self.pwconv.weight)
        nn.init.zeros_(self.pwconv.bias)

    def forward(self, x):
        B, C, T, H, W = x.shape
        h = rearrange(x, "b c t h w -> (b t) c h w")
        h = self.norm(h)
        h = rearrange(h, "(b t) c h w -> b c t h w", b=B, t=T)
        return x + self.pwconv(self.dwconv(F.silu(h)))

class ResBlockEmb(nn.Module):
    def __init__(self, channels, emb_channels, dropout=0, out_channels=None):
        super().__init__()
        self.out_channels = out_channels or channels
        self.in_layers = nn.Sequential(
            normalization(channels), nn.SiLU(),
            nn.Conv2d(channels, self.out_channels, 3, padding=1),
        )
        self.emb_layers = nn.Sequential(
            nn.SiLU(),
            nn.Linear(emb_channels, 2 * self.out_channels),
        )
        self.out_norm = normalization(self.out_channels)
        self.out_layers = nn.Sequential(
            nn.SiLU(), nn.Dropout(p=dropout),
            zero_module(nn.Conv2d(self.out_channels, self.out_channels, 3, padding=1)),
        )
        self.skip = (
            nn.Conv2d(channels, self.out_channels, 1)
            if self.out_channels != channels else nn.Identity()
        )

    def forward(self, x, emb):
        h = self.in_layers(x)
        emb_out = self.emb_layers(emb).type(h.dtype)
        while len(emb_out.shape) < len(h.shape):
            emb_out = emb_out[..., None]
        scale, shift = torch.chunk(emb_out, 2, dim=1)
        h = self.out_norm(h) * (1 + scale) + shift
        h = self.out_layers(h)
        return self.skip(x) + h


class LatentResizer2D(nn.Module):
    """Names and tensor shapes match the author's resizer.* / temporal_blocks.*."""

    def __init__(self, channels, in_blocks, out_blocks, embed_dim, tier_dim,
                 kernel=5, legacy=False):
        super().__init__()
        r = self.resizer = nn.Module()
        r.conv_in = nn.Conv2d(24, channels, 3, padding=1)
        self.legacy = legacy
        self.tier_dim = tier_dim
        if legacy:
            r.embed = nn.Sequential(nn.Linear(1, embed_dim), nn.SiLU(), nn.Linear(embed_dim, embed_dim))
        else:
            r.embed = FourierScaleEmbedding2D(embed_dim, tier_dim=tier_dim)
        r.in_blocks = nn.ModuleList(ResBlockEmb(channels, embed_dim) for _ in range(in_blocks))
        r.out_blocks = nn.ModuleList(ResBlockEmb(channels, embed_dim) for _ in range(out_blocks))
        r.norm_out = normalization(channels)
        r.conv_out = nn.Conv2d(channels, 24, 3, padding=1)
        self.temporal_blocks = nn.ModuleList(TemporalConv(channels, kernel) for _ in range(2 if kernel else 0))
        self.radius = (kernel // 2) * ((in_blocks + 1) // 2 + (out_blocks + 1) // 2)

    @property
    def conv_in(self):
        return self.resizer.conv_in

    def temporal_chunk_settings(self):
        return 32, self.radius

    def temporal_window_budget(self, length):
        chunk, radius = self.temporal_chunk_settings()
        return min(length, chunk + 2 * radius)

    def _full(self, x, hw, sharpness):
        b, _, t, h, w = x.shape
        r = self.resizer
        if self.legacy:
            emb = r.embed(x.new_tensor([[(hw[0] / h + hw[1] / w) / 2 - 1]]))
        else:
            emb = r.embed(hw[0] / h, hw[1] / w, tier=sharpness)
        emb = emb.expand(b * t, -1)
        y = r.conv_in(rearrange(x, 'b c t h w -> (b t) c h w'))
        for side, blocks in enumerate((r.in_blocks, r.out_blocks)):
            if side:
                y = F.interpolate(y, size=hw, mode='bilinear', align_corners=False)
            for i, block in enumerate(blocks):
                y = block(y, emb)
                if i % 2 == 0 and self.temporal_blocks:
                    y = rearrange(y, '(b t) c h w -> b c t h w', b=b, t=t)
                    y = self.temporal_blocks[side](y)
                    y = rearrange(y, 'b c t h w -> (b t) c h w')
        y = r.conv_out(F.silu(r.norm_out(y)))
        return rearrange(y, '(b t) c h w -> b c t h w', b=b, t=t)

    def forward(self, x, hw, sharpness=1, temporal_split=0):
        # Never condition the disposable prefix on the new suffix. Retained
        # tokens see the true left halo. No synthetic padding at clip ends.
        b, c, t, h, w = x.shape
        if (h, w) == tuple(hw):
            return x
        chunk, radius = self.temporal_chunk_settings()
        split = temporal_split if 0 < temporal_split < t else 0
        if t <= chunk and not split:
            return self._full(x, hw, sharpness)
        output = x.new_empty((b, c, t, *hw))
        for start, stop in ((0, split), (split, t)):
            for i in range(start, stop, chunk):
                end = min(stop, i + chunk)
                lo, hi = max(0, i - radius), min(stop, end + radius)
                segment = self._full(x[:, :, lo:hi].contiguous(), hw, sharpness)
                output[:, :, i:end] = segment[:, :, i-lo:end-lo]
                del segment
        return output
