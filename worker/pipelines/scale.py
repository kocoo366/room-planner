"""scale: multi-cue metric scale for the room reconstruction (M2).

The layout comes in "floor units" (camera-to-floor distance = 1). Cues give meters per unit:
  (a) camera_height: the user's camera height (default 1.5 m)            -> s_a = camera_height_m
  (b) ceiling_prior_048: estimated ceiling height should match the 048 office ceiling distribution
                                                                          -> s_b = prior_median / ceiling_units
Estimates are reported as factors relative to (a) (contract: {"camera_height":1.0,"ceiling_prior_048":...}).
Each cue has a log-scale uncertainty: (a) SIGMA_CAMERA (hand-held height ~ +-7 %), (b) the prior's std of
ln(ceiling) from 048 (T10: 0.127). Combined in log space with inverse-variance weights.
Confidence from the cues' disagreement d = |ln(s_b / s_a)| vs the combined sigma:
  d <= 0.5 sigma high, <= 1 sigma medium, else low. Low -> keep the measured cue (a); the web app asks
the user for one wall length (room editor rescales, scale.user_wall).
Prior: data/derived/room_priors.json (scripts/aihub_048_stats.py); temporary 2.6 m if missing.
"""
import json
import math
import os

TEMP_CEILING_PRIOR = {"median": 2.6, "std_log": 0.12, "source": "temp_T07"}
PRIORS_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'derived', 'room_priors.json')
SIGMA_CAMERA = 0.07


def ceiling_prior():
    try:
        with open(PRIORS_PATH, encoding='utf-8') as f:
            c = json.load(f)['ceiling_height']
        return {"median": float(c['median']), "std_log": float(c['std_log']), "source": "048"}
    except (OSError, KeyError, ValueError, TypeError):
        return dict(TEMP_CEILING_PRIOR)


def estimate(camera_height_m, ceiling_units, force_low=False, sigma_camera=None):
    """ceiling_units: floor-to-ceiling height in floor units. Returns the contract's scale dict
    plus 'meters_per_unit' (internal) and the prior used. force_low: the layout itself is suspect."""
    prior = ceiling_prior()
    s_a = float(camera_height_m)
    s_b = prior['median'] / ceiling_units
    r = s_b / s_a
    dev = abs(math.log(r))
    sig_b = prior['std_log']
    sig_a = SIGMA_CAMERA if sigma_camera is None else float(sigma_camera)  # tripod (measured) -> ~0.02
    sigma = math.hypot(sig_a, sig_b)
    if force_low:
        conf = 'low'
    elif dev <= 0.5 * sigma:
        conf = 'high'
    elif dev <= sigma:
        conf = 'medium'
    else:
        conf = 'low'
    w_b = (1 / sig_b ** 2) / (1 / sig_a ** 2 + 1 / sig_b ** 2)  # weight of the prior cue
    final = math.exp(w_b * math.log(r)) if conf != 'low' else 1.0
    return {
        "camera_height_m": s_a,
        "camera_sigma_log": sig_a,
        "estimates": {"camera_height": 1.0, "ceiling_prior_048": round(r, 3)},
        "final_factor": round(final, 3),
        "confidence": conf,
        "ceiling_prior": prior,
        "meters_per_unit": s_a * final,
    }
