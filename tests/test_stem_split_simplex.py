"""Split 3.3.4: the four stems are one point on the simplex in every STFT cell, so they add
back to the mix (before 3.3.4 they summed to the mix + 0.15 x Vocals, minus the low Side)."""
import numpy as np
import soundfile as sf

import remaster_engine as re_eng

SR = 44100


def _mix(seconds=8.0, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    bass = 0.25 * np.sin(2 * np.pi * 55 * t)
    kick = np.zeros_like(t)
    for k in np.arange(0.25, seconds - 0.3, 0.5):
        i = int(k * SR); n = int(0.15 * SR); tt = np.arange(n) / SR
        kick[i:i + n] += 0.6 * np.sin(2 * np.pi * (50 + 80 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 18)
    voice = 0.15 * np.sin(2 * np.pi * 220 * t + 3 * np.sin(2 * np.pi * 5.5 * t)) * (1 + 0.5 * np.sin(2 * np.pi * 0.7 * t))
    pad_l = 0.08 * np.sin(2 * np.pi * 330 * t); pad_r = 0.08 * np.sin(2 * np.pi * 331.5 * t)
    low_side = 0.05 * np.sin(2 * np.pi * 90 * t)              # wide low end: only the Side carries it
    hats = 0.02 * rng.standard_normal(len(t))
    left = bass + kick + voice + pad_l + low_side + hats
    right = bass + kick + voice + pad_r - low_side + hats
    return np.column_stack([left, right]).astype(np.float32)


def test_stems_sum_back_to_the_mix(tmp_path):
    mix = _mix()
    p = tmp_path / "mix.wav"
    sf.write(p, mix, SR, subtype="FLOAT")
    _, info = re_eng.split_audio_to_stems(str(p), str(tmp_path / "stems"), subtype="FLOAT")
    stems = {k: sf.read(info[k], always_2d=True)[0] for k in ("drums", "bass", "vocals", "other")}
    total = sum(stems.values())
    n = min(len(total), len(mix))
    err = mix[:n].astype(np.float64) - total[:n]
    below_db = 10 * np.log10(np.mean(mix[:n].astype(np.float64) ** 2) / (np.mean(err ** 2) + 1e-30))
    assert below_db > 90.0, f"stems miss the mix by only {below_db:.1f} dB"
    # Vocals and Bass stay mono, as before
    assert np.allclose(stems["vocals"][:, 0], stems["vocals"][:, 1])
    assert np.allclose(stems["bass"][:, 0], stems["bass"][:, 1])
    # the wide low end lives in Other (the only stereo bus below the bass split besides Drums)
    side = 0.5 * (stems["other"][:, 0] - stems["other"][:, 1])
    assert np.sqrt(np.mean(side ** 2)) > 0.02


def test_vocal_share_constant():
    assert 0.0 < re_eng.STEM_VOCAL_SHARE <= 1.0
