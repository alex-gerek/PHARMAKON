"""The exported DELTA_POISON must be a gain-matched null: original minus the
master brought to the original's integrated loudness. A master that is only
louder than the original must leave (almost) nothing in the delta.

Light test: a few seconds of synthetic audio, no full mastering chain.
"""
import numpy as np

import remaster_engine as re_eng


def _music_like(sr, seconds=4.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(sr * seconds)) / sr
    tone = 0.2 * np.sin(2 * np.pi * 220 * t) + 0.1 * np.sin(2 * np.pi * 1760 * t)
    noise = 0.05 * rng.standard_normal(len(t))
    mono = (tone + noise).astype(np.float32)
    return np.column_stack([mono, 0.9 * mono]).astype(np.float32)


def _rms_db(x):
    return 20 * np.log10(max(1e-12, float(np.sqrt(np.mean(np.square(x))))))


def test_louder_but_identical_master_nulls():
    sr = 24000
    raw = _music_like(sr)
    master = raw * 10 ** (3.0 / 20)  # +3 dB, otherwise identical
    delta, gain_db = re_eng.compute_null_delta(raw, master, sr)
    assert abs(gain_db - (-3.0)) < 0.05
    # Before the fix the delta was raw - master: about -10 dB under the music.
    assert _rms_db(delta) < _rms_db(raw) - 40


def test_delta_keeps_only_what_changed_and_is_quieter_than_both():
    sr = 24000
    raw = _music_like(sr)
    rng = np.random.default_rng(1)
    removed = (0.01 * rng.standard_normal(raw.shape)).astype(np.float32)
    master = (raw - removed) * 10 ** (2.5 / 20)
    delta, _ = re_eng.compute_null_delta(raw, master, sr)
    assert delta.shape == raw.shape
    assert _rms_db(delta) < _rms_db(raw) - 15
    assert _rms_db(delta) < _rms_db(master) - 15


def test_length_mismatch_and_silent_master_are_safe():
    sr = 24000
    raw = _music_like(sr)
    delta, gain_db = re_eng.compute_null_delta(raw, raw[:-100], sr)
    assert len(delta) == len(raw) - 100
    delta, gain_db = re_eng.compute_null_delta(raw, np.zeros_like(raw), sr)
    assert gain_db == 0.0
    assert np.all(np.isfinite(delta))
