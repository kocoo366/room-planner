"""Minimal `xformers.ops` stand-in built on torch SDPA.

TRELLIS.2 sparse attention only supports xformers / flash-attn. Neither is usable on
Colab T4 (sm75) with the CUDA 13 / Python 3.13 runtime, so we register a fake
`xformers` module implementing just what TRELLIS.2 calls:
  - xops.fmha.BlockDiagonalMask.from_seqlens(q_seqlen, kv_seqlen=None)
  - xops.memory_efficient_attention(q, k, v, attn_bias=None)   # q,k,v: [B, L, H, C]

Usage (before importing trellis2):
    from pipelines import attn_shim; attn_shim.install()
    os.environ['SPARSE_ATTN_BACKEND'] = 'xformers'; os.environ['ATTN_BACKEND'] = 'sdpa'
"""
import sys
import types

import torch
import torch.nn.functional as F

LOOP_MAX_SEQS = 8      # few long sequences (full attention): loop, no padding
PAD_CHUNK = 64         # many short sequences (windowed attention): padded batches


def _tolist(x):
    if torch.is_tensor(x):
        x = x.tolist()
    return [int(v) for v in x]


class BlockDiagonalMask:
    def __init__(self, q_seqlens, kv_seqlens):
        self.q_seqlens = q_seqlens
        self.kv_seqlens = kv_seqlens

    @classmethod
    def from_seqlens(cls, q_seqlen, kv_seqlen=None):
        q = _tolist(q_seqlen)
        kv = _tolist(kv_seqlen) if kv_seqlen is not None else q
        assert len(q) == len(kv), 'q/kv sequence count mismatch'
        return cls(q, kv)


def _sdpa(q, k, v, mask=None, scale=None):
    # q,k,v: [B, H, L, C]
    return F.scaled_dot_product_attention(q, k, v, attn_mask=mask, scale=scale)


def _pad(x, lens, lmax):
    """[T, H, C] packed -> [B, lmax, H, C] padded."""
    b = len(lens)
    lens_t = torch.tensor(lens, device=x.device)
    starts = torch.cumsum(lens_t, 0) - lens_t
    bidx = torch.repeat_interleave(torch.arange(b, device=x.device), lens_t)
    pos = torch.arange(x.shape[0], device=x.device) - torch.repeat_interleave(starts, lens_t)
    out = x.new_zeros(b, lmax, *x.shape[1:])
    out[bidx, pos] = x
    return out, bidx, pos


def memory_efficient_attention(q, k, v, attn_bias=None, p=0.0, scale=None, **_):
    if attn_bias is None:
        out = _sdpa(q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2), scale=scale)
        return out.transpose(1, 2)

    assert q.shape[0] == 1, 'BlockDiagonalMask expects packed batch of 1'
    qs, ks = attn_bias.q_seqlens, attn_bias.kv_seqlens
    q0, k0, v0 = q[0], k[0], v[0]                                  # [T, H, C]

    if len(qs) <= LOOP_MAX_SEQS:
        outs, qo, ko = [], 0, 0
        for lq, lk in zip(qs, ks):
            qi = q0[qo:qo + lq].transpose(0, 1).unsqueeze(0)          # [1, H, lq, C]
            ki = k0[ko:ko + lk].transpose(0, 1).unsqueeze(0)
            vi = v0[ko:ko + lk].transpose(0, 1).unsqueeze(0)
            outs.append(_sdpa(qi, ki, vi, scale=scale)[0].transpose(0, 1))
            qo += lq
            ko += lk
        return torch.cat(outs, 0).unsqueeze(0)

    # many sequences: padded batches with key mask
    q_starts = [0]
    k_starts = [0]
    for lq, lk in zip(qs, ks):
        q_starts.append(q_starts[-1] + lq)
        k_starts.append(k_starts[-1] + lk)
    outs = []
    for c in range(0, len(qs), PAD_CHUNK):
        cq, ck = qs[c:c + PAD_CHUNK], ks[c:c + PAD_CHUNK]
        qa, qb = q_starts[c], q_starts[c + len(cq)]
        ka, kb = k_starts[c], k_starts[c + len(ck)]
        lq_max, lk_max = max(cq), max(ck)
        qp, bidx, pos = _pad(q0[qa:qb], cq, lq_max)
        kp, _, _ = _pad(k0[ka:kb], ck, lk_max)
        vp, _, _ = _pad(v0[ka:kb], ck, lk_max)
        valid = torch.arange(lk_max, device=q.device)[None, :] < torch.tensor(ck, device=q.device)[:, None]
        mask = valid[:, None, None, :]                              # [B, 1, 1, Lk] bool, True = attend
        o = _sdpa(qp.transpose(1, 2), kp.transpose(1, 2), vp.transpose(1, 2), mask=mask, scale=scale)
        outs.append(o.transpose(1, 2)[bidx, pos])                   # back to packed [T, H, C]
    return torch.cat(outs, 0).unsqueeze(0)


def install():
    """Register fake `xformers`, `xformers.ops`, `xformers.ops.fmha` modules."""
    fmha = types.ModuleType('xformers.ops.fmha')
    fmha.BlockDiagonalMask = BlockDiagonalMask
    ops = types.ModuleType('xformers.ops')
    ops.fmha = fmha
    ops.memory_efficient_attention = memory_efficient_attention
    root = types.ModuleType('xformers')
    root.ops = ops
    root.__version__ = 'sdpa-shim'
    sys.modules.update({'xformers': root, 'xformers.ops': ops, 'xformers.ops.fmha': fmha})


def self_test(device='cuda', dtype=torch.float16):
    """Compare against naive per-sequence attention. Returns max abs error per case."""
    torch.manual_seed(0)
    h, c = 4, 64
    errs = {}
    for name, lens_q, lens_k in [('loop', [300, 517], [300, 517]),
                                 ('cross', [300, 517], [77, 77]),
                                 ('padded', [5, 64, 1, 33] * 30, [5, 64, 1, 33] * 30)]:
        q = torch.randn(1, sum(lens_q), h, c, device=device, dtype=dtype)
        k = torch.randn(1, sum(lens_k), h, c, device=device, dtype=dtype)
        v = torch.randn(1, sum(lens_k), h, c, device=device, dtype=dtype)
        out = memory_efficient_attention(q, k, v, BlockDiagonalMask.from_seqlens(lens_q, lens_k))
        ref, qo, ko = [], 0, 0
        for lq, lk in zip(lens_q, lens_k):
            qi, ki, vi = (t.float() for t in (q[0, qo:qo + lq], k[0, ko:ko + lk], v[0, ko:ko + lk]))
            w = torch.einsum('qhc,khc->hqk', qi, ki) / c ** 0.5
            ref.append(torch.einsum('hqk,khc->qhc', w.softmax(-1), vi))
            qo += lq
            ko += lk
        errs[name] = float((out[0].float() - torch.cat(ref)).abs().max())
    return errs
