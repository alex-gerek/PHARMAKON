"""
PHARMAKON // Advanced AI Audio Restoration & Mastering DSP Engine
Developed by Lex Gerek (Sound Architect / Engineer)
Architecture: Pure NumPy + SciPy (Zero external PyTorch / heavy dependencies)
Features:
- Dynamic Anti-AI De-Harshing (Band-isolated envelope follower / dynamic ducker)
- Auto Spectral Antidote (Welch PSD + Prominence peak detection for AI metallic resonances)
- True-Peak Brickwall Limiter with 4x Polyphase Oversampling (ISP suppression)
- ITU-R BS.1770-4 Integrated LUFS Loudness Metering (verified against EBU Tech 3341 cases 1-5)
- Dual-Ballistic Envelope Follower Drum Transient Designer
- Infrasonic Sub-Cut & True Mono Solidification below crossover
- 3D Mid-Side Stereo Expansion & Analog Tape Warmth Saturation
- Surgical Time-Range / Region Punch-In Blending with 35ms Cosine Crossfade
"""
import sys
import os
import io
import glob
import numpy as np
import soundfile as sf
import scipy.signal as signal
from scipy.ndimage import minimum_filter1d

# Force UTF-8 stdout and stderr on Windows to prevent UnicodeEncodeError in console
if sys.platform == 'win32':
    try:
        if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if hasattr(sys.stderr, 'reconfigure'): sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

SUPPORTED_EXTS = ('.wav', '.mp3', '.flac', '.ogg', '.aiff', '.aif')

DEFAULT_PARAMS = {
    'sub_cutoff': 32.0,          # Sub infrasonic highpass cut (Hz)
    'mono_crossover': 120.0,     # Mono crossover frequency (Hz)
    'deharsh_freq': 5000.0,      # Anti-AI harshness notch frequency (Hz)
    'deharsh_q': 2.8,            # Notch Q factor
    'deharsh_depth': 1.0,        # 1.0 = full notch, 0.5 = blend
    'dynamic_deharsh': True,     # True = Dynamic Ducker/Notch, False = Static IIR
    'tape_drive': 1.04,          # Analog tape saturation drive
    'tape_ceiling': 0.98,        # Saturation ceiling
    'side_stereo_boost': 1.20,   # Highs Mid-Side side gain (+20%)
    'air_exciter': 0.12,         # Psychoacoustic harmonic exciter (>16kHz silk synthesis)
    'phase_align_sub': True,     # Low-end kick/bass cross-correlation phase sync
    'target_ceiling_db': -0.3,   # True-Peak ceiling (dBFS)
    'drum_punch': 1.0,           # Transient attack punch multiplier (for stems)
    'mode': 'pharmakon1',        # 'pharmakon1' (Auto Antidote) or 'pharmakon2' (Pro Rack)
    'match_input_loudness': False, # Match Input Loudness (Preserve original source loudness)
    'reference_track_path': None,  # Optional external reference track path for stems mode
}

PRESETS = {
    'suno': {
        'name': 'Suno Detox (v3.5 / v4)',
        'description': 'Tames ~5.2 kHz metallic whistle, removes sibilant bite, synthesizes lost >16kHz air, tightens muddy sub.',
        'deharsh_freq': 5200.0,
        'deharsh_q': 3.2,
        'deharsh_depth': 1.0,
        'sub_cutoff': 35.0,
        'mono_crossover': 130.0,
        'tape_drive': 1.05,
        'side_stereo_boost': 1.15,
        'air_exciter': 0.18,
        'target_ceiling_db': -0.3,
        'drum_punch': 1.15,
    },
    'udio': {
        'name': 'Udio Polish (1.5 / Hi-Fi)',
        'description': 'Smooths 6.1 kHz glassy sheen, widens 3D stereo imagery, injects analog tape glue and silky air.',
        'deharsh_freq': 6100.0,
        'deharsh_q': 2.6,
        'deharsh_depth': 0.85,
        'sub_cutoff': 30.0,
        'mono_crossover': 115.0,
        'tape_drive': 1.06,
        'side_stereo_boost': 1.25,
        'air_exciter': 0.14,
        'target_ceiling_db': -0.3,
        'drum_punch': 1.10,
    },
    'club': {
        'name': 'Club Punch (EDM / Hip-Hop)',
        'description': 'Maximum sub density, 100% mono punch below 140Hz, transient kick puncher, streaming ready.',
        'deharsh_freq': 4800.0,
        'deharsh_q': 2.2,
        'deharsh_depth': 0.70,
        'sub_cutoff': 28.0,
        'mono_crossover': 140.0,
        'tape_drive': 1.08,
        'side_stereo_boost': 1.18,
        'air_exciter': 0.08,
        'target_ceiling_db': -0.1,
        'drum_punch': 1.35,
    },
    'audiophile': {
        'name': 'Audiophile Master (Acoustic / Jazz)',
        'description': 'Ultra-transparent touch-up, preserves pristine dynamic range with pristine 4x True-Peak protection.',
        'deharsh_freq': 5500.0,
        'deharsh_q': 3.5,
        'deharsh_depth': 0.50,
        'sub_cutoff': 24.0,
        'mono_crossover': 95.0,
        'tape_drive': 1.01,
        'side_stereo_boost': 1.08,
        'air_exciter': 0.0,
        'target_ceiling_db': -0.5,
        'drum_punch': 1.0,
    }
}

def butter_highpass(data, cutoff, fs, order=4):
    """Zero-phase highpass Butterworth filter."""
    nyq = 0.5 * fs
    normal_cutoff = max(10.0, min(cutoff, nyq - 50.0)) / nyq
    b, a = signal.butter(order, normal_cutoff, btype='high', analog=False)
    return signal.filtfilt(b, a, data, axis=0)

def butter_lowpass(data, cutoff, fs, order=4):
    """Zero-phase lowpass Butterworth filter."""
    nyq = 0.5 * fs
    normal_cutoff = max(20.0, min(cutoff, nyq - 50.0)) / nyq
    b, a = signal.butter(order, normal_cutoff, btype='low', analog=False)
    return signal.filtfilt(b, a, data, axis=0)

def soft_clip(x, threshold=0.95):
    """Hyperbolic tangent soft clipping saturation."""
    return np.tanh(x / threshold) * threshold

def apply_tape_warmth_v2(audio: np.ndarray, 
                         sr: int = 48000, 
                         drive: float = 1.05, 
                         bias: float = 0.035, 
                         ceiling: float = 0.98, 
                         oversample: int = 4,
                         deemphasis: bool = False) -> np.ndarray:
    """
    Tape-Inspired Asymmetric Saturation Processor (v2.4).
    - 3.5 kHz HF pre-emphasis (+1.58 dB asymptotic shelf, ~+1.3 dB at 10 kHz).
      deemphasis=False (legacy default): no de-emphasis - a permanent HF tilt of the stage.
      deemphasis=True: the exact inverse filter is applied after saturation (tape-style
      pre/de pair): the HF still drives the saturator harder, but the linear response of
      the stage is flat.
    - 4X Polyphase oversampling anti-aliasing.
    - Global-asymptote scaled asymmetric tanh waveshaping. 1 kHz, drive 1.05: H2 = -38.0 dBc / H3 = -22.6 dBc
      at 0 dBFS; H2 = -52.6 dBc / H3 = -56.5 dBc at -18 dBFS (odd H3 dominates at high level,
      even H2 at low level; see baseline.json tape_stage_telemetry).
    - 10 Hz recursive One-Pole DC Blocker (steady-state |DC| < 1e-7 in float32).
    """
    if drive <= 1.0001 and abs(bias) < 1e-5:
        return audio.astype(np.float32)

    is_1d = (audio.ndim == 1)
    if is_1d:
        audio = audio[:, np.newaxis]

    n_samples, n_channels = audio.shape

    # 1. High-Frequency Pre-Emphasis (+1.58 dB asymptotic HF shelf above ~3.5 kHz; not de-emphasized)
    sos_hp = signal.butter(1, 3500.0, btype='highpass', fs=sr, output='sos')
    hp_tilt = signal.sosfilt(sos_hp, audio, axis=0)
    audio_pre = audio + 0.20 * hp_tilt

    # 2. Polyphase 4X Oversampling (Nyquist to 96 kHz @ 48k base)
    up_sr = sr * oversample
    audio_up = signal.resample_poly(audio_pre, up_sr, sr, axis=0)

    # 3. Global Asymptote-Scaled Saturation (bias adds even-order H2 on top of tanh odd-order H3)
    u = audio_up * drive
    tanh_b = np.tanh(bias)
    scale = ceiling / (1.0 + tanh_b)
    sat_norm = (np.tanh(u + bias) - tanh_b) * scale

    # 4. Decimation back to base sample rate
    audio_down = signal.resample_poly(sat_norm, sr, up_sr, axis=0)

    if len(audio_down) > n_samples:
        audio_down = audio_down[:n_samples, :]
    elif len(audio_down) < n_samples:
        pad_len = n_samples - len(audio_down)
        pad = np.zeros((pad_len, n_channels), dtype=audio_down.dtype)
        audio_down = np.vstack([audio_down, pad])

    # 4b. Matched de-emphasis: exact inverse of H(z) = 1 + 0.2 * HP(z).
    #     HP = (b0 + b1 z^-1) / (1 + a1 z^-1)  ->  1/H = (1 + a1 z^-1) / ((1 + 0.2 b0) + (a1 + 0.2 b1) z^-1)
    #     The zero of H lies inside the unit circle (minimum phase), so the inverse is stable
    #     and cancels both magnitude and phase of the pre-emphasis.
    if deemphasis:
        b0, b1, _, _, a1, _ = sos_hp[0]
        den = np.array([1.0 + 0.2 * b0, a1 + 0.2 * b1])
        num = np.array([1.0, a1])
        audio_down = signal.lfilter(num / den[0], den / den[0], audio_down, axis=0)

    # 5. One-Pole DC Blocker (10 Hz High-Pass)
    R = 1.0 - (2.0 * np.pi * 10.0 / sr)
    b_dc = [1.0, -1.0]
    a_dc = [1.0, -R]
    audio_clean = signal.lfilter(b_dc, a_dc, audio_down, axis=0)

    if is_1d:
        return audio_clean[:, 0].astype(np.float32)
    return audio_clean.astype(np.float32)

# Backward-compatible alias for master engine
analog_tape_saturation = apply_tape_warmth_v2

def ensure_stereo(arr):
    """Guarantees 2-channel float32 audio."""
    if arr.ndim == 1:
        return np.column_stack([arr, arr])
    elif arr.shape[1] > 2:
        return arr[:, :2]
    return arr

STEM_BASS_HZ = 150.0   # split_audio_to_stems: harmonic content below this is the bass (DEV note 38)

_STEM_BUS_KEYWORDS = (
    ("vocals", ("vocal", "vox", "choir", "voice")),
    ("drums", ("drum", "percussion", "perc", "kick", "snare", "hihat", "hi-hat", "cymbal")),
    ("bass", ("bass",)),
)
_PHARMAKON_OUTPUT_TAGS = ("studio_remaster", "delta_poison", "raw_sum", "master_matched",
                          "vocals_cleaned", "drums_punched", "bass_monofied", "other_widened")


def group_stem_files(files):
    """
    Every stem of a folder goes to one of 4 buses (vocals, drums, bass, other) - none is
    dropped. Suno exports 7-12 numbered stems ("0 Lead Vocals", "1 Backing Vocals",
    "4 Keyboard", "6 Synth", ...); the 3.2 rule took ONE file per keyword, so backing
    vocals, keys, synths, percussion, guitar, brass etc. were silently left out of the
    master (DEV note 37). When numbered stems are present, only that set is used (other
    renders in the folder, e.g. a single "Drum Kit" extract, are not part of it).
    """
    import re
    files = [f for f in files if os.path.basename(f).lower().endswith(SUPPORTED_EXTS)
             and not any(t in os.path.basename(f).lower().replace(" - ", "_").replace(" ", "_") for t in _PHARMAKON_OUTPUT_TAGS)]
    numbered = [f for f in files if re.match(r"^\d+\s", os.path.basename(f))]
    if len(numbered) >= 3:
        files = numbered
    groups = {"vocals": [], "drums": [], "bass": [], "other": []}
    for f in sorted(files):
        base = os.path.basename(f).lower()
        bus = "other"
        for name, words in _STEM_BUS_KEYWORDS:
            if any(w in base for w in words):
                bus = name
                break
        groups[bus].append(f)
    return groups


def load_stem_buses(groups):
    """Sums the stems of each bus (stereo float32, common length). Missing bus = silence."""
    loaded, sr = {}, None
    for bus, paths in groups.items():
        for p in paths:
            y, fs = sf.read(p, dtype='float32')
            if sr is None:
                sr = fs
            elif fs != sr:
                raise ValueError(f"Stem sample rates differ: {os.path.basename(p)} is {fs} Hz, others {sr} Hz")
            loaded.setdefault(bus, []).append(ensure_stereo(y))
    if not loaded:
        raise ValueError("No stems to load: every bus is empty")
    n = min(len(y) for ys in loaded.values() for y in ys)
    buses = {}
    for bus in groups:
        ys = loaded.get(bus, [])
        buses[bus] = np.sum([y[:n] for y in ys], axis=0).astype(np.float32) if ys else np.zeros((n, 2), dtype=np.float32)
    return buses, sr


def find_stem(files, keyword):
    """Matches stem file by keyword (vocals, drums, bass, other)."""
    for f in files:
        base = os.path.basename(f).lower()
        if keyword in base and base.endswith(SUPPORTED_EXTS):
            return f
    return None

# -----------------------------------------------------------------------------
import logging

logger = logging.getLogger("pharmakon.dsp")
logger.addHandler(logging.NullHandler())

def verify_wav_export(file_path, expected_subtype='PCM_24', expected_sr=None):
    """Verifies exported WAV container header, non-empty frames, sample rate, and PCM subtype."""
    if not file_path or not os.path.isfile(file_path):
        raise FileNotFoundError(f"Exported WAV file not found: {file_path}")
    info = sf.info(file_path)
    if info.frames <= 0:
        raise ValueError(f"Exported WAV has zero frames: {file_path}")
    if expected_subtype is not None and info.subtype != expected_subtype:
        raise ValueError(
            f"Exported WAV subtype mismatch for {os.path.basename(file_path)}: "
            f"got {info.subtype}, expected {expected_subtype}"
        )
    if expected_sr is not None and int(info.samplerate) != int(expected_sr):
        raise ValueError(
            f"Exported WAV samplerate mismatch for {os.path.basename(file_path)}: "
            f"got {info.samplerate}, expected {expected_sr}"
        )
    logger.info(
        "WAV export verified: file=%s subtype=%s sr=%d channels=%d frames=%d",
        os.path.basename(file_path),
        info.subtype,
        int(info.samplerate),
        int(info.channels),
        int(info.frames),
    )
    return {
        "path": file_path,
        "format": info.format,
        "subtype": info.subtype,
        "samplerate": int(info.samplerate),
        "channels": int(info.channels),
        "frames": int(info.frames),
        "valid": True,
    }

# 1. ITU-R BS.1770-4 INTEGRATED LUFS METER (EBU TECH 3341 CASES 1-5 VERIFIED)
# -----------------------------------------------------------------------------

def _get_k_weighting_biquads(sr):
    """
    K-weighting biquad coefficients for ITU-R BS.1770-4, valid at any sample rate.

    Uses the bilinear (K = tan(pi * f0 / fs)) formulation of the BS.1770 analog
    prototypes. At 48 kHz it reproduces the coefficient table published in
    ITU-R BS.1770-4 (Tables 1 and 2) to better than 1e-8; at other rates
    (44.1 kHz, 96 kHz, ...) it yields the equivalent filters.

    Note: the RBJ "Audio EQ Cookbook" shelf formula must NOT be used with these
    f0 / Q constants - it does not reproduce the ITU filter (error up to -0.41 dB
    around 2 kHz, -0.26 LU on the EBU Tech 3341 1 kHz reference tone).
    """
    # Stage 1: high-shelf pre-filter (~+4 dB above ~1.7 kHz, head acoustics)
    f0 = 1681.974450955533
    gain_db = 3.999843853973347
    Q = 0.7071752369554196
    K = np.tan(np.pi * f0 / sr)
    Vh = 10.0 ** (gain_db / 20.0)
    Vb = Vh ** 0.4996667741545416
    a0 = 1.0 + K / Q + K * K
    b_shelf = np.array([
        (Vh + Vb * K / Q + K * K) / a0,
        2.0 * (K * K - Vh) / a0,
        (Vh - Vb * K / Q + K * K) / a0,
    ])
    a_shelf = np.array([
        1.0,
        2.0 * (K * K - 1.0) / a0,
        (1.0 - K / Q + K * K) / a0,
    ])

    # Stage 2: RLB high-pass (~38 Hz). ITU numerator is [1, -2, 1] (not normalized).
    f0_hp = 38.13547087602444
    Q_hp = 0.5003270373238773
    K_hp = np.tan(np.pi * f0_hp / sr)
    a0_hp = 1.0 + K_hp / Q_hp + K_hp * K_hp
    b_hp = np.array([1.0, -2.0, 1.0])
    a_hp = np.array([
        1.0,
        2.0 * (K_hp * K_hp - 1.0) / a0_hp,
        (1.0 - K_hp / Q_hp + K_hp * K_hp) / a0_hp,
    ])

    return (b_shelf, a_shelf), (b_hp, a_hp)

def calc_integrated_lufs(audio, sr):
    """
    Computes Integrated Loudness (LUFS / LKFS) per ITU-R BS.1770-4.
    Includes K-weighting pre-filtering, 400ms blocks with 75% overlap,
    absolute gating at -70 LKFS, and relative gating at -10 dB.
    """
    audio = ensure_stereo(audio)
    (b1, a1), (b2, a2) = _get_k_weighting_biquads(sr)
    
    # K-weighting filter cascade
    filtered = signal.lfilter(b1, a1, audio, axis=0)
    filtered = signal.lfilter(b2, a2, filtered, axis=0)

    block_size = int(0.400 * sr)
    step_size = int(0.100 * sr)
    
    if len(filtered) < block_size:
        total_p = np.mean(filtered**2, axis=0)
        sum_p = np.sum(total_p)
        return round(float(-0.691 + 10.0 * np.log10(max(1e-12, sum_p))), 2)

    num_blocks = (len(filtered) - block_size) // step_size + 1
    blocks = []
    for i in range(num_blocks):
        st = i * step_size
        blocks.append(np.mean(filtered[st:st + block_size]**2, axis=0))
    block_powers = np.array(blocks) # shape (N, 2)

    total_powers = np.sum(block_powers, axis=1) # shape (N,)
    loudness_blocks = -0.691 + 10.0 * np.log10(np.maximum(1e-12, total_powers))

    # Absolute gate: -70 LKFS
    abs_mask = loudness_blocks > -70.0
    if not np.any(abs_mask):
        return -70.0

    # Relative gate: mean of un-gated blocks minus 10 dB
    z_abs = total_powers[abs_mask]
    rel_thresh = -0.691 + 10.0 * np.log10(np.mean(z_abs)) - 10.0

    rel_mask = abs_mask & (loudness_blocks > rel_thresh)
    if not np.any(rel_mask):
        return round(float(-0.691 + 10.0 * np.log10(np.mean(z_abs))), 2)

    final_lufs = -0.691 + 10.0 * np.log10(np.mean(total_powers[rel_mask]))
    return round(float(final_lufs), 2)

# -----------------------------------------------------------------------------
# 2. AUTO SPECTRAL ANTIDOTE (INTELLIGENT FFT PEAK DETECTOR)
# -----------------------------------------------------------------------------

def detect_harsh_resonances(audio, sr, min_freq=3200, max_freq=7800):
    """
    Scans the audio spectrum using Welch PSD and detects unnatural sharp
    AI resonant peaks (common in Suno/Udio generation artifacts).
    Returns (detected_freq, adaptive_q, prominence_db).
    """
    if audio.ndim > 1:
        mono = np.mean(audio, axis=1)
    else:
        mono = audio

    nperseg = min(8192, len(mono))
    if nperseg < 512:
        return 5000.0, 2.8, 0.0

    freqs, pxx = signal.welch(mono, fs=sr, nperseg=nperseg)
    mask = (freqs >= min_freq) & (freqs <= max_freq)
    f_band = freqs[mask]
    p_band = 10.0 * np.log10(np.maximum(1e-12, pxx[mask]))

    # Compute smoothed baseline via moving median filter
    win_len = min(35, len(p_band) if len(p_band) % 2 == 1 else len(p_band) - 1)
    if win_len >= 3:
        baseline = signal.medfilt(p_band, win_len)
    else:
        baseline = p_band

    prominence_curve = p_band - baseline
    peaks, props = signal.find_peaks(prominence_curve, prominence=2.5, width=1.5)

    if len(peaks) > 0:
        best_peak_idx = peaks[np.argmax(props['prominences'])]
        detected_freq = float(f_band[best_peak_idx])
        max_prom = float(props['prominences'][np.argmax(props['prominences'])])
        peak_w = float(props['widths'][np.argmax(props['prominences'])])
        adaptive_q = float(np.clip(detected_freq / max(25.0, peak_w * (f_band[1] - f_band[0])), 2.0, 7.5))
        return round(detected_freq, 1), round(adaptive_q, 1), round(max_prom, 1)

    return 5000.0, 2.8, 0.0

# -----------------------------------------------------------------------------
# 2b. AUTO ANTIDOTE v2: PERSISTENT RESONANT COLOURING DETECTOR + MATCHED CORRECTION
# -----------------------------------------------------------------------------
# v1 above picks the strongest narrow peak of one long-term spectrum - a sustained
# note is such a peak, so v1 targets notes and misses real resonances
# (ground truth: 12/12 false positives on clean music, ~0 % recall on injected EQ
# resonances). v2 separates the two physically:
#   * a note partial is a spectral LINE (1-3 FFT bins),
#   * resonant colouring is a BUMP of the envelope (width ~ f/Q).
# Per 2 s segment (hop 1 s): Welch 8192 -> remove lines with a ~200 Hz running median
# -> envelope on a 1/96-octave grid -> bump = envelope - 1-octave running median ->
# bumps >= 1.5 dB, >= 1/24 octave wide -> persistence across segments.
# Validation: bench/validate_resonance.py (0/12 false positives; 6 dB recall 89 %
# synthetic / 73 % real tracks; frequency error ~0.5 %; Q estimate +-50 %).

RV2_GRID_PER_OCT = 96
RV2_SEG_S, RV2_HOP_S = 2.0, 1.0
RV2_LINE_MEDIAN_HZ = 200.0
RV2_BASELINE_OCT = 1.0
RV2_BUMP_MIN_DB = 1.5
RV2_BUMP_MIN_WIDTH_OCT = 1.0 / 24.0
RV2_MATCH_BINS = 2
RV2_PERSIST_MIN = 0.6
RV2_PROM_MIN = 2.0
RV2_LINE_MIN_DB = 6.0


def _rv2_running_median(v, win):
    win = max(3, int(win) | 1)
    pad = win // 2
    return signal.medfilt(np.pad(v, pad, mode="edge"), win)[pad:-pad]


def _rv2_segment_curves(seg, sr, grid):
    f, p = signal.welch(seg, fs=sr, nperseg=min(8192, len(seg)))
    pdb = 10.0 * np.log10(np.maximum(p, 1e-20))
    env_lin = _rv2_running_median(pdb, RV2_LINE_MEDIAN_HZ / (f[1] - f[0]))
    env = np.interp(grid, f, env_lin)
    bump = env - _rv2_running_median(env, RV2_BASELINE_OCT * RV2_GRID_PER_OCT)
    edges = np.sqrt(grid[:-1] * grid[1:])
    idx = np.searchsorted(edges, f)
    lines = np.full(len(grid), -99.0)
    np.maximum.at(lines, idx, pdb - env_lin)
    return bump, lines


def _rv2_q_from_width(width_oct):
    if width_oct <= 0:
        return None
    r = 2.0 ** (width_oct / 2.0)
    return float(1.0 / (r - 1.0 / r))


def detect_resonances_v2(audio, sr, f_lo=2000.0, f_hi=9000.0):
    """
    Persistent resonant colouring detector (see block comment above).
    Returns {'resonances': [{hz, persistence, prominence_db, width_oct, q_est, score}, ...]
             sorted by score, 'tonal_lines': [...diagnostic...], 'segments': n}.
    """
    x = np.asarray(audio, dtype=np.float64)
    x = x.mean(axis=1) if x.ndim == 2 else x
    f_max = min(14000.0, 0.45 * sr)
    grid = np.geomspace(500.0, f_max, int(np.log2(f_max / 500.0) * RV2_GRID_PER_OCT) + 1)
    band = (grid >= f_lo) & (grid <= f_hi)
    seg_n, hop_n = int(RV2_SEG_S * sr), int(RV2_HOP_S * sr)
    if len(x) < seg_n:
        seg_n = hop_n = len(x)
    starts = list(range(0, len(x) - seg_n + 1, hop_n))
    rms = np.array([np.sqrt(np.mean(x[s:s + seg_n] ** 2)) for s in starts])
    if len(rms) == 0 or rms.max() <= 0:
        return {"resonances": [], "tonal_lines": [], "segments": 0}
    active = [s for s, r in zip(starts, rms) if r >= rms.max() * 10 ** (-30 / 20)]

    min_w = RV2_BUMP_MIN_WIDTH_OCT * RV2_GRID_PER_OCT
    wlen = int(RV2_GRID_PER_OCT * RV2_BASELINE_OCT) | 1
    P, B, W, L = [], [], [], []
    for s in active:
        bump, lines = _rv2_segment_curves(x[s:s + seg_n], sr, grid)
        pk, props = signal.find_peaks(bump, height=RV2_BUMP_MIN_DB, width=min_w, rel_height=0.5, wlen=wlen)
        keep = band[pk]
        pres = np.zeros(len(grid), bool)
        wid = np.zeros(len(grid))
        for i, w in zip(pk[keep], props["widths"][keep]):
            lo, hi = max(0, i - RV2_MATCH_BINS), min(len(grid), i + RV2_MATCH_BINS + 1)
            pres[lo:hi] = True
            wid[lo:hi] = np.maximum(wid[lo:hi], w / RV2_GRID_PER_OCT)
        lp, _ = signal.find_peaks(np.where(band, lines, -99.0), height=RV2_LINE_MIN_DB)
        lpres = np.zeros(len(grid), bool)
        for i in lp:
            lpres[max(0, i - RV2_MATCH_BINS):i + RV2_MATCH_BINS + 1] = True
        P.append(pres)
        B.append(bump)
        W.append(wid)
        L.append(lpres)
    P, B, W, L = map(np.array, (P, B, W, L))
    persistence = P.mean(axis=0)
    height = np.array([np.median(B[P[:, i], i]) if P[:, i].any() else 0.0 for i in range(len(grid))])
    width = np.array([np.median(W[P[:, i], i]) if P[:, i].any() else 0.0 for i in range(len(grid))])
    mask = band & (persistence >= RV2_PERSIST_MIN) & (height >= RV2_PROM_MIN)
    score = persistence * height
    cand, _ = signal.find_peaks(np.where(mask, score, 0.0), distance=8)
    res = [{"hz": round(float(grid[i]), 1),
            "persistence": round(float(persistence[i]), 3),
            "prominence_db": round(float(height[i]), 2),
            "width_oct": round(float(width[i]), 3),
            "q_est": round(_rv2_q_from_width(width[i]), 1) if width[i] > 0 else None,
            "score": round(float(score[i]), 3),
            # per active segment: is this resonance present there (drives local correction)
            "_presence": [bool(v) for v in P[:, i]]} for i in cand]
    res.sort(key=lambda d: -d["score"])
    lpers = L.mean(axis=0)
    lc, _ = signal.find_peaks(np.where(band & (lpers >= 0.8), lpers, 0.0), distance=8)
    tonal = sorted([{"hz": round(float(grid[i]), 1), "persistence": round(float(lpers[i]), 3)} for i in lc],
                   key=lambda d: -d["persistence"])[:10]
    return {"resonances": res, "tonal_lines": tonal, "segments": int(len(P)),
            "_seg_starts": [int(s) for s in active], "_seg_n": int(seg_n)}


def _peaking_sos(f0, gain_db, q, sr):
    """RBJ peaking EQ biquad as SOS."""
    A = 10.0 ** (gain_db / 40.0)
    w = 2.0 * np.pi * f0 / sr
    al = np.sin(w) / (2.0 * q)
    b = np.array([1 + al * A, -2 * np.cos(w), 1 - al * A])
    a = np.array([1 + al / A, -2 * np.cos(w), 1 - al / A])
    return np.concatenate([b / a[0], a / a[0]])[np.newaxis, :]


def _presence_weight(n_samples, sr, seg_starts, seg_n, presence, fade_s=0.5):
    """Per-sample weight 0..1: 1 inside segments where the resonance is present, raised-cosine
    smoothed over fade_s; 0 elsewhere (audio there stays bit-exact)."""
    w = np.zeros(n_samples)
    for st, on in zip(seg_starts, presence):
        if on:
            w[st:st + seg_n] = 1.0
    k = max(3, int(fade_s * sr) | 1)
    win = np.hanning(k)
    w = signal.fftconvolve(w, win / win.sum(), mode="same")
    w = np.clip(w, 0.0, 1.0)
    w[w < 1e-4] = 0.0
    w[w > 1.0 - 1e-4] = 1.0
    return w


