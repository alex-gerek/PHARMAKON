"""True-peak measurement in blocks gives exactly the numbers of the full-length 4x resample
(the old implementation), without a 4x float64 copy of the whole track."""
import numpy as np
from scipy import signal

import remaster_engine as re_eng


def _reference_tp_db(ch):
    return float(20.0 * np.log10(max(1e-12, np.max(np.abs(signal.resample_poly(ch, 4, 1))))))


def _signal(seconds=25.0, sr=48000, seed=7):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((int(seconds * sr), 2)) * 0.2
    x[int(12.3 * sr), 0] = 0.97      # isolated peaks across the 10 s block boundaries
    x[int(20.0 * sr) - 1, 1] = -0.99
    return x.astype(np.float32)


def test_per_channel_true_peak_matches_full_resample():
    x = _signal()
    ref_l, ref_r = round(_reference_tp_db(x[:, 0]), 2), round(_reference_tp_db(x[:, 1]), 2)
    assert re_eng.measure_true_peak_per_channel(x) == (ref_l, ref_r, max(ref_l, ref_r))


def test_upsampled_peak_equals_max_of_envelope():
    x = _signal(seconds=21.0, seed=3)
    assert re_eng._upsampled_peak(x, 4) == float(np.max(re_eng._upsampled_abs_max(x, 4)))
    assert re_eng._upsampled_peak(x[:, 0], 4) == float(np.max(re_eng._upsampled_abs_max(x[:, 0], 4)))
