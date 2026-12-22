"""Runtime patches so TRELLIS.2 runs on Colab (T4, CUDA 13, transformers 5.x).

Call apply() after `sys.path` includes the TRELLIS.2 repo and before running the pipeline.
"""
import torch
import torch.nn.functional as F


def _patch_dinov3_layers():
    """transformers 5.x moved DINOv3ViTModel.layer → .model.layer (fix from TRELLIS.2 PR #185)."""
    from trellis2.modules import image_feature_extractor as ife

    def _encoder_layers(self):
        for holder in (self.model, getattr(self.model, 'model', None), getattr(self.model, 'encoder', None)):
            if holder is not None and hasattr(holder, 'layer'):
                return holder.layer
        return None

    def extract_features(self, image: torch.Tensor) -> torch.Tensor:
        image = image.to(self.model.embeddings.patch_embeddings.weight.dtype)
        layers = _encoder_layers(self)
        if layers is None:
            return self.model(pixel_values=image, return_dict=True).last_hidden_state
        hidden_states = self.model.embeddings(image, bool_masked_pos=None)
        # transformers 5.2x renamed rope_embeddings -> rotary_emb (WSL laptop got a newer one than Colab, 12/22)
        rope = getattr(self.model, 'rope_embeddings', None) or getattr(self.model, 'rotary_emb')
        position_embeddings = rope(image)
        for layer_module in layers:
            hidden_states = layer_module(hidden_states, position_embeddings=position_embeddings)
        # parameter-free norm, as upstream (do not use the backbone's trained final LayerNorm)
        return F.layer_norm(hidden_states, hidden_states.shape[-1:])

    ife.DinoV3FeatureExtractor.extract_features = extract_features


class LazyModels(dict):
    """Model dict that loads on first access and frees big flow models after use.

    Colab free has ~12.7 GB RAM; TRELLIS.2 eagerly loads 5 x 1.3B flow models into RAM and
    crashes. Here each model is built directly on the GPU when first accessed. Flow models
    (the big ones) are freed entirely when the pipeline calls `.cpu()` on them after their
    stage (low_vram mode) and are re-read from disk next time (~seconds).
    """

    def __init__(self, specs, root, device='cuda', evict=lambda name: 'flow' in name):
        super().__init__()
        self._specs = dict(specs)
        self._root = root
        self._device = device
        self._evict = evict
        self.load_log = []          # (name, seconds) per load, for timing reports

    def __contains__(self, name):
        return name in self._specs

    def keys(self):
        return self._specs.keys()

    def values(self):
        raise RuntimeError('LazyModels.values() would load every model; access by name')

    def __getitem__(self, name):
        if dict.__contains__(self, name):
            return dict.__getitem__(self, name)
        import os
        import time
        from trellis2 import models as tm
        t0 = time.time()
        rel = self._specs[name]
        local = f'{self._root}/{rel}'
        path = local if os.path.exists(f'{local}.json') else rel
        with torch.device(self._device):
            m = tm.from_pretrained(path)
        m.eval()
        if self._evict(name):
            def _free(_m=m, _name=name):
                _m.to('meta')                       # drop weights
                dict.pop(self, _name, None)
                torch.cuda.empty_cache()
                return _m
            m.cpu = _free
        dict.__setitem__(self, name, m)
        self.load_log.append((name, round(time.time() - t0, 1)))
        return m


def load_pipeline_lazy(path, device='cuda'):
    """Trellis2ImageTo3DPipeline.from_pretrained without eager model loading."""
    import json
    from trellis2.pipelines import base, Trellis2ImageTo3DPipeline

    def lazy_base_from_pretrained(cls, path, config_file='pipeline.json'):
        with open(f'{path}/{config_file}') as f:
            args = json.load(f)['args']
        p = cls.__new__(cls)
        cls.__init__(p, models=None)                # returns early: no eager .eval() on all
        p.models = LazyModels(args['models'], path, device=device)
        p._pretrained_args = args
        return p

    orig = base.Pipeline.from_pretrained
    base.Pipeline.from_pretrained = classmethod(lazy_base_from_pretrained)
    try:
        return Trellis2ImageTo3DPipeline.from_pretrained(path)
    finally:
        base.Pipeline.from_pretrained = orig


def explicit_conv_chunked(feats, neighbor_map, weight, bias=None, budget_elems=1 << 28):
    """Submanifold sparse conv as im2col + cuBLAS matmul, chunked over rows.

    feats [N, Ci]; neighbor_map [N, V] (uint32, 0xffffffff = no neighbor);
    weight [Co, Kw, Kh, Kd, Ci] (FlexGEMM layout). Same math as FlexGEMM EXPLICIT_GEMM
    but im2col memory is bounded to ~budget_elems (default 256M elems = 512MB fp16).
    """
    n, ci = feats.shape
    co = weight.shape[0]
    v = neighbor_map.shape[1]
    w = weight.reshape(co, v * ci).t()                                 # [V*Ci, Co]
    out = feats.new_empty(n, co)
    rows = max(1, budget_elems // (v * ci))
    for s in range(0, n, rows):
        nm = neighbor_map[s:s + rows].reshape(-1)
        mask = nm != 0xffffffff
        col = feats.new_zeros(nm.shape[0], ci)
        col[mask] = feats[nm.long()[mask]]
        col = col.view(-1, v * ci)
        out[s:s + rows] = torch.addmm(bias, col, w) if bias is not None else col @ w
    return out


def _patch_spconv_explicit():
    """FlexGEMM's default Triton kernels autotune 8 configs per layer shape; on T4 + Colab's
    2 vCPUs that compile/benchmark never finishes (>45 min in the shape decoder). Use
    chunked im2col + cuBLAS instead (no Triton)."""
    from flex_gemm.ops import spconv
    from flex_gemm.ops.spconv import submanifold_conv3d as smc
    from trellis2.modules.sparse.conv import config as conv_cfg

    conv_cfg.FLEX_GEMM_ALGO = spconv.Algorithm.EXPLICIT_GEMM          # neighbor cache: plain map only

    def _fwd(feats, neighbor_cache, weight, bias=None):
        return explicit_conv_chunked(feats, neighbor_cache['neighbor_map'], weight, bias)

    smc.SubMConv3dFunction._sparse_submanifold_conv_forward = staticmethod(_fwd)


def indice_weighed_sum(feats, indices, weight, chunk=1 << 20):
    """out[m] = sum_v weight[m, v] * feats[indices[m, v]] (0xffffffff = skip). fp32 accumulate.
    Torch replacement for FlexGEMM's autotuned Triton kernel (used by trilinear grid_sample)."""
    m, v = indices.shape
    out = feats.new_empty(m, feats.shape[1])
    for s in range(0, m, chunk):
        idx = indices[s:s + chunk]
        mask = idx != 0xffffffff
        safe = torch.where(mask, idx.long(), torch.zeros((), dtype=torch.long, device=idx.device))
        w = weight[s:s + chunk].float() * mask
        out[s:s + chunk] = (feats[safe].float() * w.unsqueeze(-1)).sum(1).to(feats.dtype)
    return out


def _patch_grid_sample_torch():
    from flex_gemm.kernels import triton as fg_triton
    fg_triton.indice_weighed_sum_fwd = indice_weighed_sum


def apply():
    _patch_dinov3_layers()
    _patch_spconv_explicit()
    _patch_grid_sample_torch()
    print('[trellis_compat] patches: DINOv3 layers, chunked explicit sparse conv, torch grid_sample sum')