def apply_resonance_correction(audio, sr, resonances, depth=1.0, max_cut_db=8.0, max_bands=3,
                               q_min=2.0, q_max=16.0, timeline=None):
    """
    Matched correction of resonant colouring: a zero-phase peaking cut at each detected
    resonance with gain = -depth * measured height (capped), Q from the measured width.
    Zero-phase via sosfiltfilt with half the gain per pass (magnitudes multiply, so the
    total cut equals the target).

    timeline = {'seg_starts': [...], 'seg_n': n} (from detect_resonances_v2) makes the
    correction LOCAL in time: y = x + w(t) * (cut(x) - x), w = 1 only in segments where
    that resonance was detected (its '_presence'), 0.5 s raised-cosine transitions.
    Because cut(x) is zero-phase, the blend is a smooth time-varying cut depth (no comb
    filtering), and audio where w = 0 is untouched. Without timeline: static, whole track.
    Returns (audio, applied_bands).
    """
    out = np.asarray(audio, dtype=np.float64)
    applied = []
    for r in resonances[:max_bands]:
        cut = float(min(max_cut_db, depth * r["prominence_db"]))
        if cut < 0.5:
            continue
        q = float(np.clip(r.get("q_est") or 6.0, q_min, q_max))
        f0 = float(min(r["hz"], 0.45 * sr))
        cut_sig = signal.sosfiltfilt(_peaking_sos(f0, -cut / 2.0, q, sr), out, axis=0)
        coverage = 1.0
        if timeline is not None and r.get("_presence") is not None:
            w = _presence_weight(len(out), sr, timeline["seg_starts"], timeline["seg_n"], r["_presence"])
            out = out + w[:, None] * (cut_sig - out) if out.ndim == 2 else out + w * (cut_sig - out)
            coverage = float(np.mean(w))
        else:
            out = cut_sig
        applied.append({"hz": round(f0, 1), "cut_db": round(cut, 2), "q": round(q, 2),
                        "time_coverage": round(coverage, 3)})
    return out.astype(np.float32), applied

# -----------------------------------------------------------------------------
# 3. DYNAMIC ANTI-AI DE-HARSHING (ENVELOPE-FOLLOWING MULTI-BAND DUCKER)
# -----------------------------------------------------------------------------

def dynamic_deharsh(audio, sr, center_freq=5000.0, q=2.8, depth=1.0, calibrated=False):
    """
    Dynamic De-Harshing filter: Isolates the harsh resonant frequency band and
    attenuates it proportionally when excessive energy is detected.

    calibrated=False (legacy, default - the sound of all masters up to 3.1):
        expected_ratio = bw / (1.35 * f) compares a BANDWIDTH ratio with an
        AMPLITUDE ratio. Amplitudes of broadband material scale with
        sqrt(bandwidth), so the expected level is set ~6 dB too low and the
        band is ducked by ~5.5 dB even on flat white / pink noise with no
        resonance (a static-like cut plus the dynamic action on top).
    calibrated=True:
        expected_ratio = sqrt(bw_harsh / bw_ref) from the actual band edges, so
        flat-spectrum material is left essentially untouched and ducking only
        starts when the band genuinely stands out from its surroundings.
    """
    audio = ensure_stereo(audio)
    nyq = 0.5 * sr
    center_freq = np.clip(center_freq, 1200.0, nyq - 200.0)
    bw = center_freq / max(0.5, q)
    f_low = max(200.0, center_freq - bw * 0.5) / nyq
    f_high = min(nyq - 50.0, center_freq + bw * 0.5) / nyq

    # 1. Bandpass filter to isolate the target harsh band
    b_bp, a_bp = signal.butter(2, [f_low, f_high], btype='band')
    harsh_band = signal.filtfilt(b_bp, a_bp, audio, axis=0)

    # 2. Broad reference band (1.8 kHz - 12 kHz) to compare relative spectral balance
    f_ref_low = max(600.0, center_freq * 0.4) / nyq
    f_ref_high = min(nyq - 50.0, center_freq * 1.8) / nyq
    b_ref, a_ref = signal.butter(2, [f_ref_low, f_ref_high], btype='band')
    ref_band = signal.filtfilt(b_ref, a_ref, audio, axis=0)

    # 3. Envelope followers: peak across channels, then zero-phase (filtfilt) 35 Hz 1st-order
    #    low-pass - symmetric smoothing (~4.5 ms time constant), no separate attack/release.
    harsh_mono = np.max(np.abs(harsh_band), axis=1)
    ref_mono = np.max(np.abs(ref_band), axis=1)

    b_env, a_env = signal.butter(1, 35.0 / (0.5 * sr), btype='low')
    env_harsh = signal.filtfilt(b_env, a_env, harsh_mono)
    env_ref = signal.filtfilt(b_env, a_env, ref_mono)

    # 4. Compute dynamic attenuation factor
    # Expected band-to-reference amplitude ratio for a flat spectral distribution
    if calibrated:
        bw_harsh_hz = (f_high - f_low) * nyq
        bw_ref_hz = (f_ref_high - f_ref_low) * nyq
        expected_ratio = float(np.sqrt(bw_harsh_hz / max(1.0, bw_ref_hz)))
    else:
        expected_ratio = bw / (center_freq * 1.35)  # legacy (see docstring)
    excess = np.maximum(0.0, env_harsh - env_ref * expected_ratio)
    
    # Gain ducking: duck_amount up to 0.85 -> up to ~16.5 dB in-band reduction on harsh resonance spikes
    duck_amount = np.clip((excess / (env_harsh + 1e-6)) * depth, 0.0, 0.85)

    # 5. Apply dynamic attenuation strictly to the isolated band
    attenuation = duck_amount[:, np.newaxis] * harsh_band
    deharsh_audio = audio - attenuation
    return deharsh_audio.astype(np.float32)

# -----------------------------------------------------------------------------
# 4. TRUE-PEAK BRICKWALL LIMITER WITH 4X POLYPHASE OVERSAMPLING
# -----------------------------------------------------------------------------

PRECISE_VERIFY_OVERSAMPLE = 16  # verification factor of the precise pass: worst-case under-read cos(pi/2k) = -0.04 dB at Nyquist (4X: -0.69 dB)
PRECISE_MAX_PASSES = 16  # stress signals converge ~30 % per pass; music needs 0-1


def _tp_envelope_1x(x, k=PRECISE_VERIFY_OVERSAMPLE, block_s=5.0, pad=1024):
    """Per-1X-sample true-peak envelope: max |x| over the k sub-points of each sample
    (and over channels), computed in padded blocks so memory stays bounded."""
    n = len(x)
    env = np.empty(n, dtype=np.float64)
    blk = max(1, int(block_s * 48000))
    for a in range(0, n, blk):
        b = min(n, a + blk)
        lo, hi = max(0, a - pad), min(n, b + pad)
        up = signal.resample_poly(x[lo:hi], k, 1, axis=0)
        pk = np.max(np.abs(up), axis=1)[(a - lo) * k:(b - lo) * k]
        env[a:b] = pk.reshape(b - a, k).max(axis=1)
    return np.maximum(env, np.max(np.abs(x), axis=1))


def _upsampled_abs_max(x, k, block_s=10.0, pad=1024):
    """max over channels of |resample_poly(x, k, 1)| at every k-X sample, computed in padded
    blocks: the same numbers as the full-length call (the FIR needs < pad input samples of
    context), without holding a k-times float64 copy of the whole signal (DEV note 40)."""
    x = np.asarray(x)
    if x.ndim == 1:
        x = x[:, None]
    n = len(x)
    out = np.empty(n * k, dtype=np.float64)
    blk = max(1, int(block_s * 48000))
    for a in range(0, n, blk):
        b = min(n, a + blk)
        lo, hi = max(0, a - pad), min(n, b + pad)
        up = signal.resample_poly(x[lo:hi], k, 1, axis=0)
        out[a * k:b * k] = np.max(np.abs(up), axis=1)[(a - lo) * k:(b - lo) * k]
    return out


def _upsampled_peak(x, k, block_s=10.0, pad=1024):
    """max(|resample_poly(x, k, 1)|) over all samples and channels: the same number as
    np.max(_upsampled_abs_max(x, k)), but keeps only one block's k-X copy in memory
    instead of an n*k envelope (a 15-min track: ~1.4 GB less)."""
    x = np.asarray(x)
    if x.ndim == 1:
        x = x[:, None]
    n = len(x)
    peak = 0.0
    blk = max(1, int(block_s * 48000))
    for a in range(0, n, blk):
        b = min(n, a + blk)
        lo, hi = max(0, a - pad), min(n, b + pad)
        up = signal.resample_poly(x[lo:hi], k, 1, axis=0)
        peak = max(peak, float(np.max(np.abs(up[(a - lo) * k:(b - lo) * k]))))
    return peak


