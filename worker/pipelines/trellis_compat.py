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


def apply():
    _patch_dinov3_layers()
    print('[trellis_compat] DINOv3 layer patch applied')
