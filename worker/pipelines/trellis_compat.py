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
        position_embeddings = self.model.rope_embeddings(image)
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


def apply():
    _patch_dinov3_layers()
    print('[trellis_compat] DINOv3 layer patch applied')