def _tp_envelope_runs(x, mask, env, k=PRECISE_VERIFY_OVERSAMPLE, pad=256):
    """Recomputes `env` at k X only on the runs where `mask` is True (in place)."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return env
    n = len(x)
    cuts = np.flatnonzero(np.diff(idx) > 2 * pad)
    starts = np.concatenate([[idx[0]], idx[cuts + 1]])
    ends = np.concatenate([idx[cuts], [idx[-1]]]) + 1
    sub = 5 * 48000            # a long run (dense material) is measured in 5 s pieces (DEV note 40)
    for a0, b0 in zip(starts, ends):
        a0, b0 = max(0, a0 - pad // 4), min(n, b0 + pad // 4)
        for a in range(a0, b0, sub):
            b = min(b0, a + sub)
            lo, hi = max(0, a - pad), min(n, b + pad)
            up = signal.resample_poly(x[lo:hi], k, 1, axis=0)
            pk = np.max(np.abs(up), axis=1)[(a - lo) * k:(b - lo) * k]
            env[a:b] = np.maximum(pk.reshape(b - a, k).max(axis=1), np.max(np.abs(x[a:b]), axis=1))
    return env


def _precise_gain_pass(limited_1x, sr, target_ceiling, internal_ceiling):
    """Removes residual true-peak overs with smooth gain (no saturation, no clamp).
    Returns the corrected audio; audio with no over at 16X is returned unchanged."""
    win = int(0.002 * sr) | 1
    b_rel, a_rel = signal.butter(1, 30.0 / (0.5 * sr), btype='low')
    # the 16X envelope can read up to cos(pi/32) = -0.042 dB low at Nyquist: verify against that bound
    verify_ceiling = target_ceiling * np.cos(np.pi / (2 * PRECISE_VERIFY_OVERSAMPLE))
    # cheap 4X screen first; 4X reads at most cos(pi/8) = -0.69 dB low, so only samples
    # within 0.75 dB of the ceiling can hide an over and get the 16X measurement
    env = _tp_envelope_1x(limited_1x, k=4)
    env = _tp_envelope_runs(limited_1x, env > verify_ceiling * 10.0 ** (-0.75 / 20.0), env)
    for _ in range(PRECISE_MAX_PASSES):
        if np.max(env) <= verify_ceiling:
            break
        # only the overs are corrected (to the internal ceiling); everything else keeps gain 1
        need = np.where(env > verify_ceiling, internal_ceiling / (env + 1e-12), 1.0)
        hold = minimum_filter1d(need, size=win, origin=0)
        g = np.minimum(need, signal.filtfilt(b_rel, a_rel, hold))
        g = np.where(np.abs(g - 1.0) < 1e-9, 1.0, g)
        limited_1x = limited_1x * g[:, None]
        # only samples whose gain changed can have a new envelope
        env = _tp_envelope_runs(limited_1x, g < 1.0, env)
    return limited_1x


def _true_peak_limiter_block(audio, sr, target_ceiling_db=-0.3, oversample=4, legacy_limiter=False, precise=False):
    """
    Core 4x polyphase oversampled brickwall limiter for audio segment.
    P0-2 Refactored: Computes gain reduction envelope on 4X True-Peak signal and applies
    it directly to 1X signal without audio resampling or global tanh degradation.
    Preserves bit-identical pristine audio outside peak events (residual error <= -80 dBFS).
    """
    is_1d = audio.ndim == 1
    if is_1d:
        audio = audio[:, None]

    orig_len = len(audio)
    target_ceiling = 10.0 ** (target_ceiling_db / 20.0)

    # Legacy limiter implementation retained for backwards-compatibility comparison
    if legacy_limiter:
        audio_4x = signal.resample_poly(audio, up=oversample, down=1, axis=0)
        sr_4x = sr * oversample
        peak_4x = float(np.max(np.abs(audio_4x)))
        if peak_4x <= target_ceiling:
            tp_db = float(20.0 * np.log10(max(1e-9, peak_4x)))
            out_aud = audio.squeeze() if is_1d else audio
            return out_aud.astype(np.float32), round(tp_db, 2)
        max_sample_4x = np.max(np.abs(audio_4x), axis=1)
        internal_ceiling = target_ceiling * (10.0 ** (-0.15 / 20.0))
        needed_gain = np.minimum(1.0, internal_ceiling / (max_sample_4x + 1e-12))
        win_size = int(0.0015 * sr_4x) | 1
        gain_ahead = minimum_filter1d(needed_gain, size=win_size, origin=0)
        b_rel, a_rel = signal.butter(1, 30.0 / (0.5 * sr_4x), btype='low')
        gain_smooth = signal.filtfilt(b_rel, a_rel, gain_ahead)
        gain_final_4x = np.minimum(needed_gain, gain_smooth)
        limited_4x = audio_4x * gain_final_4x[:, None]
        limited_1x = signal.resample_poly(limited_4x, up=1, down=oversample, axis=0)
        if len(limited_1x) > orig_len:
            limited_1x = limited_1x[:orig_len]
        elif len(limited_1x) < orig_len:
            pad = np.zeros((orig_len - len(limited_1x), limited_1x.shape[1]), dtype=limited_1x.dtype)
            limited_1x = np.vstack([limited_1x, pad])
        excess = np.maximum(0.0, np.abs(limited_1x) - target_ceiling)
        if np.any(excess > 0.0):
            limited_1x = np.tanh(limited_1x / target_ceiling) * target_ceiling
        actual_tp = float(np.max(np.abs(limited_4x)))
        tp_db = float(20.0 * np.log10(max(1e-9, actual_tp)))
        if is_1d:
            limited_1x = limited_1x.squeeze()
        return limited_1x.astype(np.float32), round(tp_db, 2)

    # 1. 4X Polyphase upsampling to detect inter-sample peaks (block-wise: only the per-sample
    #    peak is needed, not the 4X copy of the signal)
    sr_4x = sr * oversample

    # Clean Chain (precise) measures block-wise: same peaks within 1 float32 LSB, a fraction of
    # the memory. Classic 3.1 keeps the full-length call so its output stays bit-for-bit 3.1.
    lean = bool(precise)
    if lean:
        max_sample_4x = _upsampled_abs_max(audio, oversample)
    else:
        max_sample_4x = np.max(np.abs(signal.resample_poly(audio, up=oversample, down=1, axis=0)), axis=1)
    internal_ceiling = target_ceiling * (10.0 ** (-0.20 / 20.0))

    # Also account for 1X sample peaks directly
    max_sample_1x = np.max(np.abs(audio), axis=1)
    rep_1x_peaks = np.repeat(max_sample_1x, oversample)[:len(max_sample_4x)]
    combined_peaks_4x = np.maximum(max_sample_4x, rep_1x_peaks)

    needed_gain = np.minimum(1.0, internal_ceiling / (combined_peaks_4x + 1e-12))
    del max_sample_4x, rep_1x_peaks, combined_peaks_4x

    # Fast lookahead minimum filter (2 ms)
    win_size = int(0.002 * sr_4x) | 1
    gain_ahead = minimum_filter1d(needed_gain, size=win_size, origin=0)

    # Smooth release filter
    b_rel, a_rel = signal.butter(1, 30.0 / (0.5 * sr_4x), btype='low')
    gain_smooth = signal.filtfilt(b_rel, a_rel, gain_ahead)
    del gain_ahead
    gain_final_4x = np.minimum(needed_gain, gain_smooth)
    del gain_smooth, needed_gain

    # 2. Downsample gain envelope to 1X via minimum pooling
    pad_len = int(np.ceil(len(gain_final_4x) / oversample) * oversample)
    if pad_len > len(gain_final_4x):
        gain_final_4x = np.pad(gain_final_4x, (0, pad_len - len(gain_final_4x)), mode='edge')
    gain_1x = np.min(gain_final_4x[:orig_len * oversample].reshape(orig_len, oversample), axis=1)

    # 3. Apply gain directly to original 1X audio (zero filtering on audio!)
    limited_1x = audio * gain_1x[:, None]

    # 3b. Precise pass (Clean Chain 3.2): re-measure at 16X and correct residual overs
    #     with smooth gain, so the tanh guard and the hard clamp below normally have
    #     nothing left to do (they are what created new inter-sample peaks on dense HF).
    if precise:
        limited_1x = _precise_gain_pass(limited_1x, sr, target_ceiling, internal_ceiling)

    # 4. Localized True-Peak verification & windowed guard (NO global tanh!)
    del gain_final_4x
    if lean:
        max_tp_4x = _upsampled_abs_max(limited_1x, oversample)
    else:
        max_tp_4x = np.max(np.abs(signal.resample_poly(limited_1x, up=oversample, down=1, axis=0)), axis=1)
    tp_overshoot_4x = max_tp_4x > target_ceiling
    sample_overshoot_1x = np.max(np.abs(limited_1x), axis=1) > target_ceiling

    if np.any(tp_overshoot_4x) or np.any(sample_overshoot_1x):
        tp_ov_1x = np.any(tp_overshoot_4x[:orig_len * oversample].reshape(orig_len, oversample), axis=1)
        ov_mask = tp_ov_1x | sample_overshoot_1x
        overshoot_samples = int(np.count_nonzero(ov_mask))
        max_excess = float(max(np.max(max_tp_4x - target_ceiling), np.max(np.abs(limited_1x) - target_ceiling)))
        logger.warning(
            "Limiter post-decimation safety guard triggered: overshoot_samples=%d total_samples=%d max_excess=%.6f ceiling_db=%.2f",
            overshoot_samples,
            int(limited_1x.size),
            max_excess,
            target_ceiling_db,
        )
        expand_samples = int(0.015 * sr)
        kernel = np.ones(2 * expand_samples + 1, dtype=bool)
        ov_expanded = np.convolve(ov_mask.astype(float), kernel.astype(float), mode='same') > 0
        smooth_mask = signal.convolve(ov_expanded.astype(float), np.hanning(int(0.005 * sr)), mode='same')
        smooth_mask = np.clip(smooth_mask / max(1e-6, np.max(smooth_mask)), 0.0, 1.0)[:, None]
        tanh_audio = np.tanh(limited_1x / target_ceiling) * target_ceiling
        limited_1x = limited_1x * (1.0 - smooth_mask) + tanh_audio * smooth_mask

    limited_1x = np.clip(limited_1x, -target_ceiling, target_ceiling)

    # Measure final true peak
    if lean:
        actual_tp = _upsampled_peak(limited_1x, 4)
    else:
        res_l = signal.resample_poly(limited_1x[:, 0], 4, 1)
        res_r = signal.resample_poly(limited_1x[:, 1], 4, 1)
        actual_tp = float(max(np.max(np.abs(res_l)), np.max(np.abs(res_r))))
    true_peak_db = float(20.0 * np.log10(max(1e-9, actual_tp)))

    if is_1d:
        limited_1x = limited_1x.squeeze()
    return limited_1x.astype(np.float32), round(true_peak_db, 2)


def true_peak_limiter(audio, sr, target_ceiling_db=-0.3, oversample=4, legacy_limiter=False, precise=False):
    """
    True-Peak Brickwall Limiter with 4x Polyphase Oversampling.
    Includes seamless chunking protection for long audio files (>3 minutes) to guarantee zero OOM.
    """
    audio = ensure_stereo(audio)
    orig_len = len(audio)
    max_chunk_samples = int(120 * sr)  # 2 minutes per chunk

    if orig_len <= max_chunk_samples:
        return _true_peak_limiter_block(audio, sr, target_ceiling_db, oversample, legacy_limiter=legacy_limiter, precise=precise)

    # Chunked streaming processing with 1.0 s raised-cosine equal-GAIN crossfades
    # (fade_in + fade_out = 1: correct for the strongly correlated overlapping chunks)
    fade_len = int(1.0 * sr)
    step = max_chunk_samples - fade_len
    out_audio = np.zeros_like(audio, dtype=np.float32)
    max_tp_db = -99.0

    for start_idx in range(0, orig_len, step):
        end_idx = min(start_idx + max_chunk_samples, orig_len)
        chunk = audio[start_idx:end_idx]
        proc_chunk, tp_db = _true_peak_limiter_block(chunk, sr, target_ceiling_db, oversample, legacy_limiter=legacy_limiter, precise=precise)
        max_tp_db = max(max_tp_db, tp_db)

        chunk_len = len(proc_chunk)
        if start_idx == 0:
            out_audio[0:chunk_len] = proc_chunk
        else:
            overlap = min(fade_len, chunk_len)
            t_fade = np.linspace(0.0, 1.0, overlap)[:, None]
            fade_in = 0.5 * (1.0 - np.cos(np.pi * t_fade))
            fade_out = 1.0 - fade_in
            out_audio[start_idx:start_idx + overlap] = (
                out_audio[start_idx:start_idx + overlap] * fade_out +
                proc_chunk[:overlap] * fade_in
            )
            if chunk_len > overlap:
                out_audio[start_idx + overlap:start_idx + chunk_len] = proc_chunk[overlap:]

    logger.info(
        "Limiter chunked processing complete: total_frames=%d sr=%d step=%d fade_samples=%d max_tp_db=%.2f",
        orig_len,
        sr,
        step,
        fade_len,
        round(max_tp_db, 2),
    )
    return out_audio.astype(np.float32), round(max_tp_db, 2)


def saturate_vocal_oversampled(audio: np.ndarray, sr: int = 48000, drive: float = 1.08, ceiling: float = 0.96, oversample: int = 4) -> np.ndarray:
    """4x Polyphase Oversampled Vocal Saturation to prevent HF foldback aliasing (P1-2)."""
    if drive <= 1.0001:
        return audio.astype(np.float32)
    orig_len = len(audio)
    is_1d = (audio.ndim == 1)
    if is_1d:
        audio = audio[:, np.newaxis]
    up_sr = sr * oversample
    audio_up = signal.resample_poly(audio, up_sr, sr, axis=0)
    sat_up = np.tanh(audio_up * drive) * ceiling
    audio_down = signal.resample_poly(sat_up, sr, up_sr, axis=0)
    if len(audio_down) > orig_len:
        audio_down = audio_down[:orig_len]
    elif len(audio_down) < orig_len:
        pad = np.zeros((orig_len - len(audio_down), audio_down.shape[1]), dtype=audio_down.dtype)
        audio_down = np.vstack([audio_down, pad])
    if is_1d:
        audio_down = audio_down.squeeze()
    return audio_down.astype(np.float32)


def soft_clip_oversampled(x: np.ndarray, sr: int, threshold: float = 0.95, oversample: int = 4) -> np.ndarray:
    """
    soft_clip (tanh) evaluated at 4x polyphase oversampling.
    tanh creates odd harmonics without bound; at 1x every harmonic above Nyquist
    folds back as inharmonic aliasing (measured -31 / -33 dB on drum / bass stages).
    At 4x those harmonics land below the 4x Nyquist and are removed by the
    decimation filter. Small-signal response is identical to soft_clip.
    """
    orig_len = len(x)
    is_1d = (x.ndim == 1)
    if is_1d:
        x = x[:, np.newaxis]
    x_up = signal.resample_poly(x, oversample, 1, axis=0)
    y = signal.resample_poly(np.tanh(x_up / threshold) * threshold, 1, oversample, axis=0)
    if len(y) > orig_len:
        y = y[:orig_len]
    elif len(y) < orig_len:
        y = np.vstack([y, np.zeros((orig_len - len(y), y.shape[1]), dtype=y.dtype)])
    return y[:, 0] if is_1d else y


def enhance_drum_transients(drums, sr, punch_factor=1.0):
    """
    Enhances acoustic transient impact using dual attack/release envelope followers.
    Avoids differentiating noise floor (unlike np.diff) and focuses on true punch.
    """
    drums = ensure_stereo(drums)
    if punch_factor <= 1.01:
        return drums

    drums_clean = butter_highpass(drums, 28, sr, order=4)
    abs_d = np.abs(drums_clean)

    # Fast envelope: 1st-order 250 Hz low-pass (time constant ~0.64 ms)
    b_fast, a_fast = signal.butter(1, 250.0 / (0.5 * sr), btype='low')
    env_fast = signal.lfilter(b_fast, a_fast, abs_d, axis=0)

    # Slow envelope: 1st-order 25 Hz low-pass (time constant ~6.4 ms)
    b_slow, a_slow = signal.butter(1, 25.0 / (0.5 * sr), btype='low')
    env_slow = signal.lfilter(b_slow, a_slow, abs_d, axis=0)

    # Transient impulse = positive difference between fast attack and slow body
    transient = np.maximum(0.0, env_fast - env_slow)
    p_trans = np.percentile(transient, 99.8)

    attack_mask = np.clip((transient / max(1e-6, p_trans)) * (punch_factor - 1.0) * 0.45, 0.0, 0.6)
    drums_proc = drums_clean * (1.0 + attack_mask)
    return soft_clip_oversampled(drums_proc, sr, 0.98).astype(np.float32)

# -----------------------------------------------------------------------------
# 6. COMPARATIVE METRICS & SPECTRAL CURVES
# -----------------------------------------------------------------------------

def measure_true_peak_per_channel(audio: np.ndarray) -> tuple:
    """Measures 4x Polyphase True-Peak per channel (L, R, and max) in dBFS."""
    st = ensure_stereo(audio)
    # Blocked: no full-length 4x float64 copy per channel (that was ~2.5 GB on a 15-min track)
    tp_l = float(20.0 * np.log10(max(1e-12, _upsampled_peak(st[:, 0], 4))))
    tp_r = float(20.0 * np.log10(max(1e-12, _upsampled_peak(st[:, 1], 4))))
    return round(tp_l, 2), round(tp_r, 2), round(max(tp_l, tp_r), 2)


def apply_match_input_loudness(
    master_audio: np.ndarray,
    sr: int,
    orig_audio: np.ndarray = None,
    orig_path: str = None,
    target_ceiling_db: float = -0.3,
):
    """
    Trial Feature: Match Input Loudness (Preserve original source loudness).
    1. Measures BS.1770-4 Integrated Loudness of original track and master.
    2. Computes required gain: delta_lufs = lufs_orig - lufs_master.
    3. Evaluates True-Peak Headroom: headroom_db = target_ceiling_db - tp_master_max.
    4. Headroom Guard Rule:
       - If delta_lufs <= headroom_db (or attenuation):
           applied_gain_db = delta_lufs
           status = "FULL_MATCH"
           reason = f"Loudness matched 100% within True-Peak ceiling headroom (gain: {applied_gain_db:+.2f} dB)"
       - If delta_lufs > headroom_db:
           if headroom_db < 0:
               applied_gain_db = headroom_db
               status = "CEILING_ATTENUATED"
               reason = (f"Master True-Peak ({tp_max_before:.2f} dBFS) exceeded ceiling ({target_ceiling_db:.2f} dBFS). "
                         f"Attenuated by {applied_gain_db:.2f} dB to enforce ceiling.")
           else:
               applied_gain_db = max(0.0, headroom_db)
               status = "CEILING_LIMITED"
               deficit = delta_lufs - applied_gain_db
               reason = (f"Gain capped at +{applied_gain_db:.2f} dB to prevent exceeding "
                         f"ceiling of {target_ceiling_db:.2f} dBFS (deficit: {deficit:.2f} LUFS)")
    5. Applies constant linear gain: out_audio = master_audio * (10 ** (applied_gain_db / 20.0)).
    6. Re-measures post-matching: lufs_achieved, per-channel true_peak.
    """
    master_audio = ensure_stereo(master_audio)
    tp_l_before, tp_r_before, tp_max_before = measure_true_peak_per_channel(master_audio)
    lufs_master = calc_integrated_lufs(master_audio, sr)

    if orig_audio is None and orig_path and os.path.exists(orig_path):
        try:
            orig_audio, _ = sf.read(orig_path)
        except Exception:
            orig_audio = None

    if orig_audio is None:
        report = {
            "enabled": True,
            "status": "REFERENCE_UNAVAILABLE",
            "reason": "Reference mix file not provided and could not be located in folder hierarchy.",
            "reference_track_path": None,
            "lufs_orig": None,
            "lufs_master_before": round(float(lufs_master), 2),
            "lufs_master_after": round(float(lufs_master), 2),
            "applied_gain_db": 0.0,
            "target_ceiling_db": round(float(target_ceiling_db), 2),
            "true_peak_before_l_dbfs": tp_l_before,
            "true_peak_before_r_dbfs": tp_r_before,
            "true_peak_before_max_dbfs": tp_max_before,
            "true_peak_after_l_dbfs": tp_l_before,
            "true_peak_after_r_dbfs": tp_r_before,
            "true_peak_after_max_dbfs": tp_max_before,
            "headroom_available_db": round(float(target_ceiling_db - tp_max_before), 2),
            "ceiling_exceeded": False,
        }
        return master_audio, report

    orig_audio = ensure_stereo(orig_audio)
    lufs_orig = calc_integrated_lufs(orig_audio, sr)

    delta_lufs = float(lufs_orig - lufs_master)
    headroom_db = float(target_ceiling_db - tp_max_before)

    if delta_lufs <= headroom_db:
        applied_gain_db = delta_lufs
        status = "FULL_MATCH"
        reason = f"Loudness matched 100% within True-Peak ceiling headroom (gain: {applied_gain_db:+.2f} dB)"
    else:
        if headroom_db < 0:
            applied_gain_db = headroom_db
            status = "CEILING_ATTENUATED"
            reason = (f"Master True-Peak ({tp_max_before:.2f} dBFS) exceeded ceiling ({target_ceiling_db:.2f} dBFS). "
                      f"Attenuated by {applied_gain_db:.2f} dB to enforce ceiling.")
        else:
            applied_gain_db = max(0.0, headroom_db)
            status = "CEILING_LIMITED"
            deficit = delta_lufs - applied_gain_db
            reason = (f"Gain capped at +{applied_gain_db:.2f} dB to prevent exceeding "
                      f"ceiling of {target_ceiling_db:.2f} dBFS (deficit: {deficit:.2f} LUFS)")

    linear_scale = 10.0 ** (applied_gain_db / 20.0)
    matched_audio = np.ascontiguousarray(master_audio * linear_scale, dtype=np.float32)

    tp_l_after, tp_r_after, tp_max_after = measure_true_peak_per_channel(matched_audio)
    lufs_after = calc_integrated_lufs(matched_audio, sr)

    report = {
        "enabled": True,
        "status": status,
        "reference_track_path": orig_path,
        "lufs_orig": round(float(lufs_orig), 2),
        "lufs_master_before": round(float(lufs_master), 2),
        "lufs_master_after": round(float(lufs_after), 2),
        "lufs_target_deficit": round(float(delta_lufs - applied_gain_db), 2) if status == "CEILING_LIMITED" else 0.0,
        "applied_gain_db": round(float(applied_gain_db), 4),
        "target_ceiling_db": round(float(target_ceiling_db), 2),
        "true_peak_before_l_dbfs": tp_l_before,
        "true_peak_before_r_dbfs": tp_r_before,
        "true_peak_before_max_dbfs": tp_max_before,
        "true_peak_after_l_dbfs": tp_l_after,
        "true_peak_after_r_dbfs": tp_r_after,
        "true_peak_after_max_dbfs": tp_max_after,
        "headroom_available_db": round(headroom_db, 2),
        "ceiling_exceeded": bool(tp_max_after > target_ceiling_db + 0.05),
        "reason": reason,
    }
    return matched_audio, report


def calc_audio_metrics(orig, proc, sr, params=None):
    """Calculates detailed comparative metrics, True-Peak, LUFS, and FFT curves."""
    if params is None:
        params = DEFAULT_PARAMS

    orig = ensure_stereo(orig)
    proc = ensure_stereo(proc)

    p_orig = float(np.max(np.abs(orig)))
    p_proc = float(np.max(np.abs(proc)))
    rms_orig = float(np.sqrt(np.mean(orig**2)))
    rms_proc = float(np.sqrt(np.mean(proc**2)))

    # True-Peak (full-file 4x polyphase ITU-R BS.1770-5 check)
    # 4X true peak measured block-wise: same reading, without two full-length float64 4X copies
    # of the track (2.9 GB on a 3.5 min track, DEV note 43)
    true_peak_orig_db = float(20.0 * np.log10(max(1e-9, _upsampled_peak(orig, 4))))
    true_peak_proc_db = float(20.0 * np.log10(max(1e-9, _upsampled_peak(proc, 4))))

    # Integrated LUFS loudness
    lufs_orig = calc_integrated_lufs(orig, sr)
    lufs_proc = calc_integrated_lufs(proc, sr)

    # Infrasonic reduction (< 32Hz)
    sub_cut = float(params.get('sub_cutoff', 32.0))
    b_sub, a_sub = signal.butter(4, min(sub_cut, sr*0.45) / (sr * 0.5), btype='low')
    sub_orig = signal.filtfilt(b_sub, a_sub, orig, axis=0)
    sub_proc = signal.filtfilt(b_sub, a_sub, proc, axis=0)
    sub_orig_rms = float(np.sqrt(np.mean(sub_orig**2)))
    sub_proc_rms = float(np.sqrt(np.mean(sub_proc**2)))
    del sub_orig, sub_proc          # full-length copies: free them at once (DEV note 43)
    sub_reduction = float(20 * np.log10(max(1e-9, sub_orig_rms) / max(1e-9, sub_proc_rms)))

    # Low-end side reduction (mono solidification < 120Hz)
    mono_cross = float(params.get('mono_crossover', 120.0))
    b_low, a_low = signal.butter(4, min(mono_cross, sr*0.45) / (sr * 0.5), btype='low')
    low_orig = signal.filtfilt(b_low, a_low, orig, axis=0)
    low_proc = signal.filtfilt(b_low, a_low, proc, axis=0)
    low_side_orig = (low_orig[:, 0] - low_orig[:, 1]) * 0.5
    low_side_proc = (low_proc[:, 0] - low_proc[:, 1]) * 0.5
    low_side_orig_rms = float(np.sqrt(np.mean(low_side_orig**2)))
    low_side_proc_rms = float(np.sqrt(np.mean(low_side_proc**2)))
    del low_side_orig, low_side_proc
    mono_side_reduction = float(20 * np.log10(max(1e-9, low_side_orig_rms) / max(1e-9, low_side_proc_rms)))

    # Highs stereo expansion
    b_high, a_high = signal.butter(4, min(mono_cross * 2.0, sr*0.45) / (sr * 0.5), btype='high')
    high_orig = signal.filtfilt(b_high, a_high, orig, axis=0)
    high_proc = signal.filtfilt(b_high, a_high, proc, axis=0)
    high_side_orig = (high_orig[:, 0] - high_orig[:, 1]) * 0.5
    high_side_proc = (high_proc[:, 0] - high_proc[:, 1]) * 0.5
    high_side_orig_rms = float(np.sqrt(np.mean(high_side_orig**2)))
    high_side_proc_rms = float(np.sqrt(np.mean(high_side_proc**2)))
    del high_orig, high_proc, high_side_orig, high_side_proc
    stereo_expansion = float(20 * np.log10(max(1e-9, high_side_proc_rms) / max(1e-9, high_side_orig_rms)))

    # Harsh frequency reduction
    deharsh_f = float(params.get('deharsh_freq', 5000.0))
    f_low = max(500.0, deharsh_f * 0.95) / (sr * 0.5)
    f_high = min(sr * 0.49, deharsh_f * 1.05) / (sr * 0.5)
    b_harsh, a_harsh = signal.butter(2, [f_low, f_high], btype='band')
    harsh_orig = signal.filtfilt(b_harsh, a_harsh, orig, axis=0)
    harsh_proc = signal.filtfilt(b_harsh, a_harsh, proc, axis=0)
    harsh_orig_rms = float(np.sqrt(np.mean(harsh_orig**2)))
    harsh_proc_rms = float(np.sqrt(np.mean(harsh_proc**2)))
    del harsh_orig, harsh_proc
    harsh_reduction = float(20 * np.log10(max(1e-9, harsh_orig_rms) / max(1e-9, harsh_proc_rms)))

    # Compute Welch spectral curves (120 log points 20Hz - 20kHz)
    analysis_len = min(len(orig), sr * 15)
    mid_start = max(0, len(orig) // 2 - analysis_len // 2)
    sample_o = np.mean(orig[mid_start:mid_start + analysis_len], axis=1)
    sample_p = np.mean(proc[mid_start:mid_start + analysis_len], axis=1)

    f, pxx_o = signal.welch(sample_o, fs=sr, nperseg=min(4096, len(sample_o)))
    _, pxx_p = signal.welch(sample_p, fs=sr, nperseg=min(4096, len(sample_p)))

    # Gain match sample_p to sample_o to compute isolated Delta residue spectrum
    gain_match = float(np.sqrt(np.mean(sample_o**2)) / max(1e-9, np.sqrt(np.mean(sample_p**2))))
    sample_delta = sample_o - (sample_p * gain_match)
    _, pxx_d = signal.welch(sample_delta, fs=sr, nperseg=min(4096, len(sample_delta)))

    freq_pts = np.geomspace(20.0, min(20000.0, sr * 0.49), 120)
    curve_o = np.interp(freq_pts, f, 10.0 * np.log10(np.maximum(pxx_o, 1e-12)))
    curve_p = np.interp(freq_pts, f, 10.0 * np.log10(np.maximum(pxx_p, 1e-12)))
    curve_d_raw = np.interp(freq_pts, f, 10.0 * np.log10(np.maximum(pxx_d, 1e-12)))
    # Calibrated visual residue curve (+22 dB boost, clamped -74 dB to -10 dB)
    # Brings isolated removed noise/whistle/rumble profile directly onto the audible visible scale
    curve_d = np.clip(curve_d_raw + 22.0, -74.0, -10.0)

    # Sub-bass & Full-band Phase Correlation
    sub_corr_orig = float(np.sum(low_orig[:, 0] * low_orig[:, 1]) / max(1e-9, np.sqrt(np.sum(low_orig[:, 0]**2) * np.sum(low_orig[:, 1]**2))))
    sub_corr_proc = float(np.sum(low_proc[:, 0] * low_proc[:, 1]) / max(1e-9, np.sqrt(np.sum(low_proc[:, 0]**2) * np.sum(low_proc[:, 1]**2))))
    full_corr_orig = float(np.sum(orig[:, 0] * orig[:, 1]) / max(1e-9, np.sqrt(np.sum(orig[:, 0]**2) * np.sum(orig[:, 1]**2))))
    full_corr_proc = float(np.sum(proc[:, 0] * proc[:, 1]) / max(1e-9, np.sqrt(np.sum(proc[:, 0]**2) * np.sum(proc[:, 1]**2))))

    # Crest Factor & Peak-to-Loudness Ratio (PLR)
    p_orig_db = float(20.0 * np.log10(max(1e-9, p_orig)))
    p_proc_db = float(20.0 * np.log10(max(1e-9, p_proc)))
    rms_orig_db = float(20.0 * np.log10(max(1e-9, rms_orig)))
    rms_proc_db = float(20.0 * np.log10(max(1e-9, rms_proc)))
    crest_factor_orig_db = round(p_orig_db - rms_orig_db, 2)
    crest_factor_proc_db = round(p_proc_db - rms_proc_db, 2)
    plr_orig_db = round(true_peak_orig_db - lufs_orig, 2)
    plr_proc_db = round(true_peak_proc_db - lufs_proc, 2)

    # 4-Band Energy Shift
    bands = [
        ('sub', 20.0, 120.0),
        ('body', 120.0, 2000.0),
        ('presence', 2000.0, 8000.0),
        ('air', 8000.0, min(22000.0, sr * 0.49))
    ]
    shifts = {}
    for b_name, b_low_f, b_high_f in bands:
        try:
            b_filt, a_filt = signal.butter(2, [b_low_f / (sr * 0.5), b_high_f / (sr * 0.5)], btype='band')
            b_o = signal.filtfilt(b_filt, a_filt, orig, axis=0)
            b_p = signal.filtfilt(b_filt, a_filt, proc, axis=0)
            rms_bo = float(np.sqrt(np.mean(b_o**2)))
            rms_bp = float(np.sqrt(np.mean(b_p**2)))
            shifts[b_name] = round(float(20.0 * np.log10(max(1e-9, rms_bp) / max(1e-9, rms_bo))), 2)
        except Exception:
            shifts[b_name] = 0.0

    # Waveform preview envelope (300 points)
    n_points = 300
    chunk = len(orig) // n_points
    if chunk > 0:
        wave_o = np.max(np.abs(orig[:chunk * n_points].reshape(n_points, chunk, -1)), axis=(1, 2))
        wave_p = np.max(np.abs(proc[:chunk * n_points].reshape(n_points, chunk, -1)), axis=(1, 2))
    else:
        wave_o = np.max(np.abs(orig), axis=1)
        wave_p = np.max(np.abs(proc), axis=1)

    # 2048-point oscilloscope snapshot from the loudest peak section
    scope_len = 2048
    if len(orig) >= scope_len:
        loudest_idx = int(np.argmax(np.abs(sample_o)))
        start_idx = max(0, min(len(orig) - scope_len, mid_start + loudest_idx - scope_len // 2))
        s_o = orig[start_idx:start_idx + scope_len, 0]
        s_p = proc[start_idx:start_idx + scope_len, 0]
        byte_o = [int(np.clip(round(128.0 + float(x) * 127.0), 0, 255)) for x in s_o]
        byte_p = [int(np.clip(round(128.0 + float(x) * 127.0), 0, 255)) for x in s_p]
    else:
        byte_o = [128] * scope_len
        byte_p = [128] * scope_len

    return {
        'peak_orig_db': round(float(20 * np.log10(max(1e-9, p_orig))), 2),
        'peak_proc_db': round(float(20 * np.log10(max(1e-9, p_proc))), 2),
        'true_peak_orig_db': round(true_peak_orig_db, 2),
        'true_peak_proc_db': round(true_peak_proc_db, 2),
        'lufs_orig': lufs_orig,
        'lufs_proc': lufs_proc,
        'rms_orig_db': round(float(20 * np.log10(max(1e-9, rms_orig))), 2),
        'rms_proc_db': round(float(20 * np.log10(max(1e-9, rms_proc))), 2),
        'sub_reduction_db': round(max(0.0, sub_reduction), 2),
        'mono_side_reduction_db': round(max(0.0, mono_side_reduction), 2),
        'stereo_expansion_db': round(max(0.0, stereo_expansion), 2),
        'harsh_reduction_db': round(max(0.0, harsh_reduction), 2),
        'duration_sec': round(len(orig) / float(sr), 2),
        'sample_rate': int(sr),
        'fft_freqs': [round(float(x), 1) for x in freq_pts],
        'fft_orig_db': [round(float(x), 1) for x in curve_o],
        'fft_proc_db': [round(float(x), 1) for x in curve_p],
        'fft_delta_db': [round(float(x), 1) for x in curve_d],
        'fft_delta_display_offset_db': 22.0,  # curve_d = residue + 22 dB, clamped [-74, -10] (display only)
        'sub_phase_corr_orig': round(float(np.clip(sub_corr_orig, -1.0, 1.0)), 2),
        'sub_phase_corr_proc': round(float(np.clip(sub_corr_proc, -1.0, 1.0)), 2),
        'full_phase_corr_orig': round(float(np.clip(full_corr_orig, -1.0, 1.0)), 2),
        'full_phase_corr_proc': round(float(np.clip(full_corr_proc, -1.0, 1.0)), 2),
        'crest_factor_orig_db': crest_factor_orig_db,
        'crest_factor_proc_db': crest_factor_proc_db,
        'plr_orig_db': plr_orig_db,
        'plr_proc_db': plr_proc_db,
        'energy_shift_sub_db': shifts.get('sub', 0.0),
        'energy_shift_body_db': shifts.get('body', 0.0),
        'energy_shift_presence_db': shifts.get('presence', 0.0),
        'energy_shift_air_db': shifts.get('air', 0.0),
        'waveform_orig': [round(float(x), 3) for x in wave_o],
        'waveform_proc': [round(float(x), 3) for x in wave_p],
        'scope_sample_orig': byte_o,
        'scope_sample_proc': byte_p
    }

# -----------------------------------------------------------------------------
# 6b. MEASURED SPECTRAL DIAGNOSIS (single source of truth for console + certificate)
# -----------------------------------------------------------------------------
# Every line shown to the user is computed from THIS track's audio. Nothing is a
# canned claim: a defect is reported only if measured, and "fixed" only if the
# measurement after processing shows it. Status: 'issue' | 'warn' | 'ok' | 'info'.
# Thresholds (engineering conventions, documented here, not taste):
DIAG_TP_STREAMING_DBTP = -1.0     # streaming / EBU R128 max true-peak recommendation
DIAG_CLIP_LEVEL = 0.9999          # |x| at or above this counts as a full-scale sample
DIAG_CLIP_RUN = 3                 # >= 3 consecutive full-scale samples = clipped plateau
DIAG_SUBCORR_WARN = 0.9           # low-band L/R correlation below this = wide / smeared low end
DIAG_SUBCORR_ISSUE = 0.5          # below this = strong decorrelation; < 0 = anti-phase
DIAG_INFRA_WARN_DB = -35.0        # energy below sub cutoff relative to total
DIAG_INFRA_ISSUE_DB = -25.0
DIAG_RES_ISSUE_DB = 3.0           # persistent resonance height (detector v2)


def _energy_below_db(mono, sr, f_cut):
    """Energy below f_cut relative to the total (dB), from a Welch power spectrum with < 0.25 Hz
    bins (4 s window), so the band edge is sharp.

    The earlier measure low-passed the signal (4th order, zero-phase) and took its power. That
    filter still passes the 32-60 Hz sub-bass, which on modern tracks is hundreds of times
    stronger than real infrasound, so nearly every bass-heavy track, including PHARMAKON's own
    masters after the infrasonic high-pass, was reported as having infrasonic energy
    (e.g. -27.5 dB reported vs -47 dB actually below 32 Hz)."""
    x = np.asarray(mono, dtype=np.float64)
    if len(x) < 16:
        return -200.0
    nper = int(min(len(x), 2 ** int(np.ceil(np.log2(4 * sr)))))     # >= 4 s window: < 0.25 Hz bins
    f, pxx = signal.welch(x, fs=sr, window='blackmanharris', nperseg=nper, noverlap=nper // 2)   # low side lobes
    tot = float(np.sum(pxx)) + 1e-30
    return float(10 * np.log10(float(np.sum(pxx[f < f_cut])) / tot + 1e-20))


def _diag_item(key, label, status, text, value=None):
    return {"key": key, "label": label, "status": status, "text": text, "value": value}


def _clipped_runs(x):
    a = np.max(np.abs(ensure_stereo(np.asarray(x))), axis=1) >= DIAG_CLIP_LEVEL
    if not a.any():
        return 0
    edges = np.diff(np.concatenate([[0], a.astype(np.int8), [0]]))
    starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]
    return int(np.sum((ends - starts) >= DIAG_CLIP_RUN))


def _band_rel_change_db(orig, proc, sr, f_lo, f_hi):
    """Band level change relative to the overall level change (so limiter / loudness gain
    is not mistaken for an EQ change)."""
    nyq = 0.5 * sr
    f_hi = min(f_hi, nyq * 0.98)
    if f_lo >= f_hi:
        return 0.0
    sos = signal.butter(2, [f_lo, f_hi], btype='band', fs=sr, output='sos')
    mo, mp = np.mean(orig, axis=1), np.mean(proc, axis=1)
    bo = np.sqrt(np.mean(signal.sosfiltfilt(sos, mo) ** 2)) + 1e-12
    bp = np.sqrt(np.mean(signal.sosfiltfilt(sos, mp) ** 2)) + 1e-12
    ro, rp = np.sqrt(np.mean(mo ** 2)) + 1e-12, np.sqrt(np.mean(mp ** 2)) + 1e-12
    return float(20 * np.log10(bp / bo) - 20 * np.log10(rp / ro))


def build_spectral_diagnosis(orig, proc, sr, metrics, params=None, extra=None):
    """
    Measured Mastering & Spectral Diagnosis for one track.
    orig / proc: audio before / after processing. metrics: calc_audio_metrics output.
    extra: pipeline facts - sound_profile, antidote_v2_corrections (or None if not run),
    deharsh_freq_used, tape_stage_gain_db, target_ceiling_db, mode ('full' | 'stems').
    """
    p = params or {}
    e = extra or {}
    orig = ensure_stereo(np.asarray(orig, dtype=np.float64))
    proc = ensure_stereo(np.asarray(proc, dtype=np.float64))
    n = min(len(orig), len(proc))
    orig, proc = orig[:n], proc[:n]
    ceiling = float(e.get('target_ceiling_db', p.get('target_ceiling_db', -0.3)))
    src, trt, seal = [], [], []

    # --- SOURCE: peaks / clipping
    tp_o = float(metrics.get('true_peak_orig_db', 0.0))
    runs = _clipped_runs(orig)
    if runs > 0 or tp_o > 0.0:
        st = 'issue'
        txt = f"True-Peak {tp_o:+.2f} dBTP" + (f", {runs} clipped run(s) at full scale" if runs else ", inter-sample overs above 0 dBFS")
    elif tp_o > DIAG_TP_STREAMING_DBTP:
        st, txt = 'warn', f"True-Peak {tp_o:+.2f} dBTP - above the {DIAG_TP_STREAMING_DBTP:.0f} dBTP streaming recommendation; no clipped samples"
    else:
        st, txt = 'ok', f"True-Peak {tp_o:+.2f} dBTP - headroom OK, no clipping"
    src.append(_diag_item('peak', 'Peak / Clipping', st, txt, tp_o))

    # --- SOURCE: persistent resonances (detector v2, measured on the original)
    res_src = detect_resonances_v2(orig, sr)["resonances"]
    if res_src:
        top = res_src[:3]
        st = 'issue' if top[0]['prominence_db'] >= DIAG_RES_ISSUE_DB else 'warn'
        txt = "; ".join(f"{r['hz']:.0f} Hz +{r['prominence_db']:.1f} dB ({r['persistence']:.0%} of track)" for r in top)
    else:
        st, txt = 'ok', "No persistent resonant colouring found (2-9 kHz)"
    src.append(_diag_item('resonance', 'AI Resonance', st, txt,
                          [{k: v for k, v in r.items() if not k.startswith('_')} for r in res_src[:5]]))

    # --- SOURCE: low-end stereo phase
    c_o = metrics.get('sub_phase_corr_orig')
    if c_o is None:
        src.append(_diag_item('sub_phase', 'Sub-Bass Phase', 'info', 'not measured'))
    else:
        c_o = float(c_o)
        if c_o < 0:
            st, txt = 'issue', f"Low-band L/R correlation {c_o:+.2f} - anti-phase (cancels in mono / club systems)"
        elif c_o < DIAG_SUBCORR_ISSUE:
            st, txt = 'issue', f"Low-band L/R correlation {c_o:+.2f} - strongly decorrelated low end"
        elif c_o < DIAG_SUBCORR_WARN:
            st, txt = 'warn', f"Low-band L/R correlation {c_o:+.2f} - partly wide low end"
        else:
            st, txt = 'ok', f"Low-band L/R correlation {c_o:+.2f} - coherent"
        src.append(_diag_item('sub_phase', 'Sub-Bass Phase', st, txt, c_o))

    # --- SOURCE: infrasonic energy
    sub_cut = float(p.get('sub_cutoff', 32.0))
    mo = np.mean(orig, axis=1)
    infra_db = _energy_below_db(mo, sr, sub_cut)
    if infra_db > DIAG_INFRA_ISSUE_DB:
        st = 'issue'
    elif infra_db > DIAG_INFRA_WARN_DB:
        st = 'warn'
    else:
        st = 'ok'
    src.append(_diag_item('infrasonic', 'Infrasonic Energy', st,
                          f"Energy below {sub_cut:.0f} Hz: {infra_db:.1f} dB of total", infra_db))

    # --- SOURCE: dynamics (information, not a defect by itself)
    src.append(_diag_item('dynamics', 'Dynamics', 'info',
                          f"Crest factor {metrics.get('crest_factor_orig_db')} dB, PLR {metrics.get('plr_orig_db')} dB"))

    # --- TREATMENT: true-peak ceiling
    tp_p = float(metrics.get('true_peak_proc_db', 0.0))
    held = tp_p <= ceiling + 0.05
    trt.append(_diag_item('true_peak', '4x True-Peak', 'ok' if held else 'issue',
                          f"Output {tp_p:+.2f} dBTP (ceiling {ceiling:+.1f} dBTP {'held' if held else 'EXCEEDED'})", tp_p))
    trt.append(_diag_item('loudness', 'Integrated Loudness', 'info',
                          f"{metrics.get('lufs_orig')} -> {metrics.get('lufs_proc')} LUFS (ITU-R BS.1770-4)",
                          metrics.get('lufs_proc')))

    # --- TREATMENT: Antidote v2 (what was cut) + what remains after processing
    cors = e.get('antidote_v2_corrections')
    res_after = detect_resonances_v2(proc, sr)["resonances"]
    max_after = res_after[0]['prominence_db'] if res_after else 0.0
    if cors is None:
        txt = "Not run in this mode (Classic 3.1 or stems)"
        st = 'info'
    elif cors:
        txt = "; ".join(f"{c['hz']:.0f} Hz cut {c['cut_db']:.1f} dB, Q {c['q']:.1f}, "
                        f"{c.get('time_coverage', 1.0):.0%} of track" for c in cors)
        st = 'ok'
    else:
        txt, st = "No correction needed (no persistent resonance)", 'ok'
    txt += (f" | after: strongest remaining {res_after[0]['hz']:.0f} Hz +{max_after:.1f} dB" if res_after
            else " | after: no persistent resonance")
    if res_after and max_after >= DIAG_RES_ISSUE_DB:
        st = 'warn'
    trt.append(_diag_item('antidote', 'Auto Antidote v2', st, txt,
                          {"corrections": cors, "after_max_db": round(float(max_after), 2)}))

    # --- TREATMENT: de-harsher band (signed, relative to overall level)
    fdh = float(e.get('deharsh_freq_used', p.get('deharsh_freq', 5000.0)))
    dh = _band_rel_change_db(orig, proc, sr, fdh * 0.9, fdh * 1.1)
    trt.append(_diag_item('deharsh', 'Dynamic De-Harshing', 'info',
                          f"{fdh:.0f} Hz band {dh:+.2f} dB relative to overall level", round(dh, 2)))

    # --- TREATMENT: low end
    c_p = metrics.get('sub_phase_corr_proc')
    if c_p is not None and c_o is not None:
        trt.append(_diag_item('sub_phase', 'Low-End Mono', 'ok' if float(c_p) >= DIAG_SUBCORR_WARN else 'warn',
                              f"Low-band correlation {float(c_o):+.2f} -> {float(c_p):+.2f} "
                              f"(mono below {float(p.get('mono_crossover', 120.0)):.0f} Hz)", float(c_p)))

    # --- TREATMENT: infrasonic cut
    mp = np.mean(proc, axis=1)
    infra_after = _energy_below_db(mp, sr, sub_cut)
    trt.append(_diag_item('infrasonic', 'Infrasonic Cut', 'ok' if infra_after <= DIAG_INFRA_WARN_DB else 'warn',
                          f"Energy below {sub_cut:.0f} Hz: {infra_db:.1f} -> {infra_after:.1f} dB of total", infra_after))

    # --- TREATMENT: saturation operating level
    prof = e.get('sound_profile', 'Clean Chain 3.2')
    tg = e.get('tape_stage_gain_db')
    if tg is None:
        sat_txt = "Not applied in this mode" if e.get('mode') == 'stems' else "Source-dependent operating level (Classic 3.1)"
    else:
        sat_txt = f"Calibrated operating level (input aligned by {tg:+.1f} dB, restored after)"
    trt.append(_diag_item('saturation', 'Tape Saturation', 'info', sat_txt, tg))

    # --- TREATMENT: tonal balance (relative to overall level) and dynamics
    tb = {name: round(_band_rel_change_db(orig, proc, sr, lo, hi), 2)
          for name, lo, hi in (('sub', 20, 120), ('body', 120, 2000), ('presence', 2000, 5000),
                               ('brilliance', 5000, 10000), ('air', 10000, 20000))}
    trt.append(_diag_item('tonal_balance', 'Tonal Balance', 'info',
                          ", ".join(f"{k} {v:+.1f} dB" for k, v in tb.items()) + " (relative to overall level)", tb))
    trt.append(_diag_item('dynamics', 'Dynamics', 'info',
                          f"Crest factor {metrics.get('crest_factor_orig_db')} -> {metrics.get('crest_factor_proc_db')} dB, "
                          f"PLR {metrics.get('plr_orig_db')} -> {metrics.get('plr_proc_db')} dB"))

    # --- SEAL: only statements that are true for this file
    seal.append(f"True-Peak {tp_p:+.2f} dBTP measured with 4x oversampling" +
                (" - ceiling held" if held else " - CEILING EXCEEDED"))
    seal.append(("Meets the -1 dBTP streaming recommendation" if tp_p <= DIAG_TP_STREAMING_DBTP
                 else "For streaming / EBU R128 delivery export with a -1.0 dBTP ceiling"))
    seal.append("Loudness: ITU-R BS.1770-4 meter verified against EBU Tech 3341 cases 1-5")
    return {"profile": prof, "mode": e.get('mode', 'full'), "source": src, "treatment": trt, "seal": seal,
            "tonal_balance_rel_db": tb}

# -----------------------------------------------------------------------------
# 7. MAIN MASTERING DSP PIPELINE
# -----------------------------------------------------------------------------

# -----------------------------------------------------------------------------
# PSYCHOACOUSTIC HARMONIC AIR EXCITER (>16 kHz SILK SYNTHESIZER)
# -----------------------------------------------------------------------------

def harmonic_air_exciter(audio, sr, drive=0.12, cutoff=15500.0, donor_band=(8000.0, 12500.0), oversample=4):
    """
    Psychoacoustic Harmonic Air Exciter with 4X Polyphase Anti-Aliasing:
    Restores lost high-frequency acoustic sheen (>16 kHz) truncated by
    neural vocoders and lossy codecs without amplifying baseline quantization noise.
    
    Employs 4X polyphase upsampling to completely eliminate 3rd-harmonic aliasing
    reflections, followed by pre-filter soft tanh saturation and steep 4th-order zero-phase highpass.
    """
    if drive <= 0.001 or sr < 38000:
        return audio

    audio = ensure_stereo(audio)
    orig_len = len(audio)
    nyq = 0.5 * sr
    low_cut = donor_band[0] / nyq
    high_cut = min(donor_band[1], nyq - 50.0) / nyq

    if low_cut >= high_cut or high_cut >= 1.0:
        return audio

    # 1. Extract intact donor band
    b_donor, a_donor = signal.butter(2, [low_cut, high_cut], btype='bandpass')
    donor = signal.filtfilt(b_donor, a_donor, audio, axis=0)

    # 2. 4X Polyphase Oversampling to expand Nyquist headroom (e.g. 48kHz -> 192kHz)
    # Eliminates all foldover aliasing from 2nd (up to 25 kHz) and 3rd harmonics (up to 37.5 kHz)
    donor_4x = signal.resample_poly(donor, oversample, 1, axis=0)
    sr_4x = sr * oversample
    nyq_4x = 0.5 * sr_4x

    # 3. Asymmetric non-linear harmonic generation in 4X oversampled domain
    harmonics_4x = donor_4x + 0.65 * (donor_4x ** 2) - 0.25 * (donor_4x ** 3)

    # 4. Pre-filter analog tanh saturation (tames harmonic peaks BEFORE highpass)
    harmonics_4x = np.tanh(harmonics_4x * 2.2) * 0.45

    # 5. Steep 4th-order Highpass filter (cuts all low-frequency intermodulation products)
    f_hp = min(cutoff, nyq_4x - 100.0) / nyq_4x
    b_air, a_air = signal.butter(4, f_hp, btype='highpass')
    air_4x = signal.filtfilt(b_air, a_air, harmonics_4x, axis=0)

    # 6. Polyphase downsampling back to original 1X sample rate
    air_layer = signal.resample_poly(air_4x, 1, oversample, axis=0)
    if len(air_layer) > orig_len:
        air_layer = air_layer[:orig_len]
    elif len(air_layer) < orig_len:
        pad = np.zeros((orig_len - len(air_layer), air_layer.shape[1]), dtype=air_layer.dtype)
        air_layer = np.vstack([air_layer, pad])

    # 7. Coherent silk blend into master audio
    excited_audio = audio + air_layer * drive
    return excited_audio.astype(np.float32)


def align_sub_phase(drums, bass, sr, max_lag_ms=3.0, crossover_freq=100.0):
    """
    Automatic Low-End Phase Alignment (Sub Sync):
    - Linear crossover isolates sub-band (<100 Hz) from upper attack (>100 Hz).
    - Cross-correlation scans window +-max_lag_ms for coherent crest lockstep.
    - Polarity flip detection (180 deg) resolves destructive anti-phase cancellation.
    - Applies phase alignment strictly to the sub-band (<100 Hz), leaving upper
      transients untouched so rhythm, pick attacks, and project grid timing never smear.
    """
    drums = ensure_stereo(drums)
    bass = ensure_stereo(bass)
    orig_len = len(bass)
    nyq = 0.5 * sr

    # 1. Crossover: isolate sub-band from upper harmonics/attacks
    f_cross = min(crossover_freq, nyq - 20.0) / nyq
    b_low, a_low = signal.butter(2, f_cross, btype='low')
    b_hi, a_hi = signal.butter(2, f_cross, btype='high')

    bass_sub = signal.filtfilt(b_low, a_low, bass, axis=0)
    bass_high = signal.filtfilt(b_hi, a_hi, bass, axis=0)

    drum_sub = signal.filtfilt(b_low, a_low, np.mean(drums, axis=1))
    bass_sub_mono = np.mean(bass_sub, axis=1)

    # 2. Cross-correlation in window +- max_lag_ms
    max_lag = int(max_lag_ms * 0.001 * sr)
    corr = signal.correlate(drum_sub, bass_sub_mono, mode='full')
    lags = signal.correlation_lags(len(drum_sub), len(bass_sub_mono), mode='full')

    center = len(corr) // 2
    window = slice(center - max_lag, center + max_lag + 1)
    search_corr = corr[window]
    search_lags = lags[window]

    max_idx = np.argmax(search_corr)
    min_idx = np.argmin(search_corr)

    # If negative trough is deeper than positive peak, invert polarity (180 deg)
    if abs(search_corr[min_idx]) > search_corr[max_idx]:
        polarity = -1.0
        best_lag = search_lags[min_idx]
    else:
        polarity = 1.0
        best_lag = search_lags[max_idx]

    # 3. Apply phase shift strictly to sub-band (<100 Hz) via circular roll + zero edge padding
    aligned_sub = np.roll(bass_sub * polarity, best_lag, axis=0)
    if best_lag > 0:
        aligned_sub[:best_lag] = 0
    elif best_lag < 0:
        aligned_sub[best_lag:] = 0

    # 4. Recombine phase-locked sub with pristine upper transient attack
    aligned_bass = (aligned_sub + bass_high)[:orig_len]

    # P0-1 Sub-Sync Energy Guard:
    # If sub-sum (<100 Hz) drops > -0.1 dB or crossover band (85-120 Hz) drops > -1.0 dB, reject shift
    try:
        b_sub100, a_sub100 = signal.butter(4, 100.0 / nyq, btype="low")
        sum_orig = signal.filtfilt(b_sub100, a_sub100, (drums + bass).astype(np.float64), axis=0)
        sum_proc = signal.filtfilt(b_sub100, a_sub100, (drums + aligned_bass).astype(np.float64), axis=0)
        sub_gain_db = 20.0 * np.log10(max(1e-12, np.sqrt(np.mean(sum_proc ** 2))) / max(1e-12, np.sqrt(np.mean(sum_orig ** 2))))

        b_band, a_band = signal.butter(2, [85.0 / nyq, min(120.0, nyq - 10.0) / nyq], btype="band")
        b85_orig = np.sqrt(np.mean(signal.filtfilt(b_band, a_band, bass.astype(np.float64), axis=0) ** 2))
        b85_proc = np.sqrt(np.mean(signal.filtfilt(b_band, a_band, aligned_bass.astype(np.float64), axis=0) ** 2))
        b85_diff = 20.0 * np.log10(max(1e-12, b85_proc) / max(1e-12, b85_orig))

        if sub_gain_db < -0.1 or (b85_diff < -1.0 and sub_gain_db < 0.5):
            return bass.astype(np.float32), 0, 1.0
    except Exception:
        pass
    logger.info(
        "Sub-Sync legacy alignment: sr=%d max_lag_ms=%.2f crossover_hz=%.1f best_lag_samples=%d polarity=%.1f",
        sr,
        max_lag_ms,
        crossover_freq,
        int(best_lag),
        float(polarity),
    )
    return aligned_bass.astype(np.float32), int(best_lag), float(polarity)

# Preserve explicit reference to legacy Sub-Sync implementation (P0-1)
align_sub_phase_legacy = align_sub_phase


def _evaluate_limiter_aware_candidates(
    d_win_sub,
    b_win_sub,
    raw_b_full,
    raw_d_full,
    sr,
    max_lag,
    limiter_penalty=1.20,
):
    """
    Evaluates Candidate 1 Virtual Micro-Limiter Cost Function:
        J(tau) = Delta E_sub(tau) - lambda * max(0, Delta Peak(tau))
    Penalizes positive peak growth to prevent downstream brickwall compressor squashing.
    """
    lags = np.arange(-max_lag, max_lag + 1)
    raw_b_mono = np.mean(raw_b_full, axis=1) if raw_b_full.ndim > 1 else raw_b_full
    raw_d_mono = np.mean(raw_d_full, axis=1) if raw_d_full.ndim > 1 else raw_d_full

    raw_sub_sum = d_win_sub + b_win_sub
    raw_full_sum = raw_d_mono + raw_b_mono

    rms_raw_sub = float(np.sqrt(np.mean(np.square(raw_sub_sum)) + 1e-12))
    peak_raw_full = float(np.max(np.abs(raw_full_sum)))
    peak_ref = max(peak_raw_full, float(np.max(np.abs(raw_d_mono))), float(np.max(np.abs(raw_b_mono))))

    best_lag = 0
    best_pol = 1.0
    best_score = -999.0

    for pol in [1.0, -1.0]:
        for lag in lags:
            cand_b_sub = np.roll(b_win_sub * pol, lag)
            cand_b_full = np.roll(raw_b_mono * pol, lag)
            if lag > 0:
                cand_b_sub[:lag] = b_win_sub[:lag]
                cand_b_full[:lag] = raw_b_mono[:lag]
            elif lag < 0:
                cand_b_sub[lag:] = b_win_sub[lag:]
                cand_b_full[lag:] = raw_b_mono[lag:]

            cand_sub_sum = d_win_sub + cand_b_sub
            cand_full_sum = raw_d_mono + cand_b_full

            rms_cand_sub = float(np.sqrt(np.mean(np.square(cand_sub_sum)) + 1e-12))
            sub_gain_db = 20.0 * np.log10(max(1e-12, rms_cand_sub) / max(1e-12, rms_raw_sub))

            peak_cand_full = float(np.max(np.abs(cand_full_sum)))
            delta_peak_db = 20.0 * np.log10(max(1e-12, peak_cand_full) / max(1e-12, peak_ref))

            # Virtual Micro-Limiter Cost Function J(tau)
            score = sub_gain_db - limiter_penalty * max(0.0, delta_peak_db)

            if score > best_score:
                best_score = score
                best_lag = int(lag)
                best_pol = pol

    return best_lag, best_pol


def align_sub_phase_limiter_aware(
    drums,
    bass,
    sr,
    max_lag_ms=3.0,
    min_gain_db=0.15,
    limiter_penalty=1.20,
    crossover_hz=100.0,
    window_sec=0.20,
    pre_trigger_sec=0.010,
    max_xover_drop_db=0.50,
    min_signal_rms_dbfs=-50.0,
):
    """
    PHARMAKON 3.0: Limiter-Aware Transient-Guarded Sub-Sync Phase Alignment Engine.
    
    Eliminates "The Price of Alignment" (instantaneous True-Peak inflation triggering
    downstream brickwall limiter over-compression) via a Virtual Micro-Limiter Cost Function:
        J(tau) = Delta E_sub(tau) - lambda * max(0, Delta Peak(tau))
    
    Guarantees:
    - Independent kick-transient windowing (Tukey alpha=0.30) with partition-of-unity overlap-add.
    - Zero comb-filter notch degradation in the crossover region (85-120 Hz).
    - Strict Safe-Bypass for acoustic/ambient stems with sub-energy floor (< -50 dBFS).
    """
    drums_stereo = ensure_stereo(drums)
    bass_stereo = ensure_stereo(bass)
    n_samples = len(bass_stereo)

    # Sub-band isolation (< crossover_hz)
    sub_drums = butter_lowpass(np.mean(drums_stereo, axis=1), crossover_hz, sr, order=2)
    sub_bass = butter_lowpass(np.mean(bass_stereo, axis=1), crossover_hz, sr, order=2)

    # Safe-Bypass Check 1: Infrasonic energy floor (< min_signal_rms_dbfs, e.g. -50 dBFS)
    rms_d = float(np.sqrt(np.mean(np.square(sub_drums)) + 1e-12))
    rms_b = float(np.sqrt(np.mean(np.square(sub_bass)) + 1e-12))
    floor_lin = 10.0 ** (min_signal_rms_dbfs / 20.0)

    if rms_d < floor_lin or rms_b < floor_lin:
        meta = {
            "method": "LimiterAware_3.0",
            "events_detected": 0,
            "events_corrected": 0,
            "events_polarity_inverted": 0,
            "safe_path_engaged": True,
            "reason": f"low_energy_sub_threshold (rms_d={20*np.log10(rms_d):.1f}dBFS, rms_b={20*np.log10(rms_b):.1f}dBFS)",
            "average_shift_ms": 0.0,
            "applied_shifts_ms": [],
            "applied_polarities": [],
        }
        return bass_stereo.copy().astype(np.float32), meta

    # Kick Onset Detection: Energy envelope follower on lowpass drum stem
    env = np.abs(sub_drums)
    win_len = int(round(0.005 * sr))
    env_smooth = np.convolve(env, np.ones(win_len) / win_len, mode="same")
    env_max = float(np.max(env_smooth))
    if env_max < 1e-6:
        meta = {
            "method": "LimiterAware_3.0",
            "events_detected": 0,
            "events_corrected": 0,
            "events_polarity_inverted": 0,
            "safe_path_engaged": True,
            "reason": "drum_envelope_silent",
            "average_shift_ms": 0.0,
            "applied_shifts_ms": [],
            "applied_polarities": [],
        }
        return bass_stereo.copy().astype(np.float32), meta

    peak_threshold = max(0.01, float(env_max * 0.15))
    min_dist_samples = int(round(0.12 * sr))
    kick_peaks, _ = signal.find_peaks(env_smooth, height=peak_threshold, distance=min_dist_samples)

    if len(kick_peaks) == 0:
        meta = {
            "method": "LimiterAware_3.0",
            "events_detected": 0,
            "events_corrected": 0,
            "events_polarity_inverted": 0,
            "safe_path_engaged": True,
            "reason": "no_kick_peaks_detected",
            "average_shift_ms": 0.0,
            "applied_shifts_ms": [],
            "applied_polarities": [],
        }
        return bass_stereo.copy().astype(np.float32), meta

    win_samples = int(round(window_sec * sr))
    pre_samples = int(round(pre_trigger_sec * sr))
    max_lag = int(round(max_lag_ms * 1e-3 * sr))

    # Output starts as the untouched bass; accepted shifts are crossfaded in with
    # the Tukey taper: y = y_prev * (1 - w) + shifted * w. Rejected events leave
    # the bass bit-exact, and overlapping windows stay continuous because each
    # window blends onto the current output (w = 0 at window edges).
    bass_out = bass_stereo.astype(np.float64).copy()

    events_corrected = 0
    applied_shifts = []
    applied_polarities = []

    full_win_len = pre_samples + win_samples
    taper = signal.windows.tukey(full_win_len, alpha=0.30)[:, np.newaxis]

    # Pre-calculate bandpass filter coefficients for 85-120 Hz crossover audit
    nyq = 0.5 * sr
    bp_b, bp_a = signal.butter(2, [max(10.0, 85.0) / nyq, min(nyq - 10.0, 120.0) / nyq], btype="bandpass")

    for k_idx in kick_peaks:
        w_start = max(0, k_idx - pre_samples)
        w_end = min(n_samples, w_start + full_win_len)
        actual_len = w_end - w_start
        if actual_len < max_lag * 2 + 10:
            continue

        w_taper = taper[:actual_len]
        d_sub_win = sub_drums[w_start:w_end]
        b_sub_win = sub_bass[w_start:w_end]
        raw_b_segment = bass_stereo[w_start:w_end]
        raw_d_segment = drums_stereo[w_start:w_end]

        best_lag, best_pol = _evaluate_limiter_aware_candidates(
            d_sub_win,
            b_sub_win,
            raw_b_segment,
            raw_d_segment,
            sr,
            max_lag,
            limiter_penalty=limiter_penalty,
        )

        shifted_b = np.roll(raw_b_segment * best_pol, best_lag, axis=0)
        if best_lag > 0:
            shifted_b[:best_lag] = raw_b_segment[:best_lag]
        elif best_lag < 0:
            shifted_b[best_lag:] = raw_b_segment[best_lag:]

        # Safe path verification
        raw_sub_sum = d_sub_win + b_sub_win
        cand_b_sub = np.roll(b_sub_win * best_pol, best_lag)
        if best_lag > 0:
            cand_b_sub[:best_lag] = b_sub_win[:best_lag]
        elif best_lag < 0:
            cand_b_sub[best_lag:] = b_sub_win[best_lag:]
        cand_sub_sum = d_sub_win + cand_b_sub
        rms_raw = float(np.sqrt(np.mean(np.square(raw_sub_sum)) + 1e-12))
        rms_cand = float(np.sqrt(np.mean(np.square(cand_sub_sum)) + 1e-12))
        gain_db = 20.0 * np.log10(max(1e-12, rms_cand) / max(1e-12, rms_raw))

        raw_peak = float(np.max(np.abs(raw_d_segment + raw_b_segment)))
        cand_peak = float(np.max(np.abs(raw_d_segment + shifted_b)))
        peak_diff_db = 20.0 * np.log10(max(1e-12, cand_peak) / max(1e-12, raw_peak))

        # Crossover band (85-120 Hz) loss check
        b85_raw = float(np.sqrt(np.mean(np.square(signal.filtfilt(bp_b, bp_a, raw_b_segment, axis=0))) + 1e-12))
        b85_cand = float(np.sqrt(np.mean(np.square(signal.filtfilt(bp_b, bp_a, shifted_b, axis=0))) + 1e-12))
        xover_drop_db = 20.0 * np.log10(max(1e-12, b85_cand) / max(1e-12, b85_raw))

        # Safe-path acceptance rule
        effective_net_db = gain_db - max(0.0, peak_diff_db)
        accept = (effective_net_db >= min_gain_db) and (xover_drop_db >= -max_xover_drop_db)

        if accept:
            bass_out[w_start:w_end] = bass_out[w_start:w_end] * (1.0 - w_taper) + shifted_b * w_taper
            events_corrected += 1
            applied_shifts.append(best_lag * 1000.0 / sr)
            applied_polarities.append(float(best_pol))
        else:
            applied_shifts.append(0.0)
            applied_polarities.append(1.0)

    final_bass = bass_out[:n_samples].astype(np.float32)

    meta = {
        "method": "LimiterAware_3.0",
        "events_detected": len(kick_peaks),
        "events_corrected": events_corrected,
        "events_polarity_inverted": int(sum(1 for p in applied_polarities if p < 0)),
        "safe_path_engaged": (events_corrected == 0),
        "average_shift_ms": float(np.mean(np.abs(applied_shifts))) if applied_shifts else 0.0,
        "applied_shifts_ms": [float(s) for s in applied_shifts],
        "applied_polarities": [float(p) for p in applied_polarities],
        "min_gain_db_threshold": min_gain_db,
    }
    logger.info(
        "Sub-Sync Limiter-Aware 3.0: detected=%d corrected=%d inverted=%d avg_shift=%.2fms safe_path=%s",
        meta["events_detected"],
        meta["events_corrected"],
        meta["events_polarity_inverted"],
        meta["average_shift_ms"],
        meta["safe_path_engaged"],
    )
    return final_bass, meta


SUB_SYNC_MODES = ('off', 'legacy', 'windowed', 'limiter_aware', 'local_guard', 'existing_guard')

EXPERIMENTAL_SUB_SYNC_DEFAULTS = {
    'sub_sync_experimental': False,      # Experimental Sub-Sync disabled by default
    'sub_sync_mode': 'off',              # 'off' | 'legacy' | 'windowed' | 'limiter_aware'
    'sub_sync_max_lag_ms': 3.0,          # Max lag bound (ms) for limiter-aware mode
    'sub_sync_min_gain_db': 0.5,         # Minimum <100 Hz gain (dB) required to apply shift
    'sub_sync_limiter_penalty': 1.20,    # Lambda penalty for instantaneous True-Peak growth
    'sub_sync_crossover_hz': 100.0,      # Sub/body crossover frequency (Hz)
    'sub_sync_window_sec': 0.20,         # Window duration (s) for per-kick analysis
    'sub_sync_pre_trigger_sec': 0.010,   # Pre-trigger window (s)
    'sub_sync_hop_sec': 1.0,             # Window hop (s) for windowed Sub-Sync
    'sub_sync_max_xover_drop_db': 0.50,  # Max allowed loss in 85-120 Hz band (dB)
    'sub_sync_energy_floor_dbfs': -50.0, # Energy floor for safe-bypass (acoustic stems)
}

DEFAULT_PARAMS.update(EXPERIMENTAL_SUB_SYNC_DEFAULTS)

# -----------------------------------------------------------------------------
# SOUND PROFILE: "Clean Chain" (default since 3.2) vs "Classic 3.1"
# -----------------------------------------------------------------------------
# Goal of the Clean Chain: remove MEASURABLE defects that make long listening tiring
# (AI resonances, intermodulation, aliasing, added sharpness, squashed dynamics) while
# keeping matters of taste (tonal balance, character) close to the original.
# Evidence: DEV_NOTE_MATH_AUDIT_FIXES.md sections 14-18 and bench/results/.
# 'classic_31': True restores the exact PHARMAKON 3.1 processing (bit-identical).
# Any parameter given explicitly always overrides the profile.

CLEAN_CHAIN_DEFAULTS = {
    'antidote_v2': True,          # persistent-resonance detector + time-local matched cut
    'antidote_v2_local': True,
    'deharsh_calibrated': True,   # no hidden ~5.5 dB static cut at the de-harsh frequency
    'tape_deemphasis': True,      # flat linear response of the tape stage
    'tape_ref_peak_dbfs': -12.0,  # tape operating level calibrated by robust peak
    'limiter_precise': True,      # 16X re-check, residual overs removed by gain (no clamp-made peaks)
}
CLASSIC_31_DEFAULTS = {
    'antidote_v2': False,
    'antidote_v2_local': True,
    'deharsh_calibrated': False,
    'tape_deemphasis': False,
    'tape_ref_peak_dbfs': None,
    'limiter_precise': False,
}


def resolve_sound_profile(params=None):
    """Returns (profile_name, settings) for the Clean Chain / Classic 3.1 switch."""
    p = params or {}
    classic = bool(p.get('classic_31', False))
    base = CLASSIC_31_DEFAULTS if classic else CLEAN_CHAIN_DEFAULTS
    settings = {k: (p[k] if k in p else v) for k, v in base.items()}
    return ('Classic 3.1' if classic else 'Clean Chain 3.2'), settings


def resolve_sub_sync_config(params=None):
    """
    Validates and resolves Sub-Sync configuration for PHARMAKON 3.0.
    Supports modes:
      - 'off': Completely bypasses Sub-Sync processing.
      - 'legacy': Uses global cross-correlation alignment (PHARMAKON 2.0).
      - 'limiter_aware': Uses transient-guarded limiter-aware alignment with True-Peak penalty (PHARMAKON 3.0).
      - 'windowed': Experimental windowed alignment mode.
    """
    p = DEFAULT_PARAMS if params is None else params
    exp_flag = bool(p.get('sub_sync_experimental', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_experimental']))
    req_mode = str(p.get('sub_sync_mode', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_mode'])).strip().lower()
    if req_mode not in SUB_SYNC_MODES:
        raise ValueError(f"Invalid sub_sync_mode={req_mode!r}; expected one of {SUB_SYNC_MODES}")

    max_lag_ms = float(p.get('sub_sync_max_lag_ms', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_max_lag_ms']))
    default_min_gain = 0.15 if req_mode in ('limiter_aware', 'local_guard', 'existing_guard') else EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_min_gain_db']
    min_gain_db = float(p.get('sub_sync_min_gain_db', default_min_gain))
    limiter_penalty = float(p.get('sub_sync_limiter_penalty', EXPERIMENTAL_SUB_SYNC_DEFAULTS.get('sub_sync_limiter_penalty', 1.20)))
    crossover_hz = float(p.get('sub_sync_crossover_hz', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_crossover_hz']))
    window_sec = float(p.get('sub_sync_window_sec', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_window_sec']))
    pre_trigger_sec = float(p.get('sub_sync_pre_trigger_sec', EXPERIMENTAL_SUB_SYNC_DEFAULTS.get('sub_sync_pre_trigger_sec', 0.010)))
    hop_sec = float(p.get('sub_sync_hop_sec', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_hop_sec']))
    max_xover_drop_db = float(p.get('sub_sync_max_xover_drop_db', EXPERIMENTAL_SUB_SYNC_DEFAULTS['sub_sync_max_xover_drop_db']))
    energy_floor_dbfs = float(p.get('sub_sync_energy_floor_dbfs', EXPERIMENTAL_SUB_SYNC_DEFAULTS.get('sub_sync_energy_floor_dbfs', -50.0)))

    if not (0.0 < max_lag_ms <= 15.0):
        raise ValueError(f"sub_sync_max_lag_ms out of range (0, 15]: {max_lag_ms}")
    if min_gain_db < 0.0:
        raise ValueError(f"sub_sync_min_gain_db must be >= 0.0: {min_gain_db}")
    if not (40.0 <= crossover_hz <= 200.0):
        raise ValueError(f"sub_sync_crossover_hz out of range [40, 200]: {crossover_hz}")
    if window_sec <= 0.0 or not (0.0 < hop_sec <= max(window_sec, 2.0)):
        raise ValueError(f"Invalid window/hop configuration: window_sec={window_sec}, hop_sec={hop_sec}")
    if max_xover_drop_db < 0.0:
        raise ValueError(f"sub_sync_max_xover_drop_db must be >= 0.0: {max_xover_drop_db}")

    phase_align_legacy = bool(p.get('phase_align_sub', True))

    # Resolve effective mode:
    if not phase_align_legacy:
        effective_mode = 'off'
        exp_active = False
    elif req_mode in ('limiter_aware', 'local_guard'):
        effective_mode = req_mode
        exp_active = True
    elif req_mode == 'existing_guard':
        effective_mode = 'existing_guard'
        exp_active = True
    elif req_mode == 'windowed':
        effective_mode = 'legacy' if phase_align_legacy else 'off'
        exp_active = False
        logger.info(
            "Sub-Sync experimental configuration requested (mode=%s, enabled=%s); keeping experimental DSP inactive (effective_mode=%s)",
            req_mode,
            exp_flag,
            effective_mode,
        )
    elif req_mode == 'legacy':
        effective_mode = 'legacy'
        exp_active = False
    else:
        # req_mode == 'off'
        if params is not None and 'sub_sync_mode' in params and req_mode == 'off':
            effective_mode = 'off'
        else:
            effective_mode = 'legacy' if phase_align_legacy else 'off'
        exp_active = False

    return {
        'phase_align_sub': phase_align_legacy,
        'sub_sync_experimental': exp_flag,
        'requested_mode': req_mode,
        'effective_mode': effective_mode,
        'experimental_active': exp_active,
        'sub_sync_max_lag_ms': max_lag_ms,
        'sub_sync_min_gain_db': min_gain_db,
        'sub_sync_limiter_penalty': limiter_penalty,
        'sub_sync_crossover_hz': crossover_hz,
        'sub_sync_window_sec': window_sec,
        'sub_sync_pre_trigger_sec': pre_trigger_sec,
        'sub_sync_hop_sec': hop_sec,
        'sub_sync_max_xover_drop_db': max_xover_drop_db,
        'sub_sync_energy_floor_dbfs': energy_floor_dbfs,
    }


def _track_map_module():
    """
    The Track Map engine that matches this remaster_engine.

    Frozen 3.0.x builds live-patch remaster_engine.py and the GUI but keep their bundled
    3.0 track_map_engine (the 3.0 updater cannot swap that module). The patched engine
    then called the old map and lost it ("name 'phrase_8' is not defined"). If the loaded
    module predates sections v2, load the track_map_engine.py that was patched in next
    to this file instead.
    """
    import importlib
    import importlib.util
    tm = sys.modules.get("track_map_engine")
    if tm is None:
        try:
            tm = importlib.import_module("track_map_engine")
        except Exception:
            tm = None
    if tm is not None and hasattr(tm, "detect_sections"):
        return tm
    cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), "track_map_engine.py")
    if os.path.exists(cand):
        spec = importlib.util.spec_from_file_location("track_map_engine", cand)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["track_map_engine"] = mod
        return mod
    if tm is None:
        raise ImportError("track_map_engine not available")
    return tm


def process_audio_array(audio, sr, params=None):
    """
    Processes stereo audio in-memory through the full PHARMAKON DSP mastering chain:
    1. Auto Spectral Antidote resonance detection (if Auto mode)
    2. Infrasonic highpass cut (sub_cutoff)
    3. Lows True-Mono solidification (mono_crossover)
    4. Dynamic Anti-AI De-Harshing (dynamic ducker)
    5. Mid-Side 3D stereo width expansion
    6. Analog tape saturation warmth
    7. 4x Polyphase True-Peak Limiter
    8. Surgical time-range punch-in blending (if region selected)
    """
    if params is None:
        params = dict(DEFAULT_PARAMS)
# Sub-Sync defaults to off per specification
    else:
        # If preset specified, merge preset values
        preset_key = params.get('preset')
        if preset_key and preset_key in PRESETS:
            merged = dict(PRESETS[preset_key])
            merged.update(params)
            params = merged

    audio = ensure_stereo(audio)
    nyq = 0.5 * sr

    sub_cutoff = float(params.get('sub_cutoff', 32.0))
    mono_crossover = float(params.get('mono_crossover', 120.0))
    deharsh_freq = float(params.get('deharsh_freq', 5000.0))
    deharsh_q = float(params.get('deharsh_q', 2.8))
    deharsh_depth = float(params.get('deharsh_depth', 1.0))
    dynamic_mode = bool(params.get('dynamic_deharsh', True))
    tape_drive = float(params.get('tape_drive', 1.04))
    tape_ceiling = float(params.get('tape_ceiling', 0.98))
    side_stereo_boost = float(params.get('side_stereo_boost', 1.20))
    target_ceiling_db = float(params.get('target_ceiling_db', -0.3))
    mode = params.get('mode', 'pharmakon1')
    logger.info(
        "DSP pipeline start: mode=%s preset=%s sr=%d frames=%d ceiling_db=%.2f tape_drive=%.3f",
        mode,
        params.get('preset'),
        sr,
        len(audio),
        target_ceiling_db,
        tape_drive,
    )

    # 1. AUTO SPECTRAL ANTIDOTE (Intelligent resonance scanning)
    detected_freq, detected_q, detected_prom = None, None, None
    sound_profile, profile = resolve_sound_profile(params)
    antidote_v2 = bool(profile['antidote_v2'])
    v2_resonances, v2_applied, v2_timeline = [], [], None
    if antidote_v2:
        # v2 runs in BOTH workflow modes: it is a defect remover (persistent resonant
        # colouring, 2-9 kHz, only where present, never notes), not a tonal control, so it
        # does not conflict with the manual Pro Rack knobs. The dynamic de-harsher keeps the
        # user's / preset frequency for transient harshness.
        v2_det = detect_resonances_v2(audio, sr)
        v2_resonances = v2_det["resonances"]
        v2_timeline = ({"seg_starts": v2_det["_seg_starts"], "seg_n": v2_det["_seg_n"]}
                       if bool(profile['antidote_v2_local']) else None)
        if v2_resonances:
            detected_freq = v2_resonances[0]["hz"]
            detected_prom = v2_resonances[0]["prominence_db"]
            for r in v2_resonances[:3]:
                print(f"  [AUTO ANTIDOTE v2] Persistent resonance: {r['hz']:.1f} Hz "
                      f"(+{r['prominence_db']:.1f} dB, Q~{r['q_est']}, persistence {r['persistence']:.0%})")
    elif mode == 'pharmakon1':
        detected_freq, detected_q, detected_prom = detect_harsh_resonances(audio, sr)
        if detected_prom >= 3.0:
            deharsh_freq = detected_freq
            deharsh_q = detected_q
            print(f"  [AUTO ANTIDOTE] Detected AI Resonance: {detected_freq:.1f} Hz (Prominence: +{detected_prom:.1f} dB, Q={detected_q:.1f})")

    # 2. Infrasonic highpass cut
    audio_sub = butter_highpass(audio, sub_cutoff, sr, order=4)

    # 3. Crossover at mono_crossover
    low_band = butter_lowpass(audio_sub, mono_crossover, sr, order=4)
    high_band = butter_highpass(audio_sub, mono_crossover, sr, order=4)

    # 4. Lows to 100% True Mono
    mono_low = np.mean(low_band, axis=1, keepdims=True)
    mono_low_stereo = np.repeat(mono_low, 2, axis=1)

    # 4b. Auto Antidote v2: matched correction of persistent resonances (high band only)
    if v2_resonances:
        high_band, v2_applied = apply_resonance_correction(
            high_band, sr, v2_resonances,
            depth=float(params.get('antidote_v2_depth', 1.0)),
            max_cut_db=float(params.get('antidote_v2_max_cut_db', 8.0)),
            timeline=v2_timeline,
        )

    # 5. Anti-AI De-Harshing (Dynamic Multi-band Ducker vs Static Notch)
    if dynamic_mode:
        high_deharsh = dynamic_deharsh(high_band, sr, center_freq=deharsh_freq, q=deharsh_q, depth=deharsh_depth,
                                       calibrated=bool(profile['deharsh_calibrated']))
    else:
        f_harsh = min(deharsh_freq, nyq - 50.0) / nyq
        b_notch, a_notch = signal.iirnotch(f_harsh, deharsh_q)
        high_notched = signal.filtfilt(b_notch, a_notch, high_band, axis=0)
        high_deharsh = high_notched * deharsh_depth + high_band * (1.0 - deharsh_depth)

    # 6. Mid-Side stereo widening on highs only
    mid = 0.5 * (high_deharsh[:, 0] + high_deharsh[:, 1])
    side = 0.5 * (high_deharsh[:, 0] - high_deharsh[:, 1])
    side_widened = side * side_stereo_boost
    high_proc = np.column_stack([mid + side_widened, mid - side_widened])

    # 7. Summing
    full_mix = mono_low_stereo + high_proc

    # 8. Analog tape saturation warmth (Oversampled Asymmetric Saturation with NAB Pre-Emphasis)
    # Calibrated operating level (optional): like aligning a tape machine to 0 VU, the mix
    # is brought to a fixed reference loudness before the saturator and restored after it,
    # so the amount of distortion no longer depends on how hot the source was rendered
    # (measured: each +6 dB of input adds ~+10 dB of nonlinear residual).
    # The saturator reacts to instantaneous amplitude, so the reference is a robust PEAK
    # (99.9th percentile of |x|), not loudness: LUFS alignment was measured to widen the
    # track-to-track spread of distortion (7.8 -> 11 dB) because high-crest material
    # (acoustic guitar) gets its peaks pushed further into saturation.
    tape_ref_lufs = params.get('tape_ref_lufs', None)
    tape_ref_peak = profile['tape_ref_peak_dbfs']
    tape_stage_gain_db = 0.0
    if tape_ref_peak is not None:
        p999 = float(np.percentile(np.max(np.abs(full_mix), axis=1), 99.9))
        if p999 > 1e-6:
            tape_stage_gain_db = float(np.clip(float(tape_ref_peak) - 20.0 * np.log10(p999), -24.0, 12.0))
    elif tape_ref_lufs is not None:
        lufs_in = calc_integrated_lufs(full_mix, sr)
        if lufs_in > -70.0:
            tape_stage_gain_db = float(np.clip(float(tape_ref_lufs) - lufs_in, -24.0, 12.0))
    g_in = 10.0 ** (tape_stage_gain_db / 20.0)
    full_mix = analog_tape_saturation(full_mix * g_in, sr, drive=tape_drive, ceiling=tape_ceiling, bias=0.035,
                                      oversample=4, deemphasis=bool(profile['tape_deemphasis'])) / g_in

    # 9. Psychoacoustic Harmonic Air Exciter (>16 kHz silk synthesis)
    air_drive = float(params.get('air_exciter', 0.12))
    if air_drive > 0.001:
        full_mix = harmonic_air_exciter(full_mix, sr, drive=air_drive, cutoff=15500.0)

    # 9. True-Peak Limiter with 4x Polyphase Oversampling
    full_mix, true_peak_out = true_peak_limiter(full_mix, sr, target_ceiling_db=target_ceiling_db, oversample=4,
                                                precise=bool(profile['limiter_precise']))

    # 10. SURGICAL TIME-RANGE / REGION PUNCH-IN BLENDING
    region_mode = params.get('region_mode', 'full')
    range_start = float(params.get('range_start', 0.0))
    range_end = float(params.get('range_end', 0.0))

    if region_mode == 'region' and range_end > range_start:
        total_len = len(audio)
        start_samp = int(np.clip(range_start * sr, 0, total_len))
        end_samp = int(np.clip(range_end * sr, start_samp, total_len))

        # 35 ms raised-cosine equal-GAIN crossfade (fade_in + fade_out = 1) to prevent boundary clicks
        fade_len = int(min(sr * 0.035, (end_samp - start_samp) // 4))
        final_out = np.copy(audio)

        if fade_len > 0:
            fade_in = 0.5 * (1.0 - np.cos(np.linspace(0, np.pi, fade_len)))[:, np.newaxis]
            fade_out = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, fade_len)))[:, np.newaxis]

            # Crossfade-in into processed
            final_out[start_samp:start_samp + fade_len] = (
                audio[start_samp:start_samp + fade_len] * (1.0 - fade_in) +
                full_mix[start_samp:start_samp + fade_len] * fade_in
            )
            # Fully processed region
            final_out[start_samp + fade_len:end_samp - fade_len] = full_mix[start_samp + fade_len:end_samp - fade_len]

            # Crossfade-out back to original
            final_out[end_samp - fade_len:end_samp] = (
                full_mix[end_samp - fade_len:end_samp] * fade_out +
                audio[end_samp - fade_len:end_samp] * (1.0 - fade_out)
            )
        else:
            final_out[start_samp:end_samp] = full_mix[start_samp:end_samp]

        full_mix = final_out

    metrics = calc_audio_metrics(audio, full_mix, sr, params)
    if detected_freq:
        metrics['detected_resonance_hz'] = detected_freq
        metrics['detected_prominence_db'] = detected_prom
    metrics['sound_profile'] = sound_profile
    metrics['sound_profile_settings'] = profile
    if antidote_v2:
        metrics['antidote_version'] = 2
        metrics['antidote_v2_resonances'] = [{k: v for k, v in r.items() if not k.startswith('_')}
                                             for r in v2_resonances[:5]]
        metrics['antidote_v2_corrections'] = v2_applied
    tape_calibrated = (profile['tape_ref_peak_dbfs'] is not None) or (params.get('tape_ref_lufs') is not None)
    metrics['tape_stage_gain_db'] = round(tape_stage_gain_db, 2) if tape_calibrated else None
    metrics['diagnosis'] = build_spectral_diagnosis(audio, full_mix, sr, metrics, params, extra={
        'sound_profile': sound_profile,
        'antidote_v2_corrections': v2_applied if antidote_v2 else None,
        'deharsh_freq_used': float(deharsh_freq),
        'tape_stage_gain_db': metrics['tape_stage_gain_db'],
        'target_ceiling_db': target_ceiling_db,
        'mode': 'full',
    })

    logger.info(
        "DSP pipeline complete: mode=%s true_peak_proc_db=%.2f lufs_proc=%.2f detected_resonance_hz=%s",
        mode,
        metrics.get('true_peak_proc_db'),
        metrics.get('lufs_proc'),
        detected_freq,
    )
    return full_mix, metrics

def generate_svg_spectrum(freqs, orig_db, proc_db, delta_db=None, width=860, height=260, zoom_mode=False):
    """Generates standalone SVG comparison chart of Raw AI, Mastered, and Delta spectrum."""
    if zoom_mode:
        min_f = 1000.0
        max_f = 8000.0
        min_db = -66.0
        max_db = -6.0
    else:
        min_f = 20.0
        max_f = 20000.0
        min_db = -78.0
        max_db = 0.0

    def f_to_x(f):
        return (np.log10(max(min_f, min(max_f, f))) - np.log10(min_f)) / (np.log10(max_f) - np.log10(min_f)) * (width - 70) + 45

    def db_to_y(db):
        clipped = np.clip(db, min_db, max_db)
        return (max_db - clipped) / (max_db - min_db) * (height - 50) + 20

    pts_o = []
    pts_p = []
    pts_d = []
    for i in range(len(freqs)):
        f = freqs[i]
        if zoom_mode and (f < min_f or f > max_f):
            continue
        do = orig_db[i] if i < len(orig_db) else -60.0
        dp = proc_db[i] if i < len(proc_db) else -60.0
        pts_o.append(f"{f_to_x(f):.1f},{db_to_y(do):.1f}")
        pts_p.append(f"{f_to_x(f):.1f},{db_to_y(dp):.1f}")
        if delta_db is not None and i < len(delta_db):
            dd = delta_db[i]
            pts_d.append(f"{f_to_x(f):.1f},{db_to_y(dd):.1f}")

    path_o = "M " + " L ".join(pts_o) if pts_o else ""
    path_p = "M " + " L ".join(pts_p) if pts_p else ""
    path_d = ("M " + " L ".join(pts_d)) if pts_d else ""

    delta_element = f'<path d="{path_d}" fill="none" stroke="#f59e0b" stroke-width="1.8" stroke-dasharray="4,3" opacity="0.9"/>' if path_d else ""

    if zoom_mode:
        grid_f = [1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000]
        f_labels = "".join([f'<line x1="{f_to_x(gf):.1f}" y1="20" x2="{f_to_x(gf):.1f}" y2="{height-30}" stroke="#171e2e" stroke-dasharray="3,3"/><text x="{f_to_x(gf):.1f}" y="{height-14}" fill="#64748b" font-size="9" text-anchor="middle" font-family="monospace">{gf//1000}kHz</text>' for gf in grid_f])
    else:
        grid_f = [(100, "100Hz"), (1000, "1kHz"), (5000, "5kHz"), (10000, "10kHz"), (16000, "16kHz")]
        f_labels = "".join([f'<line x1="{f_to_x(gf):.1f}" y1="20" x2="{f_to_x(gf):.1f}" y2="{height-30}" stroke="#171e2e" stroke-dasharray="3,3"/><text x="{f_to_x(gf):.1f}" y="{height-14}" fill="#64748b" font-size="9" text-anchor="middle" font-family="monospace">{lbl}</text>' for gf, lbl in grid_f])

    return f"""<svg viewBox="0 0 {width} {height}" width="100%" height="auto" style="background:#090c13; border-radius:6px; border:1px solid #1f2738;">
      <!-- Grid Lines -->
      <line x1="45" y1="20" x2="{width-20}" y2="20" stroke="#171e2e" stroke-dasharray="3,3"/>
      <text x="38" y="24" fill="#64748b" font-size="9" text-anchor="end" font-family="monospace">0dB</text>
      <line x1="45" y1="{db_to_y(-18):.1f}" x2="{width-20}" y2="{db_to_y(-18):.1f}" stroke="#171e2e" stroke-dasharray="3,3"/>
      <text x="38" y="{db_to_y(-18)+3:.1f}" fill="#64748b" font-size="9" text-anchor="end" font-family="monospace">-18</text>
      <line x1="45" y1="{db_to_y(-36):.1f}" x2="{width-20}" y2="{db_to_y(-36):.1f}" stroke="#171e2e" stroke-dasharray="3,3"/>
      <text x="38" y="{db_to_y(-36)+3:.1f}" fill="#64748b" font-size="9" text-anchor="end" font-family="monospace">-36</text>
      <line x1="45" y1="{db_to_y(-54):.1f}" x2="{width-20}" y2="{db_to_y(-54):.1f}" stroke="#171e2e" stroke-dasharray="3,3"/>
      <text x="38" y="{db_to_y(-54)+3:.1f}" fill="#64748b" font-size="9" text-anchor="end" font-family="monospace">-54</text>

      <!-- Freq Grid -->
      {f_labels}

      <!-- Curves -->
      <path d="{path_o}" fill="none" stroke="#f43f5e" stroke-width="1.8" opacity="0.8"/>
      <path d="{path_p}" fill="none" stroke="#10b981" stroke-width="2.2"/>
      {delta_element}
    </svg>"""

def generate_track_map_html(track_map, target_path="", audio_sources=None):
    if not track_map or not isinstance(track_map, dict):
        return ""
    import json
    sections = track_map.get('sections', [])
    bpm = track_map.get('estimated_bpm', 120.0)
    dur = track_map.get('total_duration_s', 0.0)
    m_dur, s_dur = int(dur // 60), int(dur % 60)
    dur_str = f"{m_dur}:{s_dur:02d}"
    total_kicks = track_map.get('total_kick_events', 0)
    sections_json = json.dumps(sections)

    if not audio_sources or not isinstance(audio_sources, dict):
        audio_sources = {
            'master': './STUDIO_REMASTER.wav',
            'delta': './DELTA_POISON.wav',
            'raw': '../ORIGINAL.wav',
            'master_abs': '',
            'delta_abs': '',
            'raw_abs': ''
        }
    import html as _html
    # attribute-safe: a track name with " or & used to break the <audio> tag
    src_master = _html.escape(audio_sources.get('master', './STUDIO_REMASTER.wav'), quote=True)
    src_delta = _html.escape(audio_sources.get('delta', './DELTA_POISON.wav'), quote=True)
    src_raw = _html.escape(audio_sources.get('raw', '../ORIGINAL.wav'), quote=True)

    tag_colors = {
        "INTRO": "#f59e0b",
        "DROP": "#f43f5e",
        "GROOVE": "#0ea5e9",
        "INTERLUDE": "#6366f1",
        "BREAKDOWN": "#10b981",
        "BUILDUP": "#f97316",
        "OUTRO": "#a855f7",
        "SECTION": "#38bdf8",
        "VERSE": "#38bdf8",
        "CHORUS": "#e11d48",
        "PRE-CHORUS": "#fb923c",
        "PRECHORUS": "#fb923c",
        "BRIDGE": "#6366f1",
        "CLIP": "#64748b"
    }

    seg_html_list = []
    cards_html_list = []
    _seen_tags = []
    for _s in sections:
        _t = _s.get('tag')
        if _t and _t not in [t for t, _ in _seen_tags]:
            _seen_tags.append((_t, _s.get('color', tag_colors.get(_t, '#38bdf8'))))
    legend_html = "".join(f'<span class="tm-legend-chip" style="color:{c};">&#9632; {t}</span>' for t, c in _seen_tags)
    kicks_est = track_map.get('kicks_source') == 'mix_estimate'
    kick_lbl = "KICKS (EST.)" if kicks_est else "KICKS / PHASE"
    _alt = track_map.get('tempo_alt_bpm')
    alt_txt = f" (or {_alt:.1f})" if isinstance(_alt, (int, float)) else ""

    for s in sections:
        idx = s['section_index']
        c = s.get('color', '#38bdf8')
        tag = s.get('tag', 'SECTION')
        name = s.get('name', f'Section {idx:02d}').split('/')[0].strip()
        t0 = s.get('time_start_s', 0.0)
        t1 = s.get('time_end_s', 0.0)
        dur_s = s.get('duration_s', round(t1 - t0, 1))
        t_str = s.get('time_str', f"{t0:.1f} - {t1:.1f}")
        k_cnt = s.get('kick_events_count', 0)
        acc = s.get('events_accepted', 0)
        rej = s.get('events_rejected', 0)

        lock_stat = f"{acc} / {k_cnt} locked" if (acc + rej > 0) else f"{k_cnt} kicks"
        lock_color = "#10b981" if acc > 0 else ("#f59e0b" if k_cnt > 0 else "#64748b")

        reasons_text = ""
        if s.get('rejection_reasons'):
            r_items = [f"{k} ({v})" for k, v in s['rejection_reasons'].items()]
            reasons_text = f"<div style='color:#94a3b8; font-size:9px; margin-top:3px;'>Audit: {', '.join(r_items)}</div>"

        seg_html_list.append(f'''
          <div class="tm-seg" id="tm-seg-{idx}" onclick="selectTrackSector({idx})" title="{name}: {t_str} ({dur_s}s)" style="flex: {dur_s}; border-color: {c}; background: linear-gradient(180deg, {c}33 0%, {c}11 100%);">
            <span class="tm-seg-tag" style="color: {c};">{tag}</span>
            <span class="tm-seg-time">{t_str}</span>
          </div>''')

        cards_html_list.append(f'''
          <div class="tm-sector-card" id="tm-sec-{idx}" onclick="selectTrackSector({idx})" style="border-top: 3px solid {c};">
            <div class="tm-card-header">
              <span class="tm-card-badge" style="background: {c}26; color: {c}; border: 1px solid {c}66;">{tag}</span>
              <span class="tm-card-title">{idx:02d} // {name}</span>
              <span class="tm-card-time">{t_str}</span>
            </div>
            <div class="tm-card-body">
              <div class="tm-grid-row">
                <span class="tm-lbl">CREST FACTOR</span>
                <span class="tm-val" style="color:#fff;">{s.get('crest_factor_db', 0.0):.1f} dB</span>
              </div>
              <div class="tm-grid-row">
                <span class="tm-lbl">PEAK / RMS</span>
                <span class="tm-val">{s.get('peak_dbfs', 0.0):.1f} / {s.get('rms_mix_dbfs', 0.0):.1f} dBFS</span>
              </div>
              <div class="tm-grid-row">
                <span class="tm-lbl">{kick_lbl}</span>
                <span class="tm-val" style="color:{lock_color}; font-weight:700;">{lock_stat}</span>
              </div>
              <div class="tm-grid-row">
                <span class="tm-lbl">SUB-CORRELATION</span>
                <span class="tm-val" style="color:#38bdf8;">{(format(s['sub_correlation_r'], '+.2f') + ' r') if isinstance(s.get('sub_correlation_r'), (int, float)) else '&mdash; (stems only)'}</span>
              </div>
              <div style="margin-top:5px; font-size:9.5px; font-family:monospace; color:{c};">
                &#9642; {s.get('policy_verdict', '')}
              </div>
              {reasons_text}
            </div>
          </div>''')

    timeline_html = "".join(seg_html_list)
    cards_html = "".join(cards_html_list)

    return f'''
    <!-- PHARMAKON 3.3 TRACK INTELLIGENCE MAP -->
    <div class="track-map-card" id="trackMapRoot">
      <script id="tm-raw-data" type="application/json">{sections_json}</script>
      
      <div class="track-map-header">
        <div style="display:flex; align-items:center; gap:10px;">
          <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:#10b981; box-shadow:0 0 8px #10b981;"></span>
          <div>
            <div style="font-size:12px; font-weight:800; letter-spacing:1.5px; color:#fff; font-family:monospace;">PHARMAKON 3.3 TRACK INTELLIGENCE MAP</div>
            <div style="font-size:10px; font-family:monospace; color:#94a3b8; margin-top:2px;">
              TEMPO: <span style="color:#38bdf8;">{bpm:.1f} BPM{alt_txt}</span> &bull; RHYTHM MESH: <span style="color:#fff;">4/4</span> &bull; PHRASE SECTORS: <span style="color:#f59e0b;">{len(sections)}</span> &bull; TOTAL DURATION: <span style="color:#fff;">{dur:.1f}s</span> ({total_kicks} {"KICKS, MIX ESTIMATE" if kicks_est else "KICKS"})
            </div>
          </div>
        </div>
        <div class="tm-legend">
          {legend_html}
        </div>
      </div>

      <!-- AUDITION PLAYER BAR -->
      <div class="tm-player-bar" id="tmPlayerBar">
        <div style="display:flex; align-items:center; gap:12px;">
          <button class="tm-player-btn" id="tmMainPlayBtn" onclick="toggleReportAudioPlay()" title="Play / Pause">
            <span id="tmPlayIcon">&#9654;</span>
          </button>
          <div class="tm-player-time">
            <span id="tmCurrTime" style="color:#fff; font-weight:bold;">0:00.0</span> <span style="color:#64748b;">/</span> <span id="tmTotalTime" style="color:#94a3b8;">{dur_str}</span>
          </div>
          <div class="tm-playing-pill" id="tmPlayingPill" style="display:none; align-items:center; gap:6px;">
            <span class="tm-card-badge" id="tmPlayingBadge" style="font-size:9px; padding:2px 6px;">--</span>
            <span style="font-size:11px; font-weight:bold; color:#fff;" id="tmPlayingName">--</span>
          </div>
        </div>
        <div style="display:flex; align-items:center; gap:8px;">
          <span style="font-size:10px; font-family:monospace; color:#64748b; font-weight:bold; letter-spacing:0.8px;">AUDITION:</span>
          <div class="tm-source-switch">
            <button class="tm-src-btn active" id="btnSrcB" onclick="switchReportAudioSource('master')" title="Listen to PHARMAKON Master">B: MASTER</button>
            <button class="tm-src-btn" id="btnSrcA" onclick="switchReportAudioSource('raw')" title="Listen to Untreated Original Source">A: RAW</button>
            <button class="tm-src-btn" id="btnSrcC" onclick="switchReportAudioSource('delta')" title="Listen to Removed Delta Artifacts">C: DELTA</button>
          </div>
        </div>
      </div>
      <script>
        // Reports carry relative paths only (no absolute local paths: a shared report must
        // not reveal the author's folders). Served by PHARMAKON, the server resolves the
        // relative path against this report's folder.
        window.handleAudioLoadError = function(el) {{
          if (!el || el.dataset.retried) return;
          const rel = el.getAttribute('data-rel');
          if (rel && window.location.protocol.startsWith('http')) {{
            el.dataset.retried = 'true';
            el.src = '/api/report-audio?rel=' + encodeURIComponent(rel);
            el.load();
          }}
        }};
      </script>
      <audio id="tmAudioMaster" preload="metadata" src="{src_master}" data-rel="{src_master}" onerror="handleAudioLoadError(this)"></audio>
      <audio id="tmAudioRaw" preload="metadata" src="{src_raw}" data-rel="{src_raw}" onerror="handleAudioLoadError(this)"></audio>
      <audio id="tmAudioDelta" preload="metadata" src="{src_delta}" data-rel="{src_delta}" onerror="handleAudioLoadError(this)"></audio>

      <!-- Interactive Phrase Timeline Bar -->
      <div class="tm-timeline-bar" id="tmTimelineBar" onclick="onTimelineBarClicked(event)">
        <div class="tm-playhead-line" id="tmPlayheadLine" style="display:none; left:0%;">
          <div class="tm-playhead-bead"></div>
        </div>
        {timeline_html}
      </div>

      <!-- INTERACTIVE SECTION INSPECTOR & EDITOR -->
      <div class="tm-inspector" id="tmInspector" style="display:none;">
        <div class="tm-insp-header">
          <div style="display:flex; align-items:center; gap:8px;">
            <span class="tm-card-badge" id="inspBadge" style="font-size:10px; padding:3px 6px;">SECTION</span>
            <span style="font-size:12px; font-weight:800; color:#fff; font-family:monospace;" id="inspTitle">SECTION 01</span>
            <span style="font-size:10px; color:#94a3b8; font-family:monospace;" id="inspTiming">(0:00 - 0:28 &bull; 28.1s)</span>
          </div>
          <div style="display:flex; gap:8px; align-items:center;">
            <button class="tm-btn tm-btn-play" onclick="playCurrentSection()" id="btnPlaySection" title="Audition this section from its start time">
              &#9654; PLAY FROM HERE
            </button>
            <button class="tm-btn tm-btn-save" onclick="saveEditedTrackMap()" id="btnSaveMap" title="Save edited boundaries and names to track_map.json and report">
              &#128190; SAVE EDITED MAP
            </button>
          </div>
        </div>

        <!-- Editor Controls Row -->
        <div class="tm-insp-controls">
          <div class="tm-control-group">
            <label class="tm-label">SECTION ROLE / PRESET</label>
            <select class="tm-select" id="inspPresetSelect" onchange="onPresetSelected(this.value)">
              <option value="Intro">Intro</option>
              <option value="Verse">Verse</option>
              <option value="Pre-Chorus">Pre-Chorus</option>
              <option value="Chorus">Chorus</option>
              <option value="Groove">Groove</option>
              <option value="Drop">Drop</option>
              <option value="Breakdown">Breakdown</option>
              <option value="Buildup">Buildup</option>
              <option value="Bridge">Bridge</option>
              <option value="Interlude">Interlude</option>
              <option value="Outro">Outro</option>
              <option value="Section">Section (Neutral)</option>
              <option value="Custom">Custom...</option>
            </select>
          </div>

          <div class="tm-control-group">
            <label class="tm-label">CUSTOM NAME</label>
            <input type="text" class="tm-input" id="inspCustomName" placeholder="Section name..." oninput="onCustomNameChanged(this.value)" />
          </div>

          <div class="tm-control-group">
            <label class="tm-label">START TIME (s)</label>
            <div style="display:flex; align-items:center; gap:3px;">
              <button class="tm-nudge-btn" onclick="nudgeTime('start', -1.0)">-1s</button>
              <button class="tm-nudge-btn" onclick="nudgeTime('start', -0.2)">-0.2s</button>
              <input type="number" step="0.1" class="tm-input tm-input-num" id="inspStartTime" onchange="onManualTimeChange('start', this.value)" />
              <button class="tm-nudge-btn" onclick="nudgeTime('start', 0.2)">+0.2s</button>
              <button class="tm-nudge-btn" onclick="nudgeTime('start', 1.0)">+1s</button>
            </div>
          </div>

          <div class="tm-control-group">
            <label class="tm-label">END TIME (s)</label>
            <div style="display:flex; align-items:center; gap:3px;">
              <button class="tm-nudge-btn" onclick="nudgeTime('end', -1.0)">-1s</button>
              <button class="tm-nudge-btn" onclick="nudgeTime('end', -0.2)">-0.2s</button>
              <input type="number" step="0.1" class="tm-input tm-input-num" id="inspEndTime" onchange="onManualTimeChange('end', this.value)" />
              <button class="tm-nudge-btn" onclick="nudgeTime('end', 0.2)">+0.2s</button>
              <button class="tm-nudge-btn" onclick="nudgeTime('end', 1.0)">+1s</button>
            </div>
          </div>
        </div>

        <!-- Mini Kick Events Strip (if Local Guard audit available) -->
        <div style="margin-top:10px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
            <span style="font-size:9.5px; font-weight:700; color:#94a3b8; font-family:monospace;" id="inspKickCount">KICK TRANSIENTS IN SECTION: 0</span>
            <span style="font-size:8.5px; font-family:monospace; color:#64748b;">Green: Phase-Locked &bull; Cyan: Zero-Lag Optimal &bull; Amber: Bypassed</span>
          </div>
          <div class="tm-kick-strip" id="inspKickStrip">
            <!-- Dynamically injected kick dots -->
          </div>
        </div>

        <div class="tm-notice-disclaimer">
          &#9432; Note: Adjusting boundaries or renaming sections updates project structural metadata and does not alter DSP audio processing.
        </div>
      </div>

      <!-- Sector Cards Grid -->
      <div class="tm-sectors-grid">
        {cards_html}
      </div>

      <div id="tmToast" class="tm-toast" style="display:none;"></div>
    </div>

    <!-- TRACK MAP CLIENT-SIDE INTERACTIVITY SCRIPT -->
    <script>
      (function() {{
        let tmSections = [];
        try {{
          tmSections = JSON.parse(document.getElementById('tm-raw-data').textContent);
        }} catch(e) {{
          console.error("Failed to parse track map data:", e);
        }}

        let activeIdx = -1;

        const TAG_COLORS = {json.dumps(tag_colors)};

        function formatTimeStr(sec) {{
          sec = Math.max(0, sec);
          const m = Math.floor(sec / 60);
          const s = Math.floor(sec % 60);
          return m + ":" + (s < 10 ? "0" : "") + s;
        }}

        window.selectTrackSector = function(idx) {{
          activeIdx = idx;
          const s = tmSections.find(item => item.section_index === idx);
          if (!s) return;

          // Toggle active classes
          document.querySelectorAll('.tm-sector-card').forEach(c => c.classList.remove('active'));
          document.querySelectorAll('.tm-seg').forEach(seg => seg.classList.remove('active'));

          const card = document.getElementById('tm-sec-' + idx);
          const seg = document.getElementById('tm-seg-' + idx);
          if (card) {{
            card.classList.add('active');
            card.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
          }}
          if (seg) seg.classList.add('active');

          // Populate Inspector
          const insp = document.getElementById('tmInspector');
          insp.style.display = 'block';

          const c = s.color || '#38bdf8';
          const badge = document.getElementById('inspBadge');
          badge.textContent = s.tag || 'SECTION';
          badge.style.background = c + '26';
          badge.style.color = c;
          badge.style.borderColor = c + '66';

          document.getElementById('inspTitle').textContent = idx.toString().padStart(2, '0') + ' // ' + s.name;
          const dur = (s.time_end_s - s.time_start_s).toFixed(1);
          document.getElementById('inspTiming').textContent = '(' + formatTimeStr(s.time_start_s) + ' - ' + formatTimeStr(s.time_end_s) + ' • ' + dur + 's)';

          document.getElementById('inspStartTime').value = Number(s.time_start_s).toFixed(2);
          document.getElementById('inspEndTime').value = Number(s.time_end_s).toFixed(2);
          document.getElementById('inspCustomName').value = s.name;

          const sel = document.getElementById('inspPresetSelect');
          if (['Intro', 'Verse', 'Pre-Chorus', 'Chorus', 'Groove', 'Drop', 'Breakdown', 'Buildup', 'Interlude', 'Outro', 'Section'].includes(s.name)) {{
            sel.value = s.name;
          }} else {{
            sel.value = 'Custom';
          }}

          // Populate Kick Strip
          const kicks = s.kicks_detail || [];
          document.getElementById('inspKickCount').textContent = 'KICK TRANSIENTS IN SECTION: ' + kicks.length + ' (' + (s.events_accepted || 0) + ' locked)';
          const strip = document.getElementById('inspKickStrip');
          strip.innerHTML = '';
          if (kicks.length === 0) {{
            strip.innerHTML = '<span style="font-size:9px; color:#64748b; padding-left:8px;">No stem audit kicks detected in this time interval.</span>';
          }} else {{
            kicks.forEach((k, kIdx) => {{
              const dot = document.createElement('div');
              dot.className = 'tm-kick-dot';
              dot.style.left = Math.max(1, Math.min(99, k.rel_pct)) + '%';
              let dotColor = '#38bdf8';
              if (k.decision === 'ACCEPT') dotColor = '#10b981';
              else if (k.decision === 'REJECT' && k.reason && k.reason.includes('zero_lag')) dotColor = '#38bdf8';
              else dotColor = '#f59e0b';
              dot.style.background = dotColor;
              dot.title = 'Kick #' + (k.event_index || kIdx+1) + ' @ ' + k.time_s.toFixed(2) + 's [' + (k.decision || 'DETECTED') + '] ' + (k.reason || '');
              strip.appendChild(dot);
            }});
          }}
        }};

        const tmAudioMaster = document.getElementById('tmAudioMaster');
        const tmAudioRaw = document.getElementById('tmAudioRaw');
        const tmAudioDelta = document.getElementById('tmAudioDelta');
        let currentAudio = tmAudioMaster;
        let isReportPlaying = false;
        const tmTotalDuration = {dur};

        // Served over HTTP: resolve every source against this report's folder on the server
        if (window.location.protocol.startsWith('http')) {{
          [tmAudioMaster, tmAudioRaw, tmAudioDelta].forEach(el => {{
            const rel = el ? el.getAttribute('data-rel') : '';
            if (rel) {{ el.src = '/api/report-audio?rel=' + encodeURIComponent(rel); el.dataset.retried = 'true'; }}
          }});
        }}

        function getActiveAudio() {{
          return currentAudio || tmAudioMaster || document.querySelector('audio');
        }}

        function bindAudioEvents(audioEl) {{
          if (!audioEl) return;
          audioEl.addEventListener('play', () => {{
            isReportPlaying = true;
            const icon = document.getElementById('tmPlayIcon');
            if (icon) icon.innerHTML = '&#10074;&#10074;';
            const needle = document.getElementById('tmPlayheadLine');
            if (needle) needle.style.display = 'block';
          }});
          audioEl.addEventListener('pause', () => {{
            isReportPlaying = false;
            const icon = document.getElementById('tmPlayIcon');
            if (icon) icon.innerHTML = '&#9654;';
          }});
          audioEl.addEventListener('ended', () => {{
            isReportPlaying = false;
            const icon = document.getElementById('tmPlayIcon');
            if (icon) icon.innerHTML = '&#9654;';
          }});
          audioEl.addEventListener('timeupdate', () => {{
            if (audioEl !== getActiveAudio()) return;
            const cur = audioEl.currentTime;
            const curEl = document.getElementById('tmCurrTime');
            if (curEl) curEl.textContent = formatTimeStr(cur);

            const needle = document.getElementById('tmPlayheadLine');
            if (needle && tmTotalDuration > 0) {{
              needle.style.display = 'block';
              needle.style.left = Math.min(100, Math.max(0, (cur / tmTotalDuration) * 100)) + '%';
            }}

            const sec = tmSections.find(s => cur >= s.time_start_s && cur < s.time_end_s);
            if (sec) {{
              const pill = document.getElementById('tmPlayingPill');
              const b = document.getElementById('tmPlayingBadge');
              const n = document.getElementById('tmPlayingName');
              if (pill && b && n) {{
                pill.style.display = 'inline-flex';
                b.textContent = sec.tag || 'SECTION';
                b.style.color = sec.color || '#38bdf8';
                b.style.borderColor = (sec.color || '#38bdf8') + '66';
                b.style.background = (sec.color || '#38bdf8') + '26';
                n.textContent = sec.name || 'Section';
              }}
            }}
          }});
        }}

        bindAudioEvents(tmAudioMaster);
        bindAudioEvents(tmAudioRaw);
        bindAudioEvents(tmAudioDelta);

        window.toggleReportAudioPlay = function() {{
          const a = getActiveAudio();
          if (!a) return;
          if (a.paused) {{
            const p = a.play();
            if (p && typeof p.then === 'function') {{
              p.catch(err => {{
                console.warn('Playback error:', err);
                showToast('Click page to permit audio playback');
              }});
            }}
          }} else {{
            a.pause();
          }}
        }};

        window.switchReportAudioSource = function(type) {{
          const oldAudio = getActiveAudio();
          const curTime = oldAudio ? oldAudio.currentTime : 0;
          const wasPlaying = oldAudio ? !oldAudio.paused : false;

          if (oldAudio) oldAudio.pause();

          document.querySelectorAll('.tm-src-btn').forEach(b => b.classList.remove('active'));

          if (type === 'raw' && tmAudioRaw) {{
            currentAudio = tmAudioRaw;
            document.getElementById('btnSrcA')?.classList.add('active');
            showToast('Auditioning A: RAW ORIGINAL SOURCE');
          }} else if (type === 'delta' && tmAudioDelta) {{
            currentAudio = tmAudioDelta;
            document.getElementById('btnSrcC')?.classList.add('active');
            showToast('Auditioning C: DELTA POISON (REMOVED DEFECTS)');
          }} else {{
            currentAudio = tmAudioMaster;
            document.getElementById('btnSrcB')?.classList.add('active');
            showToast('Auditioning B: PHARMAKON MASTER');
          }}

          if (currentAudio) {{
            currentAudio.currentTime = curTime;
            if (wasPlaying) {{
              currentAudio.play().catch(() => {{}});
            }}
          }}
        }};

        window.onTimelineBarClicked = function(e) {{
          const bar = document.getElementById('tmTimelineBar');
          if (!bar || tmTotalDuration <= 0) return;
          const rect = bar.getBoundingClientRect();
          const clickX = e.clientX - rect.left;
          const frac = Math.max(0, Math.min(1, clickX / rect.width));
          const seekTime = frac * tmTotalDuration;
          const a = getActiveAudio();
          if (a) {{
            a.currentTime = seekTime;
            if (a.paused) a.play().catch(() => {{}});
          }}
        }};

        window.playCurrentSection = function() {{
          let s = null;
          if (activeIdx !== -1) {{
            s = tmSections.find(item => item.section_index === activeIdx);
          }}
          if (!s && tmSections.length > 0) {{
            s = tmSections[0];
            selectTrackSector(s.section_index);
          }}
          if (!s) return;
          const t0 = (s.time_start_s !== undefined) ? s.time_start_s : (s.start_s || 0);
          const a = getActiveAudio();
          if (a) {{
            a.currentTime = t0;
            const p = a.play();
            if (p && typeof p.then === 'function') {{
              p.catch(err => {{
                console.warn('Play section error:', err);
                showToast('Click page to permit audio playback');
              }});
            }}
            showToast('Auditioning ' + (s.name || 'Section') + ' from ' + formatTimeStr(t0));
          }} else {{
            showToast('Target time: ' + formatTimeStr(t0));
          }}
        }};

        window.onPresetSelected = function(val) {{
          if (activeIdx === -1) return;
          const s = tmSections.find(item => item.section_index === activeIdx);
          if (!s) return;
          if (val !== 'Custom') {{
            s.name = val;
            s.tag = val.toUpperCase().replace('-', '_');
            s.color = TAG_COLORS[s.tag] || '#38bdf8';
            document.getElementById('inspCustomName').value = val;
            updateDomAfterEdit(s);
          }}
        }};

        window.onCustomNameChanged = function(val) {{
          if (activeIdx === -1) return;
          const s = tmSections.find(item => item.section_index === activeIdx);
          if (!s) return;
          s.name = val.trim() || 'Section ' + activeIdx;
          document.getElementById('inspPresetSelect').value = 'Custom';
          updateDomAfterEdit(s);
        }};

        window.nudgeTime = function(field, delta) {{
          if (activeIdx === -1) return;
          const s = tmSections.find(item => item.section_index === activeIdx);
          if (!s) return;
          if (field === 'start') {{
            s.time_start_s = Math.max(0, Math.round((s.time_start_s + delta) * 100) / 100);
            if (s.time_start_s >= s.time_end_s) s.time_start_s = s.time_end_s - 0.5;
            document.getElementById('inspStartTime').value = s.time_start_s.toFixed(2);
          }} else {{
            s.time_end_s = Math.round((s.time_end_s + delta) * 100) / 100;
            if (s.time_end_s <= s.time_start_s) s.time_end_s = s.time_start_s + 0.5;
            document.getElementById('inspEndTime').value = s.time_end_s.toFixed(2);
          }}
          s.duration_s = Math.round((s.time_end_s - s.time_start_s) * 10) / 10;
          s.time_str = formatTimeStr(s.time_start_s) + ' - ' + formatTimeStr(s.time_end_s);
          updateDomAfterEdit(s);
        }};

        window.onManualTimeChange = function(field, val) {{
          const num = parseFloat(val);
          if (isNaN(num)) return;
          if (activeIdx === -1) return;
          const s = tmSections.find(item => item.section_index === activeIdx);
          if (!s) return;
          if (field === 'start') {{
            s.time_start_s = Math.max(0, num);
            if (s.time_start_s >= s.time_end_s) s.time_start_s = s.time_end_s - 0.5;
          }} else {{
            s.time_end_s = Math.max(s.time_start_s + 0.5, num);
          }}
          s.duration_s = Math.round((s.time_end_s - s.time_start_s) * 10) / 10;
          s.time_str = formatTimeStr(s.time_start_s) + ' - ' + formatTimeStr(s.time_end_s);
          updateDomAfterEdit(s);
        }};

        function updateDomAfterEdit(s) {{
          const c = s.color || '#38bdf8';
          const badge = document.getElementById('inspBadge');
          badge.textContent = s.tag;
          badge.style.background = c + '26';
          badge.style.color = c;
          badge.style.borderColor = c + '66';

          document.getElementById('inspTitle').textContent = s.section_index.toString().padStart(2, '0') + ' // ' + s.name;
          document.getElementById('inspTiming').textContent = '(' + s.time_str + ' • ' + s.duration_s + 's)';

          // Update timeline segment
          const seg = document.getElementById('tm-seg-' + s.section_index);
          if (seg) {{
            seg.style.flex = s.duration_s;
            seg.style.borderColor = c;
            seg.style.background = 'linear-gradient(180deg, ' + c + '33 0%, ' + c + '11 100%)';
            seg.querySelector('.tm-seg-tag').textContent = s.tag;
            seg.querySelector('.tm-seg-tag').style.color = c;
            seg.querySelector('.tm-seg-time').textContent = s.time_str;
          }}

          // Update card
          const card = document.getElementById('tm-sec-' + s.section_index);
          if (card) {{
            card.style.borderTopColor = c;
            const b = card.querySelector('.tm-card-badge');
            b.textContent = s.tag;
            b.style.background = c + '26';
            b.style.color = c;
            b.style.borderColor = c + '66';
            card.querySelector('.tm-card-title').textContent = s.section_index.toString().padStart(2, '0') + ' // ' + s.name;
            card.querySelector('.tm-card-time').textContent = s.time_str;
          }}
        }}

        window.saveEditedTrackMap = function() {{
          // no local path in the report: the server saves next to the report that sent this
          const payload = {{
            track_map: {{
              status: "edited",
              estimated_bpm: {bpm:.2f},
              total_duration_s: {dur:.2f},
              total_kick_events: {total_kicks},
              total_sections: tmSections.length,
              sections: tmSections
            }}
          }};

          const btn = document.getElementById('btnSaveMap');
          btn.textContent = 'SAVING...';
          btn.disabled = true;

          fetch('/api/save-track-map', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify(payload)
          }})
          .then(res => res.json())
          .then(data => {{
            btn.textContent = '💾 SAVE EDITED MAP';
            btn.disabled = false;
            if (data.success) {{
              showToast('Track Map successfully saved to project (' + data.saved_json + ')!');
            }} else {{
              showToast('Saved locally: ' + (data.error || 'Server error'));
            }}
          }})
          .catch(err => {{
            btn.textContent = '💾 SAVE EDITED MAP';
            btn.disabled = false;
            showToast('Saved to session state (server connection offline)');
          }});
        }};

        function showToast(msg) {{
          const t = document.getElementById('tmToast');
          t.textContent = msg;
          t.style.display = 'block';
          setTimeout(() => {{ t.style.display = 'none'; }}, 3500);
        }}

        // Auto-select Drop Section 04 on load for demonstration
        setTimeout(() => {{
          if (window.selectTrackSector) window.selectTrackSector(4);
        }}, 100);
      }})();
    </script>
    <!-- /PHARMAKON 3.3 TRACK INTELLIGENCE MAP -->
    '''

def generate_mastering_report_html(track_name, metrics, output_dir, params=None):
    """Generates self-contained standalone HTML Mastering & Spectral Diagnosis Certificate."""
    import time
    os.makedirs(output_dir, exist_ok=True)
    report_file = os.path.join(output_dir, f"{track_name} - MASTERING_REPORT.html")
    
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S UTC")
    serial_no = f"PH-{abs(hash(track_name + timestamp)) % 900000 + 100000}"
    
    def _v(key, fmt="{}"):
        val = metrics.get(key)
        return fmt.format(val) if isinstance(val, (int, float)) else "&mdash;"

    tp_orig = _v('true_peak_orig_db')
    tp_proc = _v('true_peak_proc_db')
    lufs_orig = _v('lufs_orig')
    lufs_proc = _v('lufs_proc')
    if isinstance(metrics.get('lufs_proc'), (int, float)) and isinstance(metrics.get('lufs_orig'), (int, float)):
        lufs_diff = round(metrics['lufs_proc'] - metrics['lufs_orig'], 2)
        lufs_sign = "+" if lufs_diff >= 0 else ""
    else:
        lufs_diff, lufs_sign = "&mdash;", ""
    
    rms_diff = round(metrics.get('rms_proc_db', 0.0) - metrics.get('rms_orig_db', 0.0), 2)
    rms_sign = "+" if rms_diff >= 0 else ""

    sub_corr_o = _v('sub_phase_corr_orig', "{:+.2f}")
    sub_corr_p = _v('sub_phase_corr_proc', "{:+.2f}")
    crest_orig = _v('crest_factor_orig_db')
    crest_proc = _v('crest_factor_proc_db')
    plr_proc = _v('plr_proc_db')

    # Antidote v2 tile: measured corrections only
    cors = metrics.get('antidote_v2_corrections')
    if isinstance(cors, list) and cors:
        anti_val = f"{len(cors)} band{'s' if len(cors) > 1 else ''} cut"
        anti_sub = ", ".join(f"{c['hz']:.0f} Hz -{c['cut_db']:.1f} dB ({c.get('time_coverage', 1.0):.0%})" for c in cors)
    elif isinstance(cors, list):
        anti_val, anti_sub = "none needed", "no persistent resonance measured"
    else:
        anti_val = "off"
        anti_sub = (f"Classic 3.1 v1 target: {metrics['detected_resonance_hz']:.0f} Hz"
                    if metrics.get('detected_resonance_hz') else "Classic 3.1 / stems mode")

    # Measured diagnosis + tonal balance relative to overall level
    diag = metrics.get('diagnosis') or {}
    tb = diag.get('tonal_balance_rel_db') or {}

    def _tb(k):
        return f"{tb[k]:+.2f} dB" if isinstance(tb.get(k), (int, float)) else "&mdash;"

    def _esc(t):
        return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    _col = {'issue': '#f43f5e', 'warn': '#f59e0b', 'ok': '#10b981', 'info': '#94a3b8'}
    _ico = {'issue': '&#9888;', 'warn': '&#9888;', 'ok': '&#10003;', 'info': '&bull;'}

    def _diag_list(items):
        return "".join(
            f'<div style="font-size:11.5px; margin-bottom:6px; line-height:1.4;">'
            f'<span style="color:{_col.get(i.get("status"), "#94a3b8")};">{_ico.get(i.get("status"), "&bull;")}</span> '
            f'<b style="color:#e2e8f0;">{_esc(i.get("label", ""))}:</b> <span style="color:#cbd5e1;">{_esc(i.get("text", ""))}</span></div>'
            for i in (items or []))

    diagnosis_html = ""
    if diag:
        diagnosis_html = f'''
    <div style="display:grid; grid-template-columns:1fr 1fr; gap:14px; margin-bottom:20px; font-family:monospace;">
      <div style="background:#0d0a0d; border:1px solid #3b1d24; border-radius:8px; padding:14px 16px;">
        <div style="font-size:11px; font-weight:700; letter-spacing:1.5px; color:#f43f5e; margin-bottom:10px;">SOURCE DIAGNOSIS (MEASURED ON THE ORIGINAL)</div>
        {_diag_list(diag.get('source'))}
      </div>
      <div style="background:#080e0c; border:1px solid #14342a; border-radius:8px; padding:14px 16px;">
        <div style="font-size:11px; font-weight:700; letter-spacing:1.5px; color:#10b981; margin-bottom:10px;">TREATMENT (MEASURED BEFORE &rarr; AFTER) &bull; {_esc(diag.get('profile', ''))}</div>
        {_diag_list(diag.get('treatment'))}
      </div>
    </div>'''
    seal_html = " &bull; ".join(_esc(x) for x in (diag.get('seal') or [])) or "Measurements: see telemetry above"
    export_fmt = _esc((params or {}).get('export_subtype', 'PCM_24')) if isinstance(params, dict) else 'PCM_24'

    freqs = metrics.get('fft_freqs', [])
    orig_db = metrics.get('fft_orig_db', [])
    proc_db = metrics.get('fft_proc_db', [])
    delta_db = metrics.get('fft_delta_db', [])
    
    svg_chart_full = generate_svg_spectrum(freqs, orig_db, proc_db, delta_db, zoom_mode=False) if freqs else ""
    svg_chart_zoom = generate_svg_spectrum(freqs, orig_db, proc_db, delta_db, zoom_mode=True) if freqs else ""
    
    # Track Map HTML (Phrase sectors & event auditing)
    track_map = metrics.get('track_map')
    if not track_map and 'sub_sync_summary' in metrics and isinstance(metrics['sub_sync_summary'], dict):
        track_map = metrics['sub_sync_summary'].get('track_map')

    import urllib.parse
    master_file = os.path.basename(metrics.get('master_path') or f"{track_name} - STUDIO_REMASTER.wav")
    delta_file = os.path.basename(metrics.get('delta_path') or f"{track_name} - DELTA_POISON.wav")
    raw_path_val = metrics.get('raw_path')
    if raw_path_val:
        try:
            rel_raw = os.path.relpath(raw_path_val, output_dir).replace('\\', '/')
        except Exception:
            rel_raw = f"../{os.path.basename(raw_path_val)}"
    else:
        rel_raw = f"../{track_name}.wav"

    audio_sources = {
        'master': f"./{urllib.parse.quote(master_file)}",
        'delta': f"./{urllib.parse.quote(delta_file)}",
        'raw': urllib.parse.quote(rel_raw),   # URL-encoded like the others; relative only, no local paths
    }
    track_map_html = generate_track_map_html(track_map, target_path=output_dir, audio_sources=audio_sources)

    # Match Input Loudness Telemetry Banner
    match_card_html = ""
    m_data = metrics.get('match_input_loudness')
    if m_data and isinstance(m_data, dict) and m_data.get('enabled'):
        m_st = m_data.get('status', 'UNKNOWN')
        b_col = '#10b981' if m_st == 'FULL_MATCH' else ('#f59e0b' if m_st == 'CEILING_LIMITED' else '#38bdf8')
        ref_name = os.path.basename(m_data.get('reference_track_path') or '') or 'Input Track / Reference'
        match_card_html = f'''
    <div style="background: #090c13; border: 1px solid {b_col}; border-radius: 8px; padding: 16px 20px; margin-bottom: 20px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid #1a2233; padding-bottom: 8px;">
        <div style="font-size: 11px; font-family: monospace; font-weight: 700; letter-spacing: 1.5px; color: {b_col};">
          &#x2696; MATCH INPUT LOUDNESS &bull; {m_st}
        </div>
        <div style="font-size: 10.5px; font-family: monospace; color: var(--muted);">
          REF: <span style="color: #fff;">{ref_name}</span>
        </div>
      </div>
      <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; text-align: center;">
        <div style="background: #0d111a; padding: 10px; border-radius: 6px;">
          <div style="font-size: 9px; font-family: monospace; color: var(--muted);">SOURCE LUFS</div>
          <div style="font-size: 16px; font-weight: bold; font-family: monospace; color: #fff; margin-top: 4px;">{m_data.get('lufs_orig', 'N/A')} <span style="font-size: 10px; color: var(--muted);">LUFS</span></div>
        </div>
        <div style="background: #0d111a; padding: 10px; border-radius: 6px;">
          <div style="font-size: 9px; font-family: monospace; color: var(--muted);">MASTER (PRE &rarr; POST)</div>
          <div style="font-size: 16px; font-weight: bold; font-family: monospace; color: {b_col}; margin-top: 4px;">{m_data.get('lufs_master_before')} &rarr; {m_data.get('lufs_master_after')}</div>
        </div>
        <div style="background: #0d111a; padding: 10px; border-radius: 6px;">
          <div style="font-size: 9px; font-family: monospace; color: var(--muted);">APPLIED GAIN</div>
          <div style="font-size: 16px; font-weight: bold; font-family: monospace; color: #38bdf8; margin-top: 4px;">{m_data.get('applied_gain_db', 0.0):+.2f} dB</div>
        </div>
        <div style="background: #0d111a; padding: 10px; border-radius: 6px;">
          <div style="font-size: 9px; font-family: monospace; color: var(--muted);">POST TRUE-PEAK (L / R)</div>
          <div style="font-size: 14px; font-weight: bold; font-family: monospace; color: #e2e8f0; margin-top: 4px;">{m_data.get('true_peak_after_l_dbfs')} / {m_data.get('true_peak_after_r_dbfs')} <span style="color: var(--muted); font-size: 10px;">(max {m_data.get('true_peak_after_max_dbfs')} dBFS)</span></div>
        </div>
      </div>
      <div style="margin-top: 10px; font-size: 11px; font-family: monospace; color: #94a3b8;">
        {m_data.get('reason', '')}
      </div>
    </div>'''

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>PHARMAKON // Mastering Certificate: {_esc(track_name)}</title>
  <style>
    :root {{
      --bg: #07090e;
      --card-bg: #0d1017;
      --border: #1e2638;
      --cyan: #06b6d4;
      --emerald: #10b981;
      --amber: #f59e0b;
      --red: #f43f5e;
      --text: #e2e8f0;
      --muted: #64748b;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
      padding: 30px 20px;
      display: flex;
      justify-content: center;
    }}
    .certificate-card {{
      max-width: 900px;
      width: 100%;
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 32px;
      box-shadow: 0 20px 50px rgba(0,0,0,0.6);
      position: relative;
      overflow: hidden;
    }}
    .cert-header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 1px solid var(--border);
      padding-bottom: 20px;
      margin-bottom: 24px;
    }}
    .cert-title h1 {{
      font-size: 24px;
      letter-spacing: 2px;
      color: #fff;
      font-weight: 800;
    }}
    .cert-title .subtitle {{
      font-size: 11px;
      letter-spacing: 2.5px;
      color: var(--cyan);
      margin-top: 4px;
      font-weight: 600;
    }}
    .cert-meta {{
      text-align: right;
      font-family: monospace;
      font-size: 11px;
      color: var(--muted);
      line-height: 1.6;
    }}
    .cert-meta .serial {{
      color: var(--amber);
      font-weight: bold;
    }}
    .track-banner {{
      background: rgba(6, 182, 212, 0.05);
      border: 1px solid rgba(6, 182, 212, 0.2);
      border-radius: 8px;
      padding: 14px 18px;
      margin-bottom: 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .track-name {{
      font-size: 18px;
      font-weight: 700;
      color: #fff;
    }}
    .track-specs {{
      font-family: monospace;
      font-size: 11px;
      color: var(--cyan);
    }}
    .telemetry-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 14px;
      margin-bottom: 20px;
    }}
    .t-card {{
      background: #090c13;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
    }}
    .t-label {{
      font-size: 9.5px;
      font-family: monospace;
      letter-spacing: 1.2px;
      color: var(--muted);
      margin-bottom: 6px;
    }}
    .t-val {{
      font-size: 20px;
      font-weight: 700;
      color: #fff;
      font-family: monospace;
    }}
    .t-val span {{
      font-size: 12px;
      color: var(--muted);
    }}
    .t-sub {{
      font-size: 11px;
      color: #94a3b8;
      margin-top: 4px;
    }}
    .energy-bar-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 10px;
      background: #090c13;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 16px;
      margin-bottom: 24px;
    }}
    .e-band {{
      text-align: center;
      border-right: 1px solid #1a2233;
      padding: 4px 6px;
    }}
    .e-band:last-child {{ border-right: none; }}
    .e-band-title {{ font-size: 9.5px; font-family: monospace; color: var(--muted); letter-spacing: 1px; }}
    .e-band-val {{ font-size: 15px; font-weight: bold; font-family: monospace; margin-top: 2px; }}
    .e-band-desc {{ font-size: 10px; color: #94a3b8; margin-top: 2px; }}

    .chart-section {{
      background: #090c13;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
      margin-bottom: 24px;
    }}
    .chart-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
      font-family: monospace;
      font-size: 11px;
      color: var(--muted);
    }}
    .chart-tabs {{
      display: flex;
      gap: 8px;
    }}
    .tab-btn {{
      background: #161e2e;
      border: 1px solid var(--border);
      color: #94a3b8;
      padding: 5px 12px;
      border-radius: 4px;
      font-family: monospace;
      font-size: 10px;
      cursor: pointer;
      transition: all 0.2s;
    }}
    .tab-btn:hover, .tab-btn.active {{
      background: var(--cyan);
      color: #000;
      font-weight: bold;
    }}
    .legend-item {{
      margin-left: 12px;
      font-size: 10.5px;
      font-weight: 600;
    }}
    .legend-dot {{
      display: inline-block;
      width: 8px;
      height: 8px;
      border-radius: 50%;
      margin-right: 4px;
    }}
    .cert-footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-top: 1px solid var(--border);
      padding-top: 18px;
      font-size: 11px;
      font-family: monospace;
      color: var(--muted);
    }}
    .cert-seal {{
      color: var(--emerald);
      font-weight: bold;
    }}
    /* Track Map Styles */
    .track-map-card {{
      background: #090c13;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px 20px;
      margin-bottom: 24px;
    }}
    .track-map-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid #1a2233;
      padding-bottom: 12px;
      margin-bottom: 14px;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .tm-legend {{
      display: flex;
      gap: 12px;
      font-family: monospace;
      font-size: 10px;
      font-weight: 700;
    }}
    .tm-timeline-bar {{
      position: relative;
      display: flex;
      width: 100%;
      height: 44px;
      background: #04060a;
      border: 1px solid #1f2738;
      border-radius: 6px;
      overflow: hidden;
      margin-bottom: 16px;
      gap: 2px;
      padding: 2px;
      cursor: pointer;
    }}
    .tm-player-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: #060911;
      border: 1px solid #1a2333;
      border-radius: 6px;
      padding: 8px 12px;
      margin-bottom: 10px;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .tm-player-btn {{
      background: #38bdf8;
      color: #030712;
      border: none;
      border-radius: 50%;
      width: 28px;
      height: 28px;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      font-size: 11px;
      font-weight: bold;
      transition: all 0.15s ease;
      box-shadow: 0 0 10px rgba(56, 189, 248, 0.4);
    }}
    .tm-player-btn:hover {{
      background: #7dd3fc;
      transform: scale(1.08);
      box-shadow: 0 0 14px rgba(56, 189, 248, 0.7);
    }}
    .tm-player-time {{
      font-family: monospace;
      font-size: 11px;
      letter-spacing: 0.5px;
    }}
    .tm-playing-pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: #0d121f;
      border: 1px solid #1e293b;
      padding: 3px 8px;
      border-radius: 4px;
    }}
    .tm-source-switch {{
      display: flex;
      background: #0a0f1d;
      border: 1px solid #1e293b;
      border-radius: 4px;
      overflow: hidden;
      gap: 1px;
    }}
    .tm-src-btn {{
      background: transparent;
      border: none;
      color: #64748b;
      font-family: monospace;
      font-size: 9.5px;
      font-weight: 700;
      padding: 4px 9px;
      cursor: pointer;
      transition: all 0.15s;
    }}
    .tm-src-btn:hover {{
      color: #e2e8f0;
      background: rgba(255, 255, 255, 0.05);
    }}
    .tm-src-btn.active {{
      background: #38bdf8;
      color: #030712;
      font-weight: 800;
      box-shadow: 0 0 8px rgba(56, 189, 248, 0.5);
    }}
    .tm-playhead-line {{
      position: absolute;
      top: 0;
      bottom: 0;
      width: 2px;
      background: #38bdf8;
      box-shadow: 0 0 8px #38bdf8;
      z-index: 10;
      pointer-events: none;
      transition: left 0.05s linear;
    }}
    .tm-playhead-bead {{
      position: absolute;
      top: -3px;
      left: -4px;
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: #fff;
      box-shadow: 0 0 6px #38bdf8;
    }}
    .tm-seg {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      align-items: center;
      border: 1px solid;
      border-radius: 4px;
      cursor: pointer;
      transition: all 0.2s;
      overflow: hidden;
      user-select: none;
      min-width: 32px;
    }}
    .tm-seg:hover, .tm-seg.active {{
      filter: brightness(1.3);
      box-shadow: 0 0 10px currentColor;
    }}
    .tm-seg-tag {{
      font-size: 9.5px;
      font-weight: 800;
      font-family: monospace;
      letter-spacing: 0.8px;
    }}
    .tm-seg-time {{
      font-size: 8.5px;
      color: #94a3b8;
      font-family: monospace;
      white-space: nowrap;
    }}
    .tm-sectors-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 10px;
    }}
    @media (max-width: 800px) {{
      .tm-sectors-grid {{ grid-template-columns: repeat(2, 1fr); }}
    }}
    .tm-sector-card {{
      background: #0d111a;
      border: 1px solid #1a2233;
      border-radius: 6px;
      padding: 10px 12px;
      cursor: pointer;
      transition: all 0.2s;
    }}
    .tm-sector-card:hover, .tm-sector-card.active {{
      border-color: #38bdf8;
      background: #111724;
      transform: translateY(-2px);
      box-shadow: 0 4px 16px rgba(0,0,0,0.5);
    }}
    .tm-card-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1px solid #161e2e;
      padding-bottom: 6px;
      margin-bottom: 8px;
    }}
    .tm-card-badge {{
      font-size: 8.5px;
      font-weight: 800;
      font-family: monospace;
      padding: 2px 5px;
      border-radius: 3px;
    }}
    .tm-card-title {{
      font-size: 10px;
      font-weight: 700;
      color: #fff;
      font-family: monospace;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      flex: 1;
      margin: 0 6px;
    }}
    .tm-card-time {{
      font-size: 9px;
      color: var(--muted);
      font-family: monospace;
    }}
    
    .tm-inspector {{
      background: #090d16;
      border: 1px solid #1e293b;
      border-radius: 6px;
      padding: 12px 16px;
      margin-bottom: 16px;
      box-shadow: 0 4px 20px rgba(0,0,0,0.6);
    }}
    .tm-insp-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid #161e2e;
      padding-bottom: 8px;
      margin-bottom: 10px;
    }}
    .tm-insp-controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: flex-end;
    }}
    .tm-control-group {{
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .tm-label {{
      font-size: 8.5px;
      font-weight: 700;
      color: #64748b;
      font-family: monospace;
      letter-spacing: 0.5px;
    }}
    .tm-select, .tm-input {{
      background: #04060a;
      border: 1px solid #334155;
      color: #fff;
      border-radius: 4px;
      padding: 4px 8px;
      font-size: 11px;
      font-family: monospace;
    }}
    .tm-input-num {{
      width: 58px;
      text-align: center;
    }}
    .tm-nudge-btn {{
      background: #1e293b;
      border: 1px solid #334155;
      color: #94a3b8;
      border-radius: 3px;
      padding: 3px 6px;
      font-size: 9px;
      font-family: monospace;
      cursor: pointer;
      transition: all 0.15s;
    }}
    .tm-nudge-btn:hover {{
      background: #38bdf8;
      color: #000;
    }}
    .tm-btn {{
      border: none;
      border-radius: 4px;
      padding: 6px 12px;
      font-size: 10px;
      font-weight: 800;
      font-family: monospace;
      cursor: pointer;
      transition: all 0.2s;
    }}
    .tm-btn-play {{
      background: #0ea5e9;
      color: #fff;
    }}
    .tm-btn-play:hover {{
      background: #38bdf8;
      box-shadow: 0 0 10px #38bdf866;
    }}
    .tm-btn-save {{
      background: #10b981;
      color: #04060a;
    }}
    .tm-btn-save:hover {{
      background: #34d399;
      box-shadow: 0 0 10px #10b98166;
    }}
    .tm-kick-strip {{
      width: 100%;
      height: 20px;
      background: #04060a;
      border: 1px solid #1e293b;
      border-radius: 4px;
      position: relative;
      overflow: hidden;
      display: flex;
      align-items: center;
    }}
    .tm-kick-dot {{
      position: absolute;
      top: 3px;
      width: 3px;
      height: 14px;
      border-radius: 1.5px;
      cursor: pointer;
      transition: transform 0.1s;
    }}
    .tm-kick-dot:hover {{
      transform: scaleY(1.3);
      box-shadow: 0 0 6px currentColor;
    }}
    .tm-notice-disclaimer {{
      font-size: 9px;
      color: #64748b;
      font-family: monospace;
      margin-top: 8px;
      font-style: italic;
    }}
    .tm-toast {{
      position: fixed;
      bottom: 24px;
      right: 24px;
      background: #10b981;
      color: #04060a;
      font-family: monospace;
      font-weight: 800;
      font-size: 11px;
      padding: 8px 16px;
      border-radius: 4px;
      box-shadow: 0 4px 16px rgba(0,0,0,0.8);
      z-index: 9999;
    }}

    .tm-grid-row {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 9.5px;
      font-family: monospace;
      margin-bottom: 4px;
    }}
    .tm-lbl {{ color: var(--muted); }}
    .tm-val {{ color: #e2e8f0; font-weight: 600; }}

    @media print {{
      body {{ background: #fff; color: #000; padding: 0; }}
      .certificate-card {{ border: 1px solid #ccc; box-shadow: none; }}
      .tab-btn {{ display: none; }}
    }}
  </style>
</head>
<body>
  <div class="certificate-card">
    <div class="cert-header">
      <div class="cert-title">
        <h1>PHARMAKON 3.3 PRO</h1>
        <div class="subtitle">MASTERING &amp; SPECTRAL DIAGNOSIS CERTIFICATE</div>
      </div>
      <div class="cert-meta">
        <div class="serial">{serial_no}</div>
        <div>DATE: {timestamp}</div>
        <div>ARCHITECT: LEX GEREK</div>
      </div>
    </div>

    <div class="track-banner">
      <div>
        <div style="font-size: 11px; font-family: monospace; color: var(--muted); margin-bottom: 2px;">REMASTERED AUDIO TARGET:</div>
        <div class="track-name">{_esc(track_name)}</div>
      </div>
      <div class="track-specs">
        {metrics.get('sample_rate', '&mdash;')} Hz &bull; WAV {export_fmt} &bull; {metrics.get('duration_sec', '&mdash;')}s
      </div>
    </div>

    <div class="telemetry-grid">
      <div class="t-card">
        <div class="t-label">4X TRUE-PEAK (MEASURED)</div>
        <div class="t-val">{tp_proc} <span>dBTP</span></div>
        <div class="t-sub">Raw: {tp_orig} dBTP</div>
      </div>
      <div class="t-card">
        <div class="t-label">INTEGRATED LOUDNESS (LUFS)</div>
        <div class="t-val">{lufs_proc} <span>LUFS</span></div>
        <div class="t-sub">PLR: {plr_proc} dB ({lufs_sign}{lufs_diff} LUFS)</div>
      </div>
      <div class="t-card">
        <div class="t-label">TRANSIENT CREST FACTOR</div>
        <div class="t-val">{crest_proc} <span>dB</span></div>
        <div class="t-sub">Raw: {crest_orig} dB</div>
      </div>
      <div class="t-card">
        <div class="t-label">AUTO ANTIDOTE v2</div>
        <div class="t-val">{anti_val}</div>
        <div class="t-sub">{anti_sub}</div>
      </div>
      <div class="t-card">
        <div class="t-label">SUB-BASS SOLIDIFICATION &amp; PHASE</div>
        <div class="t-val">{sub_corr_p} <span>Corr</span></div>
        <div class="t-sub">Phase: {sub_corr_o} &rarr; {sub_corr_p} (Mono below crossover)</div>
      </div>
      <div class="t-card">
        <div class="t-label">3D STEREO WIDTH (MID-SIDE)</div>
        <div class="t-val">+{metrics.get('stereo_expansion_db', 0.0)} <span>dB</span></div>
        <div class="t-sub">Mid-side side level (measured)</div>
      </div>
    </div>

    {diagnosis_html}
    {match_card_html}
    {track_map_html}
    <!-- 4-Band Energy Shift Summary -->
    <div class="energy-bar-grid">
      <div class="e-band">
        <div class="e-band-title">SUB (20-120 Hz)</div>
        <div class="e-band-val" style="color:#fde047;">{_tb('sub')}</div>
        <div class="e-band-desc">vs overall level</div>
      </div>
      <div class="e-band">
        <div class="e-band-title">BODY (120 Hz-2 kHz)</div>
        <div class="e-band-val" style="color:#93c5fd;">{_tb('body')}</div>
        <div class="e-band-desc">vs overall level</div>
      </div>
      <div class="e-band">
        <div class="e-band-title">PRESENCE (2-5 kHz)</div>
        <div class="e-band-val" style="color:#f43f5e;">{_tb('presence')}</div>
        <div class="e-band-desc">vs overall level</div>
      </div>
      <div class="e-band">
        <div class="e-band-title">BRILLIANCE / AIR (5-20 kHz)</div>
        <div class="e-band-val" style="color:#10b981;">{_tb('brilliance')} / {_tb('air')}</div>
        <div class="e-band-desc">vs overall level</div>
      </div>
    </div>

    <div class="chart-section">
      <div class="chart-header">
        <div class="chart-tabs">
          <button id="tabFull" class="tab-btn active" onclick="showChart('full')">FULL SPECTRUM (20Hz - 20kHz)</button>
          <button id="tabZoom" class="tab-btn" onclick="showChart('zoom')">SURGICAL ZOOM (1kHz - 8kHz)</button>
        </div>
        <div>
          <span class="legend-item"><span class="legend-dot" style="background:#f43f5e;"></span> RAW AI</span>
          <span class="legend-item"><span class="legend-dot" style="background:#10b981;"></span> MASTER</span>
          <span class="legend-item"><span class="legend-dot" style="background:#f59e0b;"></span> DELTA RESIDUE (&Delta;, +22 dB display offset)</span>
        </div>
      </div>
      <div id="chartContainerFull">{svg_chart_full}</div>
      <div id="chartContainerZoom" style="display:none;">{svg_chart_zoom}</div>
    </div>

    <div class="cert-footer">
      <div>PHARMAKON DSP ARCHITECTURE &bull; OPEN-SOURCE MIT LICENSE &copy; 2026 LEX GEREK</div>
      <div class="cert-seal">{seal_html}</div>
    </div>
  </div>

  <script>
    function showChart(mode) {{
      document.getElementById('chartContainerFull').style.display = mode === 'full' ? 'block' : 'none';
      document.getElementById('chartContainerZoom').style.display = mode === 'zoom' ? 'block' : 'none';
      document.getElementById('tabFull').classList.toggle('active', mode === 'full');
      document.getElementById('tabZoom').classList.toggle('active', mode === 'zoom');
    }}
    function focusTrackSector(idx) {{
      document.querySelectorAll('.tm-sector-card').forEach(c => c.classList.remove('active'));
      document.querySelectorAll('.tm-seg').forEach(s => s.classList.remove('active'));
      const card = document.getElementById('tm-sec-' + idx);
      const seg = document.getElementById('tm-seg-' + idx);
      if (card) {{
        card.classList.add('active');
        card.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
      }}
      if (seg) {{
        seg.classList.add('active');
      }}
    }}
  </script>
</body>
</html>"""

    with open(report_file, 'w', encoding='utf-8') as f:
        f.write(html_content)
    return report_file

