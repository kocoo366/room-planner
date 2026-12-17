"""scale: multi-cue metric scale for the room reconstruction (M2).

The layout comes in "floor units" (camera-to-floor distance = 1). Cues give meters per unit:
  (a) camera_height: the user's camera height (default 1.5 m)            -> s_a = camera_height_m
  (b) ceiling_prior_048: estimated ceiling height should match the 048 ceiling distribution
                                                                          -> s_b = prior_median / ceiling_units
Estimates are reported as factors relative to (a) (contract: {"camera_height":1.0,"ceiling_prior_048":...}).
Agreement of the cues = confidence. If they disagree (low), we keep the measured cue (a) and the web app
asks the user for one wall length (then the room is rescaled, user_corrected=true).
Prior: data/derived/room_priors.json (T10). Until then a temporary 2.6 m median (CLAUDE.md T07).
"""
import json
import math
import os

TEMP_CEILING_PRIOR = {"median": 2.6, "source": "temp_T07"}
PRIORS_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'derived', 'room_priors.json')
# |ln(s_b / s_a)| thresholds
HIGH_MAX = 0.05
MEDIUM_MAX = 0.12


def ceiling_prior():
    try:
        with open(PRIORS_PATH, encoding='utf-8') as f:
            c = json.load(f)['ceiling_height']
        return {"median": float(c['median']), "source": "048"}
    except (OSError, KeyError, ValueError, TypeError):
        return dict(TEMP_CEILING_PRIOR)


def estimate(camera_height_m, ceiling_units, force_low=False):
    """ceiling_units: floor-to-ceiling height in floor units. Returns the contract's scale dict
    plus 'meters_per_unit' (internal) and the prior used. force_low: the layout itself is suspect."""
    prior = ceiling_prior()
    s_a = float(camera_height_m)
    s_b = prior['median'] / ceiling_units
    r = s_b / s_a
    dev = abs(math.log(r))
    if force_low:
        conf = 'low'
    elif dev <= HIGH_MAX:
        conf = 'high'
    elif dev <= MEDIUM_MAX:
        conf = 'medium'
    else:
        conf = 'low'
    final = math.sqrt(r) if conf != 'low' else 1.0  # geometric mean of the cues, or measured cue only
    return {
        "camera_height_m": s_a,
        "estimates": {"camera_height": 1.0, "ceiling_prior_048": round(r, 3)},
        "final_factor": round(final, 3),
        "confidence": conf,
        "ceiling_prior": prior,
        "meters_per_unit": s_a * final,
    }