def _open_folder(path):
    """Shows the output folder: Explorer on Windows, Finder on macOS, xdg-open on Linux."""
    import shutil
    import subprocess    # local imports: keeps apply_tape_warmth_v2 at its pinned line
    try:
        if sys.platform == 'win32':
            os.system(f'explorer "{path}"')
        elif sys.platform == 'darwin':
            subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("xdg-open") and os.environ.get("DISPLAY"):
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def compute_null_delta(raw, master, sr):
    """Null test residue: original minus the master gain-matched to the
    original's integrated loudness. Without the match, a master that is simply
    louder leaves the whole song in the delta. Returns (delta, gain_db applied
    to the master)."""
    raw_st = ensure_stereo(raw).astype(np.float64)
    master_st = ensure_stereo(master).astype(np.float64)
    n = min(len(raw_st), len(master_st))
    raw_st, master_st = raw_st[:n], master_st[:n]
    gain_db = 0.0
    lufs_raw = calc_integrated_lufs(raw_st, sr)
    lufs_master = calc_integrated_lufs(master_st, sr)
    if lufs_raw > -70.0 and lufs_master > -70.0:
        gain_db = float(np.clip(lufs_raw - lufs_master, -24.0, 24.0))
    delta = raw_st - master_st * (10.0 ** (gain_db / 20.0))
    return delta.astype(np.float32), round(gain_db, 2)


def process_single_file(file_path, params=None, open_folder=True):
    """Processes a single audio file and outputs lossless master WAV + metrics."""
    file_path = file_path.strip().strip('"').strip("'")
    if not os.path.isfile(file_path):
        print(f"[ERROR] File not found: {file_path}")
        return None, None

    if params is None:
        params = dict(DEFAULT_PARAMS)
# Sub-Sync defaults to off per specification

    base_dir = os.path.dirname(file_path)
    filename = os.path.basename(file_path)
    track_title, ext = os.path.splitext(filename)

    mode_label = "PHARMAKON 2 (PRO RACK)" if params.get('mode') == 'pharmakon2' else "PHARMAKON 1 (AUTO ANTIDOTE)"
    print(f"\n=======================================================")
    print(f"    PHARMAKON // {mode_label}")
    print(f"    Track: {track_title}")
    print(f"=======================================================\n")

    print(f"[1/4] Loading audio: {filename}...")
    try:
        audio, sr = sf.read(file_path, dtype='float32')
    except Exception as e:
        print(f"[ERROR] Could not read audio file: {e}")
        return None, None

    print(f"[2/4] DSP Processing: Infrasonic Cut (<{params.get('sub_cutoff', 32)}Hz) & Mono Crossover (<{params.get('mono_crossover', 120)}Hz)...")
    print(f"[3/4] Highs: Anti-AI Dynamic De-Harshing & 3D Mid-Side (+{round((params.get('side_stereo_boost', 1.2)-1)*100)}% width)...")
    print(f"[4/4] Summing, Analog Tape Warmth & 4x True-Peak Limiter ({params.get('target_ceiling_db', -0.3)} dBFS)...")

    full_mix, metrics = process_audio_array(audio, sr, params)
    try:
        metrics['track_map'] = _track_map_module().build_provisional_track_map(audio, sr=sr)
    except Exception as tm_err:
        print(f"[WARN] Track Map build error for single file: {tm_err}")

    out_dir = os.path.join(base_dir, "Remaster")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"{track_title} - STUDIO_REMASTER.wav")
    metrics['master_path'] = os.path.abspath(out_file)
    metrics['raw_path'] = os.path.abspath(file_path)

    export_subtype = str(params.get('export_subtype', 'PCM_24')) if isinstance(params, dict) else 'PCM_24'
    sf.write(out_file, full_mix, sr, subtype=export_subtype)
    metrics['export_verification'] = {
        'master': verify_wav_export(out_file, expected_subtype=export_subtype, expected_sr=sr)
    }

    # Match Input Loudness stage for single file
    if params and params.get('match_input_loudness'):
        matched_audio, match_loudness_report = apply_match_input_loudness(
            full_mix, sr, orig_audio=audio, orig_path=file_path, target_ceiling_db=params.get('target_ceiling_db', -0.3)
        )
        if match_loudness_report.get('status') != 'REFERENCE_UNAVAILABLE':
            matched_master_path = os.path.join(out_dir, f"{track_title} - MASTER_MATCHED_LUFS.wav")
            sf.write(matched_master_path, matched_audio, sr, subtype=export_subtype)
            print(f"  Match Input Loudness: {match_loudness_report.get('status')} (applied gain: {match_loudness_report.get('applied_gain_db'):+.2f} dB, final LUFS: {match_loudness_report.get('lufs_master_after')})")
        else:
            print(f"  Match Input Loudness: {match_loudness_report.get('reason')}")
        metrics['match_input_loudness'] = match_loudness_report
        metrics['matched_master_path'] = matched_master_path

    # Save Extracted Poison Delta (Null Difference: original - loudness-matched master)
    try:
        delta_audio, metrics['delta_gain_match_db'] = compute_null_delta(audio, full_mix, sr)
        out_delta = os.path.join(out_dir, f"{track_title} - DELTA_POISON.wav")
        sf.write(out_delta, delta_audio.astype(np.float32), sr, subtype='PCM_24')
        metrics['export_verification']['delta'] = verify_wav_export(out_delta, expected_subtype='PCM_24', expected_sr=sr)
        metrics['delta_path'] = out_delta
        print(f"  Delta Poison: {os.path.basename(out_delta)}")
    except Exception as d_err:
        print(f"[WARN] Could not export delta poison: {d_err}")
    try:
        report_file = generate_mastering_report_html(track_title, metrics, out_dir, params)
        metrics['report_path'] = report_file
    except Exception as rep_err:
        print(f"[WARN] Could not generate HTML report: {rep_err}")

    print(f"\n=======================================================")
    print(f"  SUCCESS! Remaster completed!")
    print(f"  Master file: {os.path.basename(out_file)}")
    print(f"  Location:    {out_dir}")
    print(f"  True-Peak:   {metrics['true_peak_orig_db']} dBFS -> {metrics['true_peak_proc_db']} dBFS")
    print(f"  Loudness:    {metrics['lufs_orig']} LUFS -> {metrics['lufs_proc']} LUFS")
    print(f"=======================================================\n")

    if open_folder:
        _open_folder(out_dir)

    return out_file, metrics

def process_stems_folder(target_folder, params=None, open_folder=True):
    """Processes 4-stem folder (vocals, drums, bass, other) with individual stem treatments."""
    target_folder = target_folder.strip().strip('"').strip("'")
    if not os.path.isdir(target_folder):
        print(f"[ERROR] Folder not found: {target_folder}")
        return None, None

    if params is None:
        params = dict(DEFAULT_PARAMS)
# Sub-Sync defaults to off per specification

    audio_files = []
    for ext in SUPPORTED_EXTS:
        audio_files.extend(glob.glob(os.path.join(target_folder, f"*{ext}")))

    if not audio_files:
        print(f"[ERROR] No audio files found in: {target_folder}")
        return None, None

    stem_groups = group_stem_files(audio_files)
    is_stem_set = sum(1 for g in stem_groups.values() if g) >= 2 and any(stem_groups[k] for k in ("vocals", "drums", "bass"))

    if not is_stem_set:
        if len(audio_files) == 1:
            print(f"[INFO] Folder contains a single track. Running Full Track Mastering...")
            return process_single_file(audio_files[0], params=params, open_folder=open_folder)
        else:
            print("[INFO] Could not find all 4 stems (vocals, drums, bass, other).")
            print(f"Found {len(audio_files)} files. Running Full Track Mastering on: {os.path.basename(audio_files[0])}")
            return process_single_file(audio_files[0], params=params, open_folder=open_folder)

    track_name = os.path.basename(target_folder)
    mode_label = "PHARMAKON 2 (PRO STEM RACK)" if params.get('mode') == 'pharmakon2' else "PHARMAKON 1 (AUTO STEM ANTIDOTE)"
    print(f"\n=======================================================")
    print(f"    PHARMAKON // {mode_label}")
    print(f"    Track: {track_name}")
    print(f"=======================================================\n")

    buses, sr = load_stem_buses(stem_groups)
    for k in ("vocals", "drums", "bass", "other"):
        names = ", ".join(os.path.basename(p) for p in stem_groups[k]) or "(none)"
        print(f"  {k:6s} bus: {names}")
    vocals, drums, bass, other = buses["vocals"], buses["drums"], buses["bass"], buses["other"]

    raw_sum = vocals + drums + bass + other

    # Extract DSP parameters
    sub_cut = float(params.get('sub_cutoff', 32.0))
    mono_cross = float(params.get('mono_crossover', 120.0))
    deharsh_f = float(params.get('deharsh_freq', 5000.0))
    deharsh_q = float(params.get('deharsh_q', 2.8))
    deharsh_depth = float(params.get('deharsh_depth', 1.0))
    side_boost = float(params.get('side_stereo_boost', 1.25))
    punch_factor = float(params.get('drum_punch', 1.0))
    target_ceiling_db = float(params.get('target_ceiling_db', -0.3))

    # --- BASS ---
    print(f"[1/4] BASS: Sub-cut {sub_cut}Hz, Mono below {mono_cross}Hz, Warmth saturation...")
    bass_clean = butter_highpass(bass, sub_cut, sr, order=4)
    bass_low = butter_lowpass(bass_clean, mono_cross, sr, order=4)
    bass_high = butter_highpass(bass_clean, mono_cross, sr, order=4)
    mono_low = np.mean(bass_low, axis=1, keepdims=True)
    mono_low_stereo = np.repeat(mono_low, 2, axis=1)
    bass_proc = mono_low_stereo + bass_high
    bass_proc = soft_clip_oversampled(bass_proc * 1.05, sr, 0.98)

    # --- DRUMS ---
    print(f"[2/4] DRUMS: Envelope Follower Transient Punch (x{punch_factor})...")
    drums_proc = enhance_drum_transients(drums, sr, punch_factor=punch_factor)

    # --- SUB-SYNC PHASE ALIGNMENT (KICK & BASS) ---
    sub_sync_cfg = resolve_sub_sync_config(params)
    effective_mode = sub_sync_cfg['effective_mode']

# Sub-Sync defaults to off per specification

    sub_sync_summary_result = None
    sub_sync_mode_result = 'Bypassed'
    sub_sync_corrected_events_result = 0

    if effective_mode == 'off':
        print("      Sub-Sync: Bypass (Disabled by user configuration)")
    elif effective_mode in ('limiter_aware', 'local_guard'):
        try:
            process_local_sub_sync = _track_map_module().process_local_sub_sync
            bass_proc, sync_summary, _ = process_local_sub_sync(
                drums_stereo=drums_proc,
                bass_stereo=bass_proc,
                sr=sr,
                min_gain_db=sub_sync_cfg.get('sub_sync_min_gain_db', 0.00),
                max_lag_ms=sub_sync_cfg.get('sub_sync_max_lag_ms', 3.0),
                limiter_penalty=sub_sync_cfg.get('sub_sync_limiter_penalty', 1.20),
            )
            print(
                f"      Sub-Sync (Local Guard 3.0): Phase-locked {sync_summary.get('events_corrected', 0)}/{sync_summary.get('events_detected', 0)} kicks "
                f"(avg shift: {sync_summary.get('average_shift_ms', 0.0):.2f}ms) with True-Peak Guard"
            )
            sub_sync_summary_result = sync_summary
            sub_sync_mode_result = 'Local Guard 3.0'
            sub_sync_corrected_events_result = sync_summary.get('events_corrected', 0)
        except Exception as e:
            logger.warning(f"Local Guard 3.0 fallback: {e}")
            bass_proc, meta = align_sub_phase_limiter_aware(
                drums_proc,
                bass_proc,
                sr,
                max_lag_ms=sub_sync_cfg['sub_sync_max_lag_ms'],
                min_gain_db=sub_sync_cfg['sub_sync_min_gain_db'],
                limiter_penalty=sub_sync_cfg['sub_sync_limiter_penalty'],
                crossover_hz=sub_sync_cfg['sub_sync_crossover_hz'],
                window_sec=sub_sync_cfg['sub_sync_window_sec'],
                pre_trigger_sec=sub_sync_cfg['sub_sync_pre_trigger_sec'],
                max_xover_drop_db=sub_sync_cfg['sub_sync_max_xover_drop_db'],
                min_signal_rms_dbfs=sub_sync_cfg['sub_sync_energy_floor_dbfs'],
            )
            if meta.get('safe_path_engaged'):
                print(f"      Sub-Sync (Limiter-Aware): Safe-Bypass engaged ({meta.get('reason', 'acoustic / low energy')}) - 0.000 dB delta")
            else:
                print(
                    f"      Sub-Sync (Limiter-Aware 3.0): Phase-locked {meta['events_corrected']}/{meta['events_detected']} kicks "
                    f"(avg shift: {meta['average_shift_ms']:.2f}ms, inverted: {meta['events_polarity_inverted']}) "
                    f"with True-Peak Guard"
                )
            sub_sync_summary_result = meta
            sub_sync_mode_result = 'Limiter-Aware 3.0'
            sub_sync_corrected_events_result = meta.get('events_corrected', 0)
    elif effective_mode == 'existing_guard':
        bass_proc, meta = align_sub_phase_limiter_aware(
            drums_proc,
            bass_proc,
            sr,
            max_lag_ms=sub_sync_cfg['sub_sync_max_lag_ms'],
            min_gain_db=sub_sync_cfg['sub_sync_min_gain_db'],
            limiter_penalty=sub_sync_cfg['sub_sync_limiter_penalty'],
            crossover_hz=sub_sync_cfg['sub_sync_crossover_hz'],
            window_sec=sub_sync_cfg['sub_sync_window_sec'],
            pre_trigger_sec=sub_sync_cfg['sub_sync_pre_trigger_sec'],
            max_xover_drop_db=sub_sync_cfg['sub_sync_max_xover_drop_db'],
            min_signal_rms_dbfs=sub_sync_cfg['sub_sync_energy_floor_dbfs'],
        )
        if meta.get('safe_path_engaged'):
            print(f"      Sub-Sync (Existing Guard): Safe-Bypass engaged ({meta.get('reason', 'acoustic / low energy')}) - 0.000 dB delta")
        else:
            print(
                f"      Sub-Sync (Existing Guard 2.0): Phase-locked {meta['events_corrected']}/{meta['events_detected']} kicks "
                f"(avg shift: {meta['average_shift_ms']:.2f}ms, inverted: {meta['events_polarity_inverted']}) "
                f"with True-Peak Guard"
            )
        sub_sync_summary_result = meta
        sub_sync_mode_result = 'Existing Guard 2.0'
        sub_sync_corrected_events_result = meta.get('events_corrected', 0)
    else:
        bass_proc, sub_lag, sub_pol = align_sub_phase_legacy(drums_proc, bass_proc, sr, max_lag_ms=6.0)
        pol_str = " (180 deg inverted)" if sub_pol < 0 else ""
        print(f"      Sub-Sync (Legacy): Phase aligned bass sub-band by {sub_lag} samples{pol_str}")
        sub_sync_mode_result = 'Legacy Sub-Sync'

    # --- VOCALS ---
    print(f"[3/4] VOCALS: Dynamic De-Harshing ({deharsh_f}Hz), Soft Saturation...")
    vocals_clean = butter_highpass(vocals, 85, sr, order=3)
    vocals_deharsh = dynamic_deharsh(vocals_clean, sr, center_freq=deharsh_f, q=deharsh_q, depth=deharsh_depth,
                                     calibrated=bool(resolve_sound_profile(params)[1]['deharsh_calibrated']))
    vocals_proc = saturate_vocal_oversampled(vocals_deharsh, sr, drive=1.08, ceiling=0.96, oversample=4)

    # --- OTHER / SYNTHS ---
    print(f"[4/4] SYNTHS: Highpass 115Hz, 3D Mid-Side (+{round((side_boost-1)*100)}% stereo)...")
    other_clean = butter_highpass(other, 115, sr, order=3)
    mid = 0.5 * (other_clean[:, 0] + other_clean[:, 1])
    side = 0.5 * (other_clean[:, 0] - other_clean[:, 1])
    side_widened = side * side_boost
    other_proc = np.column_stack([mid + side_widened, mid - side_widened])

    # --- MASTER SUM & 4X TRUE-PEAK LIMITER ---
    print(f"\n>>> Summing to Master Mix and 4x True-Peak Limiting ({target_ceiling_db} dBFS)...")
    v_g = float(params.get('vocals_gain', 1.0))
    d_g = float(params.get('drums_gain', 1.0))
    b_g = float(params.get('bass_gain', 1.0))
    o_g = float(params.get('other_gain', 1.0))
    
    master_mix = drums_proc * d_g + bass_proc * b_g + vocals_proc * v_g + other_proc * o_g
    master_mix, true_peak_out = true_peak_limiter(master_mix, sr, target_ceiling_db=target_ceiling_db, oversample=4,
                                                  precise=bool(resolve_sound_profile(params)[1]['limiter_precise']))

    remaster_dir = os.path.join(target_folder, "Remaster")
    os.makedirs(remaster_dir, exist_ok=True)

    export_subtype = str(params.get('export_subtype', 'PCM_24')) if isinstance(params, dict) else 'PCM_24'

    # Match Input Loudness stage for stems
    match_loudness_report = None
    matched_master_path = None
    if params and params.get('match_input_loudness'):
        ref_cand = params.get('reference_track_path')
        if not ref_cand or not os.path.exists(ref_cand):
            parent_dir = os.path.dirname(os.path.abspath(target_folder))
            cands = [os.path.join(parent_dir, f) for f in os.listdir(parent_dir) if f.lower().endswith(('.wav', '.flac')) and 'stem' not in f.lower()]
            if not cands:
                cands = [os.path.join(target_folder, f) for f in os.listdir(target_folder) if f.lower().endswith(('.wav', '.flac')) and f.lower() not in ('drums.wav', 'bass.wav', 'vocals.wav', 'other.wav')]
            ref_cand = cands[0] if cands else None
        matched_audio, match_loudness_report = apply_match_input_loudness(
            master_mix, sr, orig_path=ref_cand, target_ceiling_db=target_ceiling_db
        )
        if match_loudness_report.get('status') != 'REFERENCE_UNAVAILABLE':
            matched_master_path = os.path.join(remaster_dir, f"{track_name} - MASTER_MATCHED_LUFS.wav")
            sf.write(matched_master_path, matched_audio, sr, subtype=export_subtype)
            print(f"  Match Input Loudness: {match_loudness_report.get('status')} (applied gain: {match_loudness_report.get('applied_gain_db'):+.2f} dB, final LUFS: {match_loudness_report.get('lufs_master_after')})")
        else:
            print(f"  Match Input Loudness: {match_loudness_report.get('reason')}")

    # Save cleaned stems
    v_out = os.path.join(remaster_dir, f"{track_name} - vocals_cleaned.wav")
    d_out = os.path.join(remaster_dir, f"{track_name} - drums_punched.wav")
    b_out = os.path.join(remaster_dir, f"{track_name} - bass_monofied.wav")
    o_out = os.path.join(remaster_dir, f"{track_name} - other_widened.wav")
    master_path = os.path.join(remaster_dir, f"{track_name} - STUDIO_REMASTER.wav")
    raw_sum_path = os.path.join(remaster_dir, f"{track_name} - RAW_SUM.wav")

    export_subtype = str(params.get('export_subtype', 'PCM_24')) if isinstance(params, dict) else 'PCM_24'
    sf.write(v_out, vocals_proc, sr, subtype=export_subtype)
    sf.write(d_out, drums_proc, sr, subtype=export_subtype)
    sf.write(b_out, bass_proc, sr, subtype=export_subtype)
    sf.write(o_out, other_proc, sr, subtype=export_subtype)
    sf.write(master_path, master_mix, sr, subtype=export_subtype)
    sf.write(raw_sum_path, raw_sum, sr, subtype=export_subtype)
    export_verif = {
        'vocals': verify_wav_export(v_out, expected_subtype=export_subtype, expected_sr=sr),
        'drums': verify_wav_export(d_out, expected_subtype=export_subtype, expected_sr=sr),
        'bass': verify_wav_export(b_out, expected_subtype=export_subtype, expected_sr=sr),
        'other': verify_wav_export(o_out, expected_subtype=export_subtype, expected_sr=sr),
        'master': verify_wav_export(master_path, expected_subtype=export_subtype, expected_sr=sr),
        'raw_sum': verify_wav_export(raw_sum_path, expected_subtype=export_subtype, expected_sr=sr),
    }
    metrics = calc_audio_metrics(raw_sum, master_mix, sr, params)
    metrics['diagnosis'] = build_spectral_diagnosis(raw_sum, master_mix, sr, metrics, params, extra={
        'sound_profile': resolve_sound_profile(params)[0],
        'antidote_v2_corrections': None,
        'deharsh_freq_used': float(deharsh_f),
        'tape_stage_gain_db': None,
        'target_ceiling_db': target_ceiling_db,
        'mode': 'stems',
    })
    metrics['sound_profile'] = resolve_sound_profile(params)[0]
    metrics['sub_sync_summary'] = sub_sync_summary_result
    metrics['sub_sync_mode'] = sub_sync_mode_result
    metrics['sub_sync_corrected_events'] = sub_sync_corrected_events_result
    metrics['match_input_loudness'] = match_loudness_report
    metrics['matched_master_path'] = matched_master_path
    if sub_sync_summary_result and isinstance(sub_sync_summary_result, dict) and 'track_map' in sub_sync_summary_result:
        metrics['track_map'] = sub_sync_summary_result['track_map']
    else:
        try:
            metrics['track_map'] = _track_map_module().build_provisional_track_map(raw_sum, sr=sr)
        except Exception as tm_err:
            print(f"[WARN] Track Map build error: {tm_err}")

    # Save Extracted Poison Delta (Null Difference: raw sum - loudness-matched master)
    try:
        delta_audio, delta_gain_db = compute_null_delta(raw_sum, master_mix, sr)
        if metrics:
            metrics['delta_gain_match_db'] = delta_gain_db
        delta_path = os.path.join(remaster_dir, f"{track_name} - DELTA_POISON.wav")
        sf.write(delta_path, delta_audio.astype(np.float32), sr, subtype='PCM_24')
        export_verif['delta'] = verify_wav_export(delta_path, expected_subtype='PCM_24', expected_sr=sr)
        if metrics:
            metrics['master_path'] = os.path.abspath(master_path)
            metrics['raw_path'] = os.path.abspath(raw_sum_path)
            metrics['delta_path'] = delta_path
        print(f"  Delta Poison: {os.path.basename(delta_path)}")
    except Exception as d_err:
        print(f"[WARN] Could not export delta poison for stems: {d_err}")
    try:
        report_file = generate_mastering_report_html(track_name, metrics, remaster_dir, params)
        metrics['report_path'] = report_file
    except Exception as rep_err:
        print(f"[WARN] Could not generate stems HTML report: {rep_err}")
    if metrics:
        metrics['raw_sum_path'] = raw_sum_path
        metrics['export_verification'] = export_verif
        metrics['sub_sync_config'] = sub_sync_cfg

    print(f"\n=======================================================")
    print(f"  SUCCESS! Remaster completed!")
    print(f"  Master file: {os.path.basename(master_path)}")
    print(f"  Location:    {remaster_dir}")
    print(f"  True-Peak:   {metrics['true_peak_orig_db']} dBFS -> {metrics['true_peak_proc_db']} dBFS")
    print(f"  Loudness:    {metrics['lufs_orig']} LUFS -> {metrics['lufs_proc']} LUFS")
    print(f"=======================================================\n")

    if open_folder:
        _open_folder(remaster_dir)

    return master_path, metrics

# -----------------------------------------------------------------------------
# AUTONOMOUS STEM SEPARATION & DEEP STEM MASTERING
# -----------------------------------------------------------------------------

STEM_KICK_GATE_S = 0.12    # after each kick: low-end energy above the bass floor goes to Drums
STEM_KICK_PRE_S = 0.01     # the gate opens this long before the detected kick onset
STEM_KICK_FLOOR_S = 0.5    # half-width of the context around a hit that gives the bass floor
STEM_BASS_DECAY_MIN = -30.0    # dB/s: a note that fades faster than this is an 808 / tom, not a bass note
STEM_BASS_GLIDE_MIN = -600.0   # cents/s: a pitch falling faster than this is an 808 sweep
STEM_BASS_COMB_WIDTH = 0.03    # relative width of the protected bins around each bass harmonic
STEM_BASS_COMB_FMAX = 400.0    # Hz: harmonics of the bass note protected up to here
STEM_VOCAL_SHARE = 0.85        # share of the vocal mask that goes to Vocals; Other takes the rest (sum = mix)


def _bass_pitch_track(bass, sr):
    """Own YIN on the bass bus, resampled to sr / 10 (frame 512 = 116 ms at 44.1 kHz, hop 51),
    30-300 Hz, CMNDF threshold 0.2; frames more than 30 dB below the loud level are unpitched.
    Returns (frame times in s, f0 in Hz with 0 = no pitch)."""
    y = signal.resample_poly(np.asarray(bass, dtype=np.float64), 1, 10)
    sr2 = sr / 10.0
    N, HOP, thr = 512, 51, 0.2
    tau_min, tau_max = int(sr2 / 300.0), int(sr2 / 30.0)
    nfr = 1 + (len(y) - N) // HOP
    if nfr <= 0:
        return np.zeros(0), np.zeros(0)
    idx = np.arange(N)[None, :] + HOP * np.arange(nfr)[:, None]
    fr = y[idx]
    W = N // 2
    F = np.fft.rfft(fr, 2 * N, axis=1)
    acf = np.fft.irfft(F * np.conj(np.fft.rfft(fr[:, :W], 2 * N, axis=1)), axis=1)[:, :tau_max + 1]
    e = np.cumsum(fr ** 2, axis=1)
    e0 = e[:, W - 1]
    et = np.stack([e[:, t + W - 1] - (e[:, t - 1] if t > 0 else 0) for t in range(tau_max + 1)], axis=1)
    d = e0[:, None] + et - 2 * acf
    d[:, 0] = 0
    cm = np.cumsum(d[:, 1:], axis=1) / np.arange(1, tau_max + 1)[None, :]
    cmnd = np.ones_like(d)
    cmnd[:, 1:] = d[:, 1:] / (cm + 1e-12)
    f0 = np.zeros(nfr)
    conf = np.ones(nfr)
    for i in range(nfr):
        c = cmnd[i]
        below = np.flatnonzero(c[tau_min:] < thr)
        if below.size:
            t = tau_min + below[0]
            while t + 1 <= tau_max and c[t + 1] < c[t]:
                t += 1
        else:
            t = tau_min + int(np.argmin(c[tau_min:]))
        conf[i] = c[t]
        if 1 <= t < tau_max:
            a, b, g = c[t - 1], c[t], c[t + 1]
            den = a - 2 * b + g
            t = t + (0.5 * (a - g) / den if den > 0 else 0.0)
        f0[i] = sr2 / t
    rms = 10 * np.log10(np.mean(fr ** 2, axis=1) + 1e-12)
    ok = (conf < thr) & (rms > max(np.percentile(rms, 95) - 30.0, -60.0)) & (f0 < 0.98 * 300.0) & (f0 > 1.02 * 30.0)
    times = (np.arange(nfr) * HOP + N // 2) / sr2
    return times, np.where(ok, f0, 0.0)


def _bass_notes_only(bass, sr, tt, f0):
    """Keeps the pitch only where it behaves like a bass note, not like the pitched 808 / tom of
    the drums (which the bass bus also holds): over the current note (a run within 50 cents) the
    level of its harmonics must not fall faster than STEM_BASS_DECAY_MIN over 120 ms and the
    pitch must not slide down faster than STEM_BASS_GLIDE_MIN over 60 ms. Measured on Lex's Suno
    stems (pitched frames of this tracker): keeps 76 % of the true bass frames and 2.4 % of the
    drums' tone frames."""
    n = len(f0)
    if n < 3:
        return f0
    dt = tt[1] - tt[0]
    cents = np.where(f0 > 0, 1200 * np.log2(np.maximum(f0, 1.0)), np.nan)
    start = np.full(n, -1)
    s0 = -1
    for i in range(n):
        if f0[i] <= 0:
            s0 = -1
            continue
        if s0 < 0 or abs(cents[i] - cents[i - 1]) > 50:
            s0 = i
        start[i] = s0
    f, ts, Z = signal.stft(np.asarray(bass, dtype=np.float32), fs=sr, nperseg=4096, noverlap=4096 - 256)
    A2 = np.abs(Z) ** 2
    df = f[1] - f[0]
    col = np.clip(np.searchsorted(ts, tt), 0, A2.shape[1] - 1)
    lev = np.full(n, np.nan)
    for i in np.flatnonzero(f0 > 0):
        c = col[i]
        tot = 0.0
        for h in range(1, 6):
            k = int(round(h * f0[i] / df))
            tot += float(A2[max(0, k - 1):k + 2, c].sum())
        lev[i] = 10 * np.log10(tot + 1e-20)
    k6, k12 = max(2, int(0.06 / dt)), max(3, int(0.12 / dt))
    keep = np.zeros(n, bool)
    for i in np.flatnonzero(f0 > 0):
        a6 = max(start[i], i - k6)
        a12 = max(start[i], i - k12)
        glide = np.polyfit(tt[a6:i + 1], cents[a6:i + 1], 1)[0] if i - a6 >= 2 else np.nan
        seg = lev[a12:i + 1]
        decay = np.polyfit(tt[a12:i + 1], seg, 1)[0] if i - a12 >= 3 and np.all(np.isfinite(seg)) else np.nan
        keep[i] = (decay > STEM_BASS_DECAY_MIN) and (glide > STEM_BASS_GLIDE_MIN)
    return np.where(keep, f0, 0.0)


def _bass_comb(f, t_s, tt, f0):
    """1 on the harmonics of the bass note at each STFT frame, 0 elsewhere (Gaussian bins)."""
    F = np.interp(t_s, tt, f0, left=0, right=0)
    voiced = np.interp(t_s, tt, (f0 > 0).astype(float), left=0, right=0) > 0.5
    F = np.where(voiced, F, 0.0)
    S = np.zeros((len(f), len(t_s)), dtype=np.float32)
    for h in range(1, 16):
        fh = F * h
        ok = (fh > 0) & (fh <= STEM_BASS_COMB_FMAX)
        if not ok.any():
            continue
        sig = np.maximum(STEM_BASS_COMB_WIDTH * fh, (f[1] - f[0]) * 0.6)
        S = np.maximum(S, np.exp(-0.5 * ((f[:, None] - fh[None, :]) / sig[None, :]) ** 2) * ok[None, :])
    return S


def _kick_part_of_bass(bass, sr, onsets):
    """The kick that the low-band HPSS left in the bass bus (mono in, mono out).

    The 0.4 s harmonic median of the split takes a kick body or an 808 tail for a held
    note, so on Lex's Suno tracks two thirds of the drum energy ended in Bass.wav
    (measured against the Suno stems). Two passes, both own maths:
    1. Kick gate: in [onset - STEM_KICK_PRE_S, onset + STEM_KICK_GATE_S] every bin keeps
       only what is above the bass floor (median power in the STEM_KICK_FLOOR_S around the
       hit, outside the gate); the excess is the kick (power subtraction).
    2. What is left is split once more into hits and held notes with fine frequency
       resolution (8192 / hop 512, medians 17 frames in time and 9 bins in frequency); the
       hits are kick as well.
    Measured against Suno stems (60 s excerpts): drums -2.85 -> +3.48 dB and bass
    -2.33 -> +0.85 dB on dev (both better on 10 of 10 songs), extra 6 of 6, test 2 of 2.
    """
    from scipy.ndimage import median_filter
    bass = np.asarray(bass, dtype=np.float32)
    n_len = len(bass)
    n, hop = 4096, 256
    f, t, Z = signal.stft(bass, fs=sr, nperseg=n, noverlap=n - hop)
    A2 = np.abs(Z) ** 2
    ft = t * sr
    M = np.zeros(A2.shape, dtype=np.float32)
    for o in onsets:
        inside = (ft >= o - STEM_KICK_PRE_S * sr) & (ft <= o + STEM_KICK_GATE_S * sr)
        ctx = (np.abs(ft - (o + STEM_KICK_GATE_S * sr / 2)) <= STEM_KICK_FLOOR_S * sr) & ~inside
        if inside.sum() == 0 or ctx.sum() < 3:
            continue
        floor = np.median(A2[:, ctx], axis=1, keepdims=True)
        sub = np.clip(A2[:, inside] - floor, 0, None) / (A2[:, inside] + 1e-20)
        M[:, inside] = np.maximum(M[:, inside], sub)
    # A bass note that sounds through the hit keeps its harmonics in Bass. Only pitch that
    # behaves like a bass note counts (_bass_notes_only): the pitched 808 / tom of the drums,
    # which the bus also holds, would otherwise be protected too.
    tt_b, f0_b = _bass_pitch_track(bass, sr)
    if len(f0_b) and np.any(f0_b > 0):
        f0_b = _bass_notes_only(bass, sr, tt_b, f0_b)
        if np.any(f0_b > 0):
            M = M * (1.0 - _bass_comb(f, t, tt_b, f0_b))
    k1 = signal.istft(Z * np.sqrt(M), fs=sr, nperseg=n, noverlap=n - hop)[1]
    gate = np.zeros(n_len, dtype=np.float32)
    gate[:min(n_len, len(k1))] = k1[:n_len]
    rest = bass - gate
    n2, hop2 = 8192, 512
    _, _, Z2 = signal.stft(rest, fs=sr, nperseg=n2, noverlap=n2 - hop2)
    A = np.abs(Z2)
    H = median_filter(A, size=(1, 17))
    P = median_filter(A, size=(9, 1))
    m = P ** 2 / (P ** 2 + H ** 2 + 1e-12)
    k2 = signal.istft(Z2 * m, fs=sr, nperseg=n2, noverlap=n2 - hop2)[1]
    out = gate.copy()
    out[:min(n_len, len(k2))] += k2[:n_len]
    return out


def _move_kick_to_drums(drums_stem, bass_stem, audio, sr):
    """Takes the kick out of the bass bus and adds it to the drums.
    Kick onsets come from the Track Map detector on the whole mix; the work runs in 30 s
    blocks with 1 s of context (memory, as the split itself). Drums + Bass keep their sum."""
    mono = np.mean(audio, axis=1)
    try:
        onsets = np.asarray(_track_map_module().detect_kick_onsets(mono, sr), dtype=np.int64)
    except Exception as e:
        logger.warning("kick-to-drums skipped: kick detector unavailable (%s)", e)
        return drums_stem, bass_stem
    if onsets.size == 0:
        return drums_stem, bass_stem
    n = len(mono)
    blk, ctx = int(30 * sr), int(1 * sr)
    kick = np.zeros(n, dtype=np.float32)
    bass_mono = bass_stem[:, 0]
    for a in range(0, n, blk):
        b = min(n, a + blk)
        lo, hi = max(0, a - ctx), min(n, b + ctx)
        on = onsets[(onsets >= lo) & (onsets < hi)] - lo
        if on.size == 0:
            continue
        part = _kick_part_of_bass(bass_mono[lo:hi], sr, on)
        kick[a:b] = part[a - lo:b - lo]
    drums_stem = drums_stem + kick[:, None]
    bass_stem = bass_stem - kick[:, None]
    return drums_stem, bass_stem


def split_audio_to_stems(input_path, output_stems_dir=None, subtype='PCM_24'):
    """
    Autonomous Stem Separation:
    Decomposes single mixed stereo track into 4 distinct stems:
    - Drums.wav: percussive transients, drum punch, snare attack, and the kick body that the
      low-band separation left in the bass (kick gate + fine HPSS, _move_kick_to_drums)
    - Bass.wav: harmonic (sustained) content below 150 Hz, mono-summed; the kick stays in Drums
    - Vocals.wav: center mid-band vocal formant isolation (280 Hz - 5 kHz)
    - Other.wav: stereo synth pads, guitars, air and atmospheric ambience

    Uses high-speed SciPy STFT Harmonic-Percussive Source Separation (HPSS)
    with soft Wiener masks. Runs in seconds with zero external downloads.
    """
    from scipy.ndimage import median_filter
    audio, sr = sf.read(input_path)
    audio = ensure_stereo(audio)
    orig_len = len(audio)
    nyq = 0.5 * sr

    track_title = os.path.splitext(os.path.basename(input_path))[0]
    if output_stems_dir is None:
        output_stems_dir = os.path.join(os.path.dirname(input_path), f"{track_title}_Stems")
    os.makedirs(output_stems_dir, exist_ok=True)

    def _split_block(audio):
        orig_len = len(audio)
        # 1-3. Kick vs bass, drums vs harmonics: Harmonic-Percussive Source Separation on the
        #      FULL band (3.3, DEV note 38). The 3.2 split sent everything below 130 Hz to the
        #      bass, so the kick body ended in Bass.wav and Drums.wav had no kick: on Lex's Suno
        #      tracks (Suno stems as the ruler) drums scored SI-SDR -11.5 dB, worse than using the
        #      unseparated mix (-0.1). Here a kick is percussive at any frequency and a bass note
        #      harmonic; a 4096-sample window gives the low end the frequency resolution for it.
        #      Measured (7 tracks): drums -11.5 -> -4.4 dB, bass -3.8 -> -3.1, vocals -8.2 -> -8.4,
        #      other -3.6 -> -4.0 (note 38).
        eps = 1e-9
        hp_n, hp_hop = 4096, 1024
        f_hp, _, ZL_hp = signal.stft(audio[:, 0], fs=sr, nperseg=hp_n, noverlap=hp_n - hp_hop)
        ZR_hp = signal.stft(audio[:, 1], fs=sr, nperseg=hp_n, noverlap=hp_n - hp_hop)[2]
        Z_mid_hp = 0.5 * (ZL_hp + ZR_hp)
        mag_hp = np.abs(Z_mid_hp)
        harm_hp = median_filter(mag_hp, size=(1, 17))     # horizontal lines: notes, bass, pads
        perc_hp = median_filter(mag_hp, size=(17, 1))     # vertical lines: kick, snare, hats
        mask_p_hp = perc_hp ** 2 / (perc_hp ** 2 + harm_hp ** 2 + eps)
        mask_h_hp = 1.0 - mask_p_hp
        low_hp = (f_hp < STEM_BASS_HZ)[:, None]

        def _istft_hp(Z):
            return signal.istft(Z, fs=sr, nperseg=hp_n, noverlap=hp_n - hp_hop)[1][:orig_len]

        # Long window only where it is needed, below STEM_BASS_HZ: kick -> drums, notes -> bass.
        # Above it the 3.2 short-window path is kept unchanged (a 4096 window took consonants
        # and short syllables for hits: the vocal estimate lost 0.8-0.9 dB, note 38).
        drums_low = np.column_stack([_istft_hp(ZL_hp * mask_p_hp * low_hp), _istft_hp(ZR_hp * mask_p_hp * low_hp)])
        bass_mono = _istft_hp(Z_mid_hp * mask_h_hp * low_hp)            # True-Mono bass, as before
        bass_stem = np.column_stack([bass_mono, bass_mono])
        # The harmonic Side below STEM_BASS_HZ (bass is True-Mono) goes to Other, so no cell of
        # the mix is left out of the four stems (simplex split, 3.3.4)
        low_side = _istft_hp(0.5 * (ZL_hp - ZR_hp) * mask_h_hp * low_hp)
        low_side_stem = np.column_stack([low_side, -low_side])
        audio_hi = np.column_stack([_istft_hp(ZL_hp * (~low_hp)), _istft_hp(ZR_hp * (~low_hp))])

        # Harmonic content above the bass, on the 2048-sample grid of the vocal stage below
        nperseg = 2048
        noverlap = 1536
        f, t_stft, Zxx_L = signal.stft(audio_hi[:, 0], fs=sr, nperseg=nperseg, noverlap=noverlap)
        Zxx_R = signal.stft(audio_hi[:, 1], fs=sr, nperseg=nperseg, noverlap=noverlap)[2]
        # 3.2 short-window HPSS above the bass (2048, medians 15, power 1.8)
        harm_L = median_filter(np.abs(Zxx_L), size=(1, 15))
        harm_R = median_filter(np.abs(Zxx_R), size=(1, 15))
        perc_L = median_filter(np.abs(Zxx_L), size=(15, 1))
        perc_R = median_filter(np.abs(Zxx_R), size=(15, 1))
        mask_h_L = 1.0 - perc_L ** 1.8 / (perc_L ** 1.8 + harm_L ** 1.8 + eps)
        mask_h_R = 1.0 - perc_R ** 1.8 / (perc_R ** 1.8 + harm_R ** 1.8 + eps)
        _, drums_hi_L = signal.istft(Zxx_L * (1.0 - mask_h_L), fs=sr, nperseg=nperseg, noverlap=noverlap)
        _, drums_hi_R = signal.istft(Zxx_R * (1.0 - mask_h_R), fs=sr, nperseg=nperseg, noverlap=noverlap)
        n_d = min(len(drums_hi_L), orig_len)
        drums_stem = drums_low.copy()
        drums_stem[:n_d] += np.column_stack([drums_hi_L[:n_d], drums_hi_R[:n_d]])

        # 4. STFT-Domain Harmonic Separation (Ono HPSS + Spectral Wiener Panning Coherence)
        Z_harm_L = Zxx_L * mask_h_L
        Z_harm_R = Zxx_R * mask_h_R
        Z_mid = 0.5 * (Z_harm_L + Z_harm_R)
        Z_side = 0.5 * (Z_harm_L - Z_harm_R)

        mag_mid = np.abs(Z_mid)
        mag_side = np.abs(Z_side)

        # Inter-Channel Panning Mask & Soft Wiener Masking (per time-frequency bin)
        stereo_ratio = mag_side / (mag_mid + mag_side + 1e-7)
        panning_mask = np.clip(1.0 - 1.8 * stereo_ratio, 0.0, 1.0)
        wiener_gain = (mag_mid ** 2) / (mag_mid ** 2 + mag_side ** 2 + 1e-7)
        vocal_mask = panning_mask * np.sqrt(wiener_gain)

        # Vocal formant band weighting (250 Hz - 4200 Hz)
        freq_bins = f[:, None]
        formant_weight = np.exp(-0.5 * ((np.log2(np.maximum(20.0, freq_bins) / 1400.0)) / 1.6) ** 2)
        vocal_mask_weighted = vocal_mask * (0.30 + 0.70 * formant_weight)

        # Reconstruct Vocals. Each STFT cell of the harmonic Mid is one point on the simplex:
        # Vocals take STEM_VOCAL_SHARE * mask, Other the rest. Before 3.3.4 Vocals took the full
        # mask while Other gave up only 0.85 of it, so the stems summed to the mix plus 0.15 x
        # Vocals (and without the low Side): 23 dB below the mix on 16 tracks, 17 dB at worst.
        # Measured against Suno stems, SI-SDR of every bus is unchanged on all 16 (scale-invariant;
        # Other is the same signal); the stems now sum to the mix to float precision.
        Z_voc = Z_mid * (STEM_VOCAL_SHARE * vocal_mask_weighted)
        _, voc_L = signal.istft(Z_voc, fs=sr, nperseg=nperseg, noverlap=noverlap)
        vocals_stem = np.column_stack([voc_L[:orig_len], voc_L[:orig_len]])

        # Reconstruct Harmonics (Other)
        _, harm_L_sig = signal.istft(Z_harm_L, fs=sr, nperseg=nperseg, noverlap=noverlap)
        _, harm_R_sig = signal.istft(Z_harm_R, fs=sr, nperseg=nperseg, noverlap=noverlap)
        harm_sig = np.column_stack([harm_L_sig[:orig_len], harm_R_sig[:orig_len]])
        other_stem = harm_sig - vocals_stem

        # Pad or trim to orig_len
        def _fit(arr):
            if len(arr) < orig_len:
                pad = np.zeros((orig_len - len(arr), 2), dtype=arr.dtype)
                return np.vstack([arr, pad])
            return arr[:orig_len]

        drums_stem = _fit(drums_stem)
        bass_stem = _fit(bass_stem)
        vocals_stem = _fit(vocals_stem)
        other_stem = _fit(other_stem) + _fit(low_side_stem)
        return drums_stem, bass_stem, vocals_stem, other_stem

    # Memory: the masks are local in time (the STFT medians span < 0.5 s), so the track is
    # split in 30 s blocks with 3 s of context on each side and only each block's centre
    # is kept. A whole 3.5 min track held 7-8 GB of spectrograms at once (DEV note 43).
    # block edges on a multiple of 4096 samples keep every STFT frame (hops 1024 and 512) on
    # the same grid as a whole-track run
    blk, ctx = int(30 * sr) // 4096 * 4096, int(3 * sr) // 4096 * 4096
    outs = [np.zeros((orig_len, 2)) for _ in range(4)]
    for a in range(0, orig_len, blk):
        b = min(orig_len, a + blk)
        lo, hi = max(0, a - ctx), min(orig_len, b + ctx)
        for o, part in zip(outs, _split_block(audio[lo:hi])):
            o[a:b] = part[a - lo:b - lo]
    drums_stem, bass_stem, vocals_stem, other_stem = outs
    drums_stem, bass_stem = _move_kick_to_drums(drums_stem, bass_stem, audio, sr)

    drums_path = os.path.join(output_stems_dir, "Drums.wav")
    bass_path = os.path.join(output_stems_dir, "Bass.wav")
    vocals_path = os.path.join(output_stems_dir, "Vocals.wav")
    other_path = os.path.join(output_stems_dir, "Other.wav")

    sf.write(drums_path, drums_stem.astype(np.float32), sr, subtype=subtype)
    sf.write(bass_path, bass_stem.astype(np.float32), sr, subtype=subtype)
    sf.write(vocals_path, vocals_stem.astype(np.float32), sr, subtype=subtype)
    sf.write(other_path, other_stem.astype(np.float32), sr, subtype=subtype)
    export_verif = {
        "drums": verify_wav_export(drums_path, expected_subtype=subtype, expected_sr=sr),
        "bass": verify_wav_export(bass_path, expected_subtype=subtype, expected_sr=sr),
        "vocals": verify_wav_export(vocals_path, expected_subtype=subtype, expected_sr=sr),
        "other": verify_wav_export(other_path, expected_subtype=subtype, expected_sr=sr),
    }

    return output_stems_dir, {
        "drums": drums_path,
        "bass": bass_path,
        "vocals": vocals_path,
        "other": other_path,
        "sr": sr,
        "duration": orig_len / sr,
        "export_verification": export_verif,
    }


def split_and_master_single_file(file_path, params=None, open_folder=False):
    """
    One-Click Deep Stem Antidote:
    1. Splits single stereo file into 4 stems (Drums, Bass, Vocals, Other).
    2. Runs full stem mastering suite (Transient Punch, Sub Sync, De-Harshing, 3D M/S).
    3. Produces final master and mastering certificate.
    """
    track_title = os.path.splitext(os.path.basename(file_path))[0]
    out_stems_dir = os.path.join(os.path.dirname(file_path), f"{track_title}_Stems")

    split_dir, info = split_audio_to_stems(file_path, out_stems_dir)
    out_master, metrics = process_stems_folder(split_dir, params=params, open_folder=open_folder)

    return out_master, metrics, split_dir



def main():
    if len(sys.argv) > 1:
        target = sys.argv[1].strip().strip('"').strip("'")
    else:
        target = input("Drag & drop audio file or stems folder here (or paste path): ").strip().strip('"').strip("'")

    if not target:
        print("[ERROR] No target path provided.")
        return

    if os.path.isfile(target):
        process_single_file(target)
    elif os.path.isdir(target):
        process_stems_folder(target)
    else:
        print(f"[ERROR] Target not found: {target}")

if __name__ == "__main__":
    main()