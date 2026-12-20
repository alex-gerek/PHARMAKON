# Dev Note — DSP Math Audit Fixes (on top of 3.1 hardening, commit `19e6bf2`)

**Date:** 2026-11-09 · **Status:** uncommitted working tree, to be committed together with the metrics bench work
**Default audio output:** bit-identical to 3.1 in full-mix mode (baseline SHA-256 hashes in `test_dsp_core_audit.py` still pass)

## Summary

| # | Area | Problem | Fixed? | Changes sound? |
|---|---|---|---|---|
| 1 | LUFS meter | K-weighting not BS.1770 (-0.26 LU @ 1 kHz, -0.41 @ 2 kHz) | Yes + EBU Tech 3341 tests | No (measurement only) |
| 2 | Sub-Sync `align_sub_phase_limiter_aware` | Broken window blend: bass faded around every kick | Yes | Only `existing_guard` / fallback path |
| 3 | Local Guard `process_local_sub_sync` | Overlapping windows → click | Yes | Only kicks < 210 ms apart |
| 4 | Both Sub-Syncs | Acceptance check used wrap-around `np.roll` | Yes | Marginal |
| 5 | Track Map BPM | Integer-lag quantization + wrong hop at 44.1 kHz | Yes + test | No (map only) |
| 6 | De-harsher | Amplitude vs bandwidth ratio → constant ~5.5 dB cut | Option added, **default unchanged** | Only when enabled |
| 7 | True-Peak limiter | — (3.1 code verified correct; 2.0 was wrong) | Documented | No |
| 8 | Docs / UI | False "EBU R128 compliant at -0.3 dBTP", "Normalized to -14 LUFS", hidden +22 dB | Yes | No |
| 9 | Code comments | Wrong time constants, "equal-power", H2 claim | Yes | No |
| 10 | Stems: bass / drum `soft_clip` | Saturation at 1X → aliasing -31 / -33 dB | Yes, 4X oversampled (§13) | Yes — removes aliasing only (stems mode) |
| 11 | Resonance detection | v1 (product Auto Antidote) flags notes, misses real resonances | Detector v2 (§14) | — |
| 12 | Auto Antidote | v1 cuts notes by 8–10 dB and leaves real resonances | v2 behind flag `antidote_v2` (§15), default off | Only when enabled |
| 13 | Tape stage HF tilt | Pre-emphasis never de-emphasized → +1.3…+1.5 dB above 3.5 kHz, chain sharper | Matched de-emphasis behind flag `tape_deemphasis` (§16), default off | Only when enabled |
| 14 | Tape operating level | Distortion set by how hot the source was rendered (−30…−38 dB, guitar worst) | Peak-calibrated operating level `tape_ref_peak_dbfs` (§18), default off | Only when enabled |
| 15 | Default sound | — | **Clean Chain 3.2 is the default**; `classic_31` restores 3.1 bit-exactly (§19) | **Yes — default sound changes** |

---

## 1. LUFS meter — `remaster_engine.py::_get_k_weighting_biquads`

**Problem.** Stage 1 (high-shelf) used the RBJ "Audio EQ Cookbook" formula with f0 / gain / Q constants that belong to the bilinear `K = tan(pi*f0/fs)` formulation; stage 2 had a normalized numerator instead of ITU's `[1, -2, 1]`. Error vs ITU: -0.04 dB @ 100 Hz, -0.26 dB @ 1 kHz, -0.41 dB @ 2 kHz. EBU Tech 3341 case 1 read -23.25 LUFS (tolerance ±0.1).

**Fix.** Bilinear formulation (`Vh`, `Vb`, `K`). At 48 kHz coefficients equal the ITU-R BS.1770-4 table to ~1e-16; other sample rates (44.1 / 96 kHz) get the exact equivalent filter (the ITU table alone is 48 kHz-only).

**Effect.**
- Absolute LUFS readings ~0.25 LU higher than in ≤3.1 (e.g. Bronze Psalter -11.32 → ~-11.07).
- Match Input Loudness: orig and master use the same meter, so the old error mostly cancelled (~0.01 LU on demos); now exact.
- `baseline.json` `*_metrics.lufs_*` are old-meter snapshots, not asserted by tests; regenerate if wanted.

**Tests:** `tests/test_ebu_tech3341_compliance.py` (23): ITU coefficient table; Tech 3341 integrated cases 1–5 (incl. relative / absolute gate) at 44.1 + 48 kHz, ±0.1 LU; analytic True-Peak cases (fs/4 inter-sample sine, sines 1–18 kHz), tolerance +0.2/-0.4 dB. Old meter fails 11/23.

**True-Peak note (not a bug):** `resample_poly` sees silence outside the file, so an abrupt high-frequency start reads up to +0.4 dB at the very edge — that is real ringing of a step from silence. Steady-state accuracy ±0.05 dB. Tests use 10 ms edge fades.

## 2. `align_sub_phase_limiter_aware` — `remaster_engine.py`

**Problem.** Overlap-add divided by `max(1, weight_acc)`, so where one Tukey window covered a sample (weight < 1) the bass was multiplied by the taper → faded toward zero around **every** detected kick, even if all shifts were rejected (output ≠ input by up to 0.29, dips to -119 dB). Used by `sub_sync_mode='existing_guard'` and as exception fallback of `local_guard` / `limiter_aware`.

**Fix.** Output starts as the untouched bass; accepted shifts are crossfaded in: `y = y_prev*(1-w) + shifted*w`. Rejected events are bit-exact (diff 1.5e-8 = float32 rounding).

## 3. Local Guard — `track_map_engine.py::process_local_sub_sync`

**Problem.** Window 210 ms, kicks may be 120 ms apart. Each accepted window blended `raw*(1-w) + shifted*w`, overwriting the previous window's correction → step back to raw at the window start (click).

**Fix.** Blend onto the current output: `bass_corrected*(1-w) + shifted*w`.

**Verification (forced 2 ms shift on every kick, 130 ms spacing, steady 55 Hz bass):**

| | Max sample-to-sample step | HF residue > 2 kHz |
|---|---|---|
| Input | 0.0029 | -114 dBFS |
| Local Guard old → new | 0.271 → 0.003 | -53 → -93 dBFS |
| Limiter-aware old → new | 0.282 → 0.003 | -63 → -93 dBFS |

## 4. Sub-Sync acceptance consistency (both engines)

Acceptance metrics used `np.roll` with wrap-around while candidate scoring filled the shifted-out edge with the raw signal. Both now use the same edge fill.

## 5. Track Map BPM — `track_map_engine.py::detect_bpm_and_grid`

**Problems.** (a) Integer autocorrelation lag → 128 BPM read as 127.66 (bar grid drifts ~0.6 s over 128 bars). (b) Hop is `int(0.005*sr)` = 220 samples = 4.989 ms at 44.1 kHz, but the formula assumed exactly 5 ms.

**Fix.** Real hop duration; parabolic interpolation of the autocorrelation peak refined on the 4-beat (bar) peak; `signal.correlate` (FFT) instead of `np.correlate`. Worst error on synthetic kicks 90–170 BPM: 0.51 → 0.05 BPM.

**Test:** `tests/test_bpm_precision.py` (±0.1 BPM at 44.1 / 48 kHz). Known limitation unchanged: search range is 90–170 BPM (174 BPM DnB is out of range).

## 6. De-harsher — `remaster_engine.py::dynamic_deharsh`

**Problem.** `expected_ratio = bw / (1.35*f)` compares a bandwidth ratio with an amplitude ratio (amplitudes of broadband material scale with `sqrt(bandwidth)`), so the band is ducked ~5.5 dB even on flat white / pink noise without any resonance.

**Change.** New argument `calibrated` and param `deharsh_calibrated` (default **False** = legacy sound). Calibrated mode uses `sqrt(bw_harsh / bw_ref)` from the real band edges.

| Signal | Legacy | Calibrated |
|---|---|---|
| White noise | -5.6 dB | -0.2 dB |
| Pink noise | -5.5 dB | -0.2 dB |
| White + 5 kHz resonance | -9.5 dB | -3.9 dB |

**Why the default stays legacy (for now).** On 4 real tracks (equal-LUFS renders in `_ab_listening/deharsh/`, not for commit), the resonance band vs original is -1.0…-1.9 dB with legacy, but -0.0…**+1.3 dB** with calibrated. The rest of the chain adds HF (tape pre-emphasis +1.3 dB above ~3.5 kHz, never de-emphasized; air exciter), and the legacy "error" was compensating for it. Two errors cancelling is not a design — this will be resolved with the objective metrics bench (next step), tuning each stage to a measurable target instead of by ear.

## 7. True-Peak limiter (no code change in this round)

The 3.1 P0-2 limiter (gain computed at 4X, min-pooled to 1X, applied to original samples, local tanh guard only where needed) was verified correct. Measured on 20 s noise with ten 8 dB overs, ceiling -1.0 dBTP:

| | Reported TP | Actual TP | Change to audio away from peaks (±60 ms excluded) |
|---|---|---|---|
| 2.0 limiter (`legacy_limiter=True`) | -1.15 dBTP | -3.36 dBTP | up to -26.7 dBFS (whole-file tanh) |
| 3.1 limiter | -1.20 dBTP | -1.20 dBTP | -148 dBFS (bit-transparent) |

So 2.0 misreported True-Peak (measured before its final stage) and saturated the whole track; 3.1 fixed both.

## 8. Documentation / UI

- **EBU R128 = max -1 dBTP.** Removed claims that the default -0.3 dBTP ceiling is "EBU R128 compliant": `README.md`, `README.txt`, `PHARMAKON_3_ARCHITECTURAL_GUIDE.md`, `AI_AUDIO_RESTORATION_WORKFLOW.md`, `articles_ru/README_RU.md` (it also wrongly stated -1.0 as the default).
- Meter scope stated precisely: "Integrated loudness per ITU-R BS.1770-4, verified against EBU Tech 3341 cases 1–5". Momentary / short-term / LRA (Tech 3342) not implemented → not called an "EBU R128 meter".
- **Article 05** (EN + RU, unpublished): BS.1770 described as measurement method, R128 as -1 dBTP, Spotify/Apple "recommend" not "mandate"; section 4 rewritten for the 3.1 limiter with the table above and a code listing that produces output identical to the engine (diff = 0); project header 2.0 → 3.1. Articles 01–04 (published) untouched.
- **GUI:** certificate footer (`app.js`); LUFS card subtitle; "Normalized to -14.0 LUFS" → "Measured at …"; static "-0.30 dBFS" → live `txtTruePeak` from `true_peak_proc_db`.
- **Delta spectrum:** legend now says "+22 dB display offset" (report + GUI); metrics expose `fft_delta_display_offset_db: 22.0`.
- `dist/PHARMAKON/docs/*` still old — regenerated by the release build.

## 9. Code comments corrected

Equal-gain (not equal-power) crossfades; real envelope time constants (drum transient 0.64 / 6.4 ms; de-harsh symmetric 35 Hz zero-phase); de-harsh max reduction ~16.5 dB; tape docstring: H2/H3 per level from `baseline.json` (H3 dominates at high level, H2 below ~-15 dBFS) and the un-de-emphasized HF tilt.

## 10. Tests

- Before: 42/42 in `tests/`.
- Now: **99 passed, 1 xfailed** across `tests/` + `research/death_in_the_club`.
- 1 failure, **pre-existing** (fails on `19e6bf2` too): `test_death_in_the_club.py::test_historical_claim_worst_legacy_drop_reproduced`.
- Fragile test to be aware of: `test_public_interfaces_and_default_params_preserved` asserts `apply_tape_warmth_v2` is on **line 130** — any line added above it fails the suite.

## 11. Open items (not changed)

1. **J(τ) vs Research Note 05:** code uses `peak_ref = max(peak_sum, |drums|, |bass|)` instead of `P_sum(0)` and λ = 1.0 in acceptance (paper: 1.2). Local Guard remains safe (hard `peak_diff <= 0.02 dB`). Proposal: update Note 05 to describe the code.
2. Mono files measured as dual-mono (+3 dB vs BS.1770 mono).
3. ~~Bass / drums `soft_clip` at 1X~~ — fixed, see §13.
4. De-harsh default + tape pre-emphasis + exciter → to be tuned with the metrics bench.

## 12. Objective metrics bench (new, v1) — `bench/`

- `bench/metrics.py` (pure NumPy/SciPy): resonance prominence 2–8 kHz, 7-band tonal balance + 1/3-octave tilt, presence flux (transient harshness), approximate Zwicker/Fastl sharpness with DIN 45692 weighting (self-calibrates to 1.013 at the 1 acum reference point; **not** ISO 532-1 certified), crest / PLR / LUFS / TP / stereo; chain metrics THD 1 kHz, SMPTE IMD, aliasing (9 kHz).
- `bench/run_bench.py`: renders chain variants per track, loudness-matches all versions (attenuation only), computes metrics + deltas vs original, checks DRAFT targets, writes `bench/results/<ts>/results.json` + `report.md`.
- `tests/test_bench_metrics.py`: white/pink tilt (+3 / 0 dB/oct), sharpness reference + monotonicity, resonance detection, chain identity vs clipping.

**First baseline (6 AI tracks, 60 s excerpts, `bench/results/20261109_075708/`):**
- The chain makes every track **sharper** (+0.05…+0.09 acum) and brighter: air +1.4…+1.9 dB, brilliance +0.6…+1.6 dB. Removing the air exciter changes air by only -0.04 dB → the main HF brightener is the **tape pre-emphasis**, not the exciter.
- Chain distortion at -6 dBFS: THD -32.6 dB, **SMPTE IMD -24.2 dB (≈6 %)** — all from the tape stage.
- **Bass / drum `soft_clip` at 1X alias at -33 / -31 dB** (vocals 4X: -63 dB) → audible grit on drums; P1-2 oversampling should be extended to them.
- PLR drops 0.3–1.7 dB, stays ≥ 8.9 dB; stereo side +0.5…+1.2 dB (intended widening).
- **Resonance metric v1 is not discriminative:** its strongest "resonances" are musical notes (2093 Hz = C7, 1661 Hz = G#6) — a 60 s average spectrum cannot tell a sustained note from an AI artifact. Same blind spot exists in the product's `detect_harsh_resonances` (Auto Antidote can notch a note). v2 needs time-resolved persistence + harmonic-structure tests.
- Reference corpus of human-made masters still missing (needed to define target tonal balance / sharpness).

Tests now: **103 passed, 1 xfailed**, 1 pre-existing failure (see §10).

## 13. Bass / drum saturation oversampled — `remaster_engine.py`

**Problem.** In stems mode the bass stage (`soft_clip(bass*1.05, 0.98)`) and the end of `enhance_drum_transients` (`soft_clip(drums, 0.98)`) ran `tanh` at 1X. `tanh` produces odd harmonics without bound; at 1X everything above Nyquist folds back as inharmonic aliasing ("digital grit"). P1-2 fixed this for vocals only.

**Fix.** New `soft_clip_oversampled(x, sr, threshold, oversample=4)` (placed after `saturate_vocal_oversampled`, so `apply_tape_warmth_v2` stays on line 130). Used for bass and drum stages. Note: the drum clip only runs when `drum_punch > 1.01` (presets suno / udio / club); the default `drum_punch = 1.0` returns the drums unprocessed.

**Measured (test tones):**

| Stage | Level | Aliasing 1X → 4X | THD | SMPTE IMD |
|---|---|---|---|---|
| Bass (×1.05) | -6 dBFS | -33.0 → **-63.2 dB** | -33.0 → -33.0 | -24.0 → -24.0 |
| Bass (×1.05) | -1 dBFS | -24.1 → **-54.4 dB** | unchanged | unchanged |
| Drums (×1.2) | -6 dBFS | -30.8 → **-61.0 dB** | -30.8 → -30.8 | -21.8 → -21.8 |
| Drums (×1.2) | -1 dBFS | -22.3 → **-52.5 dB** | unchanged | unchanged |

Small-signal response identical within ±0.03 dB up to 20 kHz. Saturation character (in-band harmonics, IMD) unchanged — only the aliased component is removed.

**On real drum stems** (punch 1.35): the removed component is -54…-56 dB re drum RMS, 56–98 % of it above 10 kHz — a real but modest improvement on typical material; it matters most on hot stems and the club preset.

**Tests:** `tests/test_oversampled_softclip.py` (aliasing ≤ -55 dB and ≥ 25 dB better than 1X; THD/IMD unchanged ±0.3 dB; flat small-signal response; 1-D input). Bench: `bench/results/20261109_090541/` — every nonlinear stage now aliases at ≤ -58.9 dB (full chain -58.9 dB with the air exciter, -61.0 dB without).

Full-mix mode does not use these stages: its audio and SHA-256 hashes are unchanged. Tests: **106 passed, 1 xfailed**, 1 pre-existing failure.

## 14. Resonance detector v2 — `remaster_engine.detect_resonances_v2` (wrapper `bench/resonance_v2.py`)

**Problem with v1** (`remaster_engine.detect_harsh_resonances`, used by Auto Antidote in `pharmakon1` mode): it takes the strongest narrow peak of one long-term spectrum in 3.2–7.8 kHz. A sustained note is such a peak, so v1 targets notes and misses real resonances.

**v2 principle.** A note partial is a spectral *line* (1–3 FFT bins); resonant colouring is a *bump of the envelope* (width ≈ f/Q, lifts noise, cymbals, breath and partials alike). Per 2 s segment (hop 1 s): Welch 8192 → remove lines with a ~200 Hz running median → envelope on a 1/96-octave grid → bump = envelope − 1-octave running median → bumps ≥ 1.5 dB and ≥ 1/24 octave wide in 2–9 kHz → persistence across segments ≥ 0.6, median height ≥ 2 dB. Outputs frequency, height, width → Q estimate, persistence.

**Ground-truth validation — `bench/validate_resonance.py`, results `bench/results/resonance_validation.json`:**
- Clean synthetic music (chords with 40 harmonics, melody up to C7, bass, hi-hats, noise floor) → any detection is a false positive.
- Same + injected peaking-EQ resonance (f 2.5–8 kHz, gain 3/4/6/9 dB, Q 5/10/20) → hit if detected within ±3 %.
- 5 real tracks + injected resonance (2 per gain/Q) → hit only if new vs the original.

| | v1 | v2 |
|---|---|---|
| False positives, clean synthetic | **12/12** | **0/12** |
| Synthetic recall 3 / 4 / 6 / 9 dB | 0 / 2 / 4 / 3 of 36 | 16 / 28 / 32 / 35 of 36 |
| Real-track recall 3 / 4 / 6 / 9 dB | 0 / 1 / 0 / 1 of 30 | 10 / 14 / 22 / 24 of 30 |
| Frequency error (median / max) | — | 0.52 % / 2.15 % |
| Q estimate / true Q (median) | — | 1.06 (±50 %; very narrow Q is underestimated) |

Weak spot: wide resonances (Q ≈ 5) on real tracks (≈ 40 % recall even at 9 dB) — the 1-octave baseline absorbs part of a wide bump.

**Bench with v2** (`bench/results/20261109_092922/`): 4 of 6 AI tracks show persistent colouring at **~2.05 kHz** (both Bronze Psalter versions, +4.0…+4.3 dB) or **~2.43 kHz** (Il Fuoco del Cuore +6.4 dB, Miami Summer +4.0 dB). The current chain does **not** reduce them (Δ −0.2…+1.0 dB): they lie below the 3.2 kHz lower limit of the product's detector, and v1 locks onto notes anyway. The same ~2.43 kHz in two different songs is a candidate generator signature — needs more tracks to confirm.

**Tests:** `tests/test_resonance_v2.py` (no detection on clean music with high notes; injected 6 dB / Q 10 at 5 kHz found with Q in 5–20; documents that v1 misses it). Bench target `res_v2_max_db ≤ 3 dB` replaces the v1 resonance target.

**Next:** Auto Antidote on v2 behind a flag (search 1.5–9 kHz, freq + Q from v2, de-harsh band from Q), then bench: `res_v2_max_db` must drop with no sharpness / dullness penalty.

## 15. Auto Antidote v2 in the full-mix chain — flag `antidote_v2` (default **False**)

**Where the code lives.** `detect_resonances_v2` and `apply_resonance_correction` are inside `remaster_engine.py` (block "2b. AUTO ANTIDOTE v2"), not a separate module: `auto_updater.py` live-patches only `remaster_engine.py` / `track_map_engine.py`, so a new module would break patched old bundles. `bench/resonance_v2.py` re-exports the engine function → bench and product measure with identical code. `apply_tape_warmth_v2` is still on line 130.

**Chain (`process_audio_array`, `mode == 'pharmakon1'` and `antidote_v2=True`):**
1. `detect_resonances_v2(audio)` on the input (2–9 kHz, persistent envelope bumps); v1 detection is skipped.
2. After the mono crossover, on the high band only: `apply_resonance_correction` — up to 3 zero-phase peaking cuts, cut = `antidote_v2_depth` (1.0) × measured height, capped at `antidote_v2_max_cut_db` (8 dB), Q = measured Q clipped to 2…16. Zero-phase via `sosfiltfilt` with half the gain per pass (total cut = target; verified: −6.00 dB ± 0.1 at f0, impulse not delayed).
3. The dynamic de-harsher keeps its preset frequency (transient harshness), legacy or calibrated per `deharsh_calibrated`.
4. Metrics: `antidote_version`, `antidote_v2_resonances`, `antidote_v2_corrections`.
Stems mode is not wired yet (needs a decision which stem gets the correction).

**Ground truth — `bench/validate_antidote.py` → `bench/results/antidote_validation.json`** (6 synthetic songs × 3 injected resonances, Q 10; residual = band level of chain(injected) − chain(clean)):

| Injected | Residual after v1 (default) | Residual after v2 (median / worst) |
|---|---|---|
| 4 dB | 3.79 dB | 1.32 / 2.97 dB |
| 6 dB | 6.14 dB | 1.17 / 1.51 dB |
| 9 dB | 8.77 dB | 1.24 / 1.60 dB |

**On clean music v1 cuts a note by 8.2–10.3 dB** (6/6 songs): it retargets the de-harsher onto the strongest note. v2 makes no correction on clean music (asserted).
The ~1.2 dB systematic residual: the detector's envelope smoothing underestimates the true bump height (~70–85 % of it). A depth > 1 could compensate but would over-cut wide bumps; left at 1.0 deliberately.

**Bench on 6 AI tracks — `bench/results/20261109_094647/`:**

| Variant | `res_v2_max_db ≤ 3` | Presence 2–5 kHz Δ | Brilliance 5–10 kHz Δ | Sharpness Δ |
|---|---|---|---|---|
| P31_DEFAULT (v1) | 2/6 | −0.1…+1.1 dB | +0.6…+1.3 dB | +0.05…+0.07 |
| ANTIDOTE_V2 | 6/6 | −0.9…+0.6 dB | +0.8…+1.2 dB | +0.05…+0.07 |
| ANTIDOTE_V2 + calibrated de-harsh | **6/6, 5 of 6 at 0 dB** | −0.5…+1.0 dB | +1.1…+1.6 dB | +0.06…+0.09 |

- The persistent 2.0–2.4 kHz colouring is removed (Il Fuoco del Cuore 6.4 → 0 dB, Bronze Psalter 4.3 → 0 dB, Miami Summer 4.0 → 0 dB with calibrated de-harsh).
- With the **legacy** de-harsher, new bumps appear after processing at 6.6–7.9 kHz that were not in the originals: its constant ~5.5 dB cut at 5 kHz plus the tape HF shelf make the region above look like a resonance. With the calibrated de-harsher they are gone → ANTIDOTE_V2 + calibrated is the first configuration where no stage creates colouring for another to fight.
- **Sharpness still rises on every variant** and brilliance/air stay +1.1…+1.9 dB: the remaining brightener is the tape pre-emphasis (§12). That is the next target.

**Tests:** `tests/test_antidote_v2.py` (injected 6 dB resonance: v1 residual > 4 dB, v2 < 2.5 dB and corrected within ±3 %; clean music → no correction; correction filter: exact −6 dB, zero phase). Totals: see §10 / final run.

## 16. Tape stage matched de-emphasis — flag `tape_deemphasis` (default **False**)

**Problem.** `apply_tape_warmth_v2` adds `0.2 × HP1(3.5 kHz)` before the saturator and never removes it: small-signal response +0.74 dB @ 3.5 kHz, +1.34 @ 10 kHz, +1.46 @ 19 kHz. The bench identified it as the main reason the chain makes every track sharper (air +1.8 dB; removing the air exciter changed air by only 0.04 dB).

**Fix.** New argument `deemphasis` (signature still starts on line 130). After decimation the exact inverse filter is applied: with HP = (b0 + b1 z⁻¹)/(1 + a1 z⁻¹), H = 1 + 0.2·HP and 1/H = (1 + a1 z⁻¹)/((1 + 0.2 b0) + (a1 + 0.2 b1) z⁻¹). H is minimum-phase, so the inverse is stable and cancels magnitude and phase. HF still drives the saturator harder (tape-style), but the linear response is flat. `process_audio_array` passes `params['tape_deemphasis']`.

**Verified:** small-signal response −0.11…−0.13 dB from 1 kHz to 19 kHz (flat within ±0.03 dB; constant −0.13 dB is the stage's own small-signal gain); H2/H3 change ≤ 0.6 dB at 0 / −6 / −18 dBFS; THD 1 kHz −32.6 → −33.2 dB; aliasing unchanged (−61 dB). SMPTE IMD stays −24.2 dB — it comes from the drive itself, not from the tilt (open item).

**Bench (6 AI tracks, `bench/results/20261109_deemph/`), median Δ vs original [range]:**

| Metric | P31_DEFAULT | V2 + cal. de-harsh | **V2 + cal. de-harsh + de-emphasis** | V2 + legacy de-harsh + de-emphasis |
|---|---|---|---|---|
| `res_v2_max_db` (absolute) | 4.06 [0…6.53] | 0 [0…2.27] | **0 [0…2.19]** | 0 [0…2.78] |
| Sharpness (acum) | +0.06 | +0.07 | **+0.01 [−0.01…+0.01]** | −0.01 |
| Presence 2–5 kHz | +0.80 | +0.14 | **−0.55** | −0.74 |
| Brilliance 5–10 kHz | +1.02 | +1.43 | **+0.20** | −0.30 |
| Air 10–20 kHz | +1.83 | +1.83 | **+0.34** (air exciter, intended) | +0.35 |
| Tilt (dB/oct) | +0.12 | −0.04 | −0.15 | −0.15 |
| Presence flux | −0.10 | −0.02 | +0.12 | +0.08 |
| PLR (absolute) | 9.40 | 9.48 | 9.50 | 9.58 |

Pass rate on DRAFT targets: V2 + cal. + de-emphasis passes resonance, presence, brilliance, tilt, PLR on 6/6; sharpness 1/6 (median +0.01 acum vs the strict "≤ 0" rule) and presence flux 2/6 (+0.12 dB median). The legacy-de-harsh variant passes sharpness 6/6 only because the legacy ~5.5 dB fixed cut at 5 kHz acts as a hidden presence/brilliance EQ.

**Decision needed (owner):** default chain. Proposed: `antidote_v2 + deharsh_calibrated + tape_deemphasis` — every stage mathematically correct, no stage creating colouring another one fights, sharpness neutral instead of +0.06. If a net "softer than original" result is wanted, it should be an explicit, documented tilt / presence parameter measured by the bench, not the legacy de-harsh bug. Targets "≤ 0" for sharpness and presence flux need a tolerance agreed against measurement repeatability.

**Tests:** `tests/test_tape_deemphasis.py` (flat response with flag within 0.1 dB, legacy tilt > 1 dB documented, H2/H3 within 1 dB).

## 17. Auto Antidote v2 is local in time — `antidote_v2_local` (default **True** inside v2)

**Why.** Processing should act only where a defect is present. The v2 detector already knows, per 2 s segment (hop 1 s), whether each resonance is present (`_presence`), so a static whole-track cut also attenuated healthy audio in segments without the resonance.

**How.** `detect_resonances_v2` now also returns `_seg_starts`, `_seg_n` and, per resonance, `_presence` (private keys, stripped from report metrics). `apply_resonance_correction(..., timeline=...)` computes the zero-phase cut `cut(x)` and blends `y = x + w(t)·(cut(x) − x)`, where `w = 1` in segments with the resonance, 0 elsewhere, 0.5 s raised-cosine transitions. Because `cut(x)` is zero-phase, the blend is a smooth time-varying cut depth (no comb filtering); where `w = 0` the audio is untouched. Each correction reports `time_coverage`. `antidote_v2_local=False` restores the static whole-track cut.

**Ground truth (6 dB / Q 10 resonance at 5.2 kHz injected into part of a synthetic song):**

| Resonance present in | Residual where present (local / global) | Clean part of the song (local / global) | Coverage |
|---|---|---|---|
| 70 % of song | +1.15 / +1.15 dB | **−0.08** / −1.25 dB | 0.87 |
| 100 % of song | +1.29 / +1.11 dB | — | 0.96 |
| 50 % of song | not detected | untouched | — |

**Known limitation.** Detection still requires persistence ≥ 0.6 over the whole track, so a resonance present in < 60 % of it (e.g. only in the chorus) is not detected. Regional detection (e.g. ≥ N consecutive segments) is the next improvement and must be re-validated for false positives on clean music (currently 0/12).

**Tests:** `tests/test_antidote_v2.py::test_local_correction_only_where_resonance_present` (coverage 0.5–0.95; clean region within ±0.5 dB locally vs < −1 dB globally; resonance region residual < 2.5 dB). The correction-filter test now also checks `time_coverage`.

## 18. Tape stage calibrated operating level — `tape_ref_peak_dbfs` (default **None** = legacy)

**Problem (measured on 8 real tracks).** The tape stage's nonlinear residual on music (= tape(x) − its linear small-signal response, i.e. intermodulation + harmonics; measured with `tape(εx)/ε` as the linear reference) is −30…−38 dB (1.3–3 %) and is set by the source level, not by any PHARMAKON setting: each −6 dB of input → ≈ −10 dB residual. The worst case is the acoustic guitar track (Neon waltz, peak 0.1 dBFS: −30 dB, 3 %) — exactly the material where dirt is most audible.

**First attempt rejected by measurement.** Aligning the mix to a reference *loudness* before the saturator (`tape_ref_lufs`, kept as an option) widened the track-to-track spread of distortion from 7.8 to ~11 dB: the saturator reacts to instantaneous amplitude, and high-crest material gets its peaks pushed further into saturation.

**Fix.** Align a robust *peak* — the 99.9th percentile of `max(|L|,|R|)` — to `tape_ref_peak_dbfs` before the saturator and restore the gain after it (like aligning a tape machine to 0 VU). Gain clipped to −24…+12 dB. With the parameter absent the stage is bit-identical to before (asserted).

**Sweep (8 tracks, `bench/results/tape_ref_peak_sweep.json`; LUFS sweep: `tape_ref_sweep.json`):**

| Reference peak | Residual median [range] | Track-to-track spread | PLR median |
|---|---|---|---|
| none (current) | −35.5 [−37.8…−30.0] dB | 7.8 dB | 9.67 |
| −3 dBFS | −28.8 dB | 1.3 dB | 8.67 |
| −6 dBFS | −34.0 dB | 1.5 dB | 9.43 |
| −9 dBFS | −39.2 dB | 1.6 dB | 9.89 |
| **−12 dBFS** | **−44.2 [−44.5…−43.1] dB** | **1.4 dB** | **10.16** |

At −12 dBFS **every** track has less distortion than the best track today (worst −43.1 vs best −37.8 dB) **and** more dynamics (PLR higher on 8/8) — strict improvement on both defects (Pareto). The amount of saturation is now controlled by `tape_drive`, not by the source.

**Full bench (`bench/results/20261109_tape_pk12/`), V2_CAL_DEEMPH vs + `tape_ref_peak_dbfs=-12`:** chain THD −33.2 → −43.2 dB, SMPTE IMD −24.2 → −33.3 dB, aliasing −59.4 → −66.8 dB, PLR median 9.52 → 10.37, crest 11.19 → 12.80 dB; resonances, sharpness (+0.01), presence/brilliance/air unchanged (air +0.34 → +0.24 dB).

**Tests:** `tests/test_tape_calibration.py` (uncalibrated: +9 dB input → > 8 dB more distortion; calibrated: < 0.5 dB difference; parameter off → bit-identical; on → output level restored within 1 dB).

**Proposed default chain (owner decision):** `antidote_v2`, `deharsh_calibrated`, `tape_deemphasis`, `tape_ref_peak_dbfs = -12`.

## 19. Clean Chain 3.2 is the default sound; Classic 3.1 switch

**Owner decision (2026-11-09):** enable the new chain by default and keep a switch back to the previous sound.

**Engine.** `resolve_sound_profile(params)` (placed before `resolve_sub_sync_config`, so `apply_tape_warmth_v2` is still on line 130) returns `('Clean Chain 3.2', CLEAN_CHAIN_DEFAULTS)` or, with `classic_31: True`, `('Classic 3.1', CLASSIC_31_DEFAULTS)`:

| Setting | Clean Chain 3.2 | Classic 3.1 |
|---|---|---|
| `antidote_v2` / `antidote_v2_local` | True / True | False |
| `deharsh_calibrated` | True | False |
| `tape_deemphasis` | True | False |
| `tape_ref_peak_dbfs` | −12.0 | None |

Any parameter given explicitly overrides the profile. `process_audio_array` and the stems vocal de-harsher read the profile instead of raw `params.get(...)`. Metrics: `sound_profile`, `sound_profile_settings` (full mix), `sound_profile` (stems). Presets (`suno`, `udio`, `club`, `audiophile`) get the Clean Chain too unless `classic_31` is set.

**GUI.** New strip under "Match Input Loudness": `SOUND PROFILE // CLEAN CHAIN` with `CLEAN 3.2` / `CLASSIC 3.1` buttons (`setClassicSound`, state `classicSound`), sent as `classic_31` with both processing requests. Server passes params through unchanged. Checked in a browser: toggle switches state, badge, LED and description; no console errors.

**Tests.** The Stage-1 SHA-256 regression tests (`test_dsp_bit_identical_regression`, `test_diagnostic_logging_emits_telemetry_without_changing_audio`) now run with `classic_31: True`: they guarantee that **Classic 3.1 is bit-identical to the 3.1 baseline** — the hashes in `baseline.json` are unchanged. New: `test_sound_profile_defaults_and_override`, `test_default_equals_explicit_clean_chain`. Tests that compared against "the default = v1" now ask for `classic_31` explicitly. Bench variants: `CLASSIC_31` vs `CLEAN_32_DEFAULT`.

**Docs.** README (EN) and `articles_ru/README_RU.md` have a new section "Clean Chain — the default sound profile": goal (no fatigue from measurable defects, taste kept), the defects-vs-taste rule (Pareto), measured comparison on 14 AI tracks, the Classic switch. Wording deliberately makes no medical claims.

**Not done (release process, owner decision):** `VERSION.json`, the README title ("PHARMAKON 3.0"), auto-updater release metadata and the portable build still say 3.0/3.1; the profile is labelled "3.2". Bumping the version and building/publishing a release is a separate step.

## 20. Antidote v2 runs in both workflow modes

In 3.1 the automatic resonance detection ran only in `pharmakon1` (Auto Antidote), because in `pharmakon2` (Studio Pro Rack) the user sets the de-harsh frequency manually. Antidote v2 is not a tonal control but a defect remover (persistent resonant colouring, applied only where present, never on notes), so it now runs in **both** modes whenever the profile enables it. The manual de-harsh knobs in Pro Rack keep working on top of it. Classic 3.1 is unchanged: no automatic detection in `pharmakon2`, v1 detection in `pharmakon1`.

GUI note: in `pharmakon1` the whole Pro Rack section (including the Sound Profile and Match Input Loudness strips) is hidden; the request still carries `classic_31: false`, so the Auto mode always uses the full Clean Chain.

Test: `tests/test_antidote_v2.py::test_antidote_v2_runs_in_both_workflow_modes`.

## 21. Measured Spectral Diagnosis — console panels and Mastering Certificate show only measured facts

**Problem.** The console's "SOURCE DEFECT DIAGNOSIS" panel was static HTML (clipping at 0.00 dBFS, 5 kHz resonance, sub-bass phase cancellation, infrasonic mud — shown for every track). The treatment panel mixed the Antidote v2 frequency with an unrelated de-harsh band number. HUD tags ("CLIPPING RISK: HIGH", "TRUE-PEAK: -0.3 dBFS"), evaluative captions ("Healthy Punch", "Mono Lock", "Warm Density Boost") and invented fallback numbers (PLR 11.2, crest 10.8/12.0, correlation +0.84/+0.99, 5000 Hz) appeared in the console, the in-app certificate modal, the PNG export and the HTML certificate. The HTML certificate always printed "VERIFIED STREAMING COMPLIANT • ZERO INTER-SAMPLE PEAKS". The modal also added a second hidden +22 dB to parts of the delta curve.

**Fix.** `build_spectral_diagnosis(orig, proc, sr, metrics, params, extra)` (engine, after `calc_audio_metrics`) is the single source of truth, stored as `metrics['diagnosis']` for full-mix and stems modes:
- **Source (measured on the original):** true-peak + clipped plateaus (≥ 3 consecutive full-scale samples); persistent resonances (detector v2: frequency, height, share of track); low-band L/R correlation; energy below the sub cutoff; dynamics (info).
- **Treatment (before → after):** true-peak vs ceiling; loudness; Antidote v2 corrections (frequency, cut, Q, time coverage) **plus the strongest resonance remaining after processing**; de-harsh band change relative to overall level (signed); low-end correlation; infrasonic energy after; tape operating-level gain; tonal balance per band relative to overall level; dynamics.
- **Seal:** only statements true for this file (ceiling held/exceeded with the measured value; −1 dBTP streaming recommendation met or not; meter verification).
- Status per line: issue / warn / ok / info, with thresholds as named constants (`DIAG_*`) and their rationale in the code.

Console (`renderDiagnosis`, HUD tags), in-app certificate modal (new diagnosis block, Antidote v2 tile), PNG export tiles and the HTML certificate (diagnosis block, Antidote v2 tile, band summary relative to overall level, real export format, measured seal) all render from it. No invented fallbacks: missing values show "—".

**Tests:** `tests/test_spectral_diagnosis.py` — clean music → no resonance / clipping reported, "no correction needed"; injected resonance → reported at its frequency, corrected, nothing ≥ 3 dB remains; hard-clipped source → "clipped"; anti-phase low end → issue, and after processing the honest status (anti-phase content above the 120 Hz crossover stays stereo → warn, not ok); certificate contains none of the canned phrases and does contain the measured true-peak. Browser check: real Bronze Psalter diagnosis renders in the console lists and HUD with no console errors.

## 22. Metric tiles: removed from the main page, kept in the Mastering Report

The main console page duplicated the measured diagnosis with 8 metric tiles and a "4-band master profile" row that used different definitions (absolute band change incl. the overall level change vs relative in the diagnosis; de-harsh number at ~5 kHz shown next to the Antidote v2 frequency). The main page now shows only the diagnosis under the oscilloscopes (JS updates of the old tile ids are null-guarded).

The Mastering Report keeps compact tiles, made consistent with the diagnosis:
- "4X TRUE-PEAK CEILING … dBFS" → "4X TRUE-PEAK (MEASURED) … dBTP", raw value in dBTP (HTML certificate, in-app modal, PNG card).
- Band row → "BAND BALANCE (VS OVERALL LEVEL)": sub 20-120, body 120-2k, presence 2-5k, brilliance 5-10k, air 10-20k — the same numbers as the diagnosis (`tonal_balance_rel_db`).
- Stereo width caption → "Side level of highs vs raw (measured)"; "24-bit Lossless WAV" → actual container info.
Browser check: modal opens without errors; no canned captions remain.

## 23. Mastering Report usability: button state, full PNG certificate, band row

- **Button looked unresponsive.** After a page reload (or while a track is processing, ~9 s) `openMasteringReportModal()` had no result to show and only wrote a status line at the top of the page, so clicks looked lost. Measured in a browser: with a result the modal opens in 1–4 ms on every click and nothing covers the button. Fix: `setReportButtonState('none' | 'busy' | 'ready')` — dimmed/dashed and labelled "process a track first" / "REPORT: PROCESSING…" until a result exists, a nudge animation on click, normal once ready.
- **PNG card was the 2.0 design:** "PHARMAKON 2.0 PRO", fixed serial "PH-2026-CERT", fixed seal "VERIFIED STREAMING COMPLIANT • ZERO INTER-SAMPLE PEAKS (-0.3 dBFS)", six tiles only with truncated text. Now a full measured certificate (1400 px wide, height fits content): 3.2 header, serial derived from track + date with local timestamp, tiles in 2 × 3 with wrapped captions, the measured diagnosis in two columns, band balance relative to overall level, spectrum, and the seal lines from `diagnosis.seal`. Verified by rendering the real Bronze Psalter result to a PNG.
- **Modal band row overlapped** ("-0.4BRILLIANCE"): flex-wrap with gaps, title on its own line; verified no overlaps.
- Incident note: one patch script truncated `app.js` (file opened for writing before an encoding error); restored from the last commit, nothing lost. Patch scripts now encode before writing.

## 24. Main page shows one-line summaries; PNG certificate includes the Track Intelligence Map; honest kick-bass correlation

- **Main page:** the full diagnosis lists moved to the Mastering Report. Under each oscilloscope there is now one clickable line (`diagSourceSummary`: number of defects/warnings and their names; `diagTreatSummary`: profile, output true-peak, Antidote v2 result) that opens the report.
- **PNG certificate:** adds the Track Intelligence Map (proportional sections bar + one card per section: crest, peak/RMS, kicks/phase, kick-bass correlation, policy verdict), between the diagnosis and the band balance; canvas height grows with the number of sections. Verified on a 12-section render (Il Fuoco del Cuore).
- **Kick-bass "SUB-CORRELATION" was a constant 1.00 for every full-mix track:** without stems `build_provisional_track_map` used the same signal for "drums" and "bass" and correlated it with itself. Now it is `None` unless separate drum and bass signals are given (stems mode: real values, e.g. 0.26 / 0.27 on Bronze Psalter stems). Console modal, inspector, PNG and HTML certificate show "— (stems only)". Tests: `tests/test_track_map_honesty.py`.

## 25. Track Map tempo v2: multi-band onsets + metrical octave decision (ground-truth validated)

- **Problem (measured):** `detect_bpm_and_grid` looked only at the sub band (< 120 Hz) and searched 90–170 BPM. On 22 synthetic tracks with known tempo (`bench/validate_tempo.py`: four-on-floor, half-time, hip-hop, trap, DnB, 3/4, kick-less ballad, rock 8ths) it scored **acc1 32 % / acc2 36 %**. Errors were not only octaves but 4:3 / 3:2 ones (hip-hop 88 → 117, DnB 174 → 117, rock 110 → 165). The bass line drove the estimate (real example: "Oblomki" 100.5 BPM; its drums in three bands agree on 150/75).
- **Fix (`detect_tempo`):** log-spectral flux in 4 bands (kick / body / snare / hats), comb over beat multiples to find the tempo family, then the octave: climb from the slowest level until the off-beats stop carrying kick/body/snare hits (off-beat/beat ratio < 0.6 in every band; hats excluded). Period refined over 16 beat multiples (±0.1 BPM test still passes). Range 50–210 BPM.
- **Result:** acc1 **86 %**, acc2 **100 %**, and every octave miss is shown as the alternative tempo (`tempo_alt_bpm`, UI: "70.0 BPM (or 140.0)"). Remaining misses are half-time styles (trap / half-time at 140 read as 70), where people also count either. Held-out run (32 random tempos): acc1 75 %, acc2 100 %.
- **Grid:** a reading below 80 BPM uses the doubled tempo for the phrase grid (same grid lines, finer). The displayed tempo stays the measured one.
- **Real tracks** (no labels, consistency only): Stromae "Alors On Danse" 119.99 (known 120); the club tracks agree with 3.1 (134.0 / 131.1 / 150.1).
- New fields in the map: `tempo_alt_bpm`, `tempo_octave_confident`, `tempo_pulse_clarity`. Test: `tests/test_tempo_ground_truth.py`.

## 26. Updater: live-patched 3.0 clients no longer get HTTP 500 on "Check update"

3.0.x frozen builds keep their own `auto_updater` (it is not a patch file) and load the 3.2 `server.py` from `_live_patches`. The 3.2 server called `check_online_updates` / `install_verified_update`, which 3.0 does not have, so the button returned 500. Verified on a copy of the 3.0.0 build: it auto-updated to 3.2 from master and processed a track correctly; only the manual check failed. Now it falls back to the cached status, and install asks for the full 3.2 download. **Note:** the 3.0 updater applies patches without a signature check; only the full 3.2 build closes that. `gui/server.py` changed, so VERSION.json patch hashes and the signature must be re-done at release.

### 25b. Meter conflict (4-division vs 3-division of the same bar)

- **Real case:** "Move! Move! Move!" (user's track). The 3.2.0 detector read **187 BPM**, and the first tempo v2 read **140**. Kick, body and snare bands put the beat at **93.75**. The bar (2.56 s) splits into 4 (94) or 3/6 (70/140), and triplet hats and shakers fed the summed signal toward 70/140.
- **Fix:** the beat family comes from the summed signal (hats excluded). Each drum band (kick / body / snare) then scores the competing families by plain beat-lag autocorrelation, normalised per band. A rival family overrides only when ≥ 2 drum bands pick it and it scores higher. A rival that is an integer grouping of the beat (a 3/4 bar, a half-note) never overrides. A close rival (≥ 85 % of the score) is shown as the alternative tempo. "Move" → **93.4 BPM (or 70)**.
- **Benchmark:** a triplet-shuffle style was added (3 tempos). Main set: acc1 **88 %**, acc2 **100 %**, shown **100 %** (n = 25). Held-out (36 random tempos): acc1 72 %, acc2 94 %, shown 97 %. Known miss: a shuffle at 88.3 reads as 132.5 with alt 106. Not tuned further, to avoid fitting the synthetic set.

## 27. Track Map sections v2: downbeat grid, measured boundaries, measured labels

- **Problem (measured):** sections came from a fixed 8/16-bar grid counted from t = 0, and the labels came from the section's position ("the 2nd section is a DROP"). On a ground-truth set (`bench/validate_sections.py`: 4 EDM and 3 song arrangements, some with a pickup before the first downbeat), 3.1 scored boundary F **0.22** (±0.5 s), 0.43 (±1 bar) and **27 %** correct labels. Held-out random arrangements: 0.29 / 24 %. Any pickup shifted every boundary.
- **Fix (`detect_sections`):**
  1. Bar grid anchored to the music: beat phase from the drum onsets; downbeat = the beat where spectral change and low-end onsets concentrate.
  2. Per-bar features: 5 band levels, 4 onset densities, chroma.
  3. Boundary novelty = max(Foote checkerboard on the bar self-similarity matrix, 4-bar block-mean change), peaks with prominence ≥ 0.12 (middle of a flat 0.08–0.12 plateau), ≥ 4 bars apart.
  4. Absolute gate: a band changes ≥ 1.5 dB, or onset density ≥ 25 %, or 4-bar chroma cosine < 0.9. Without it a static track gets noise boundaries.
  5. Breakdown edges measured directly: ≥ 4 bars with the 20–100 Hz level 8 dB below the track median.
- **Labels from measurements:**
  - *Energy vocabulary* (four-on-the-floor ratio ≥ 0.65). It uses the low end vs the time-weighted median, sustained bass between kicks (20th-percentile sub level), level vs the loudest section, and level rise. The roles are INTRO / GROOVE / BREAKDOWN / BUILDUP / DROP / OUTRO.
  - *Song vocabulary.* Repetition clusters need the same chroma (cos ≥ 0.97) and the same band levels (≤ 2.5 dB RMS). A pre-chorus is a cluster sandwiched verse → P → chorus. The chorus is the end of the repeated chain.
  - If no repeated chorus is measured, the map falls back to energy roles and says so (`structure_note`); it does not guess verse/chorus. The generic "SECTION" label is gone.
- **Result:** main set boundary F **0.97** (±0.5 s), 0.99 (±1 bar), labels **99 %**. Held-out (20 random arrangements, never used for tuning): **0.91** / 0.94 / **92 %**.
  - Known limits: a 4-bar pre-chorus right after a 16-bar verse can merge into it. Song-mode thresholds were tuned on synthetic songs only. On real songs, chroma similarity of true repeats is ~0.9, so repetition is often not found; the map then falls back to energy roles. Real hand-labelled songs are needed before relaxing it, because relaxing it on synthetic data dropped labels to 72 %.
- **Edge behaviour (measured, kept as is):**
  - The block novelty near the end compares a 4-bar window with a shorter one. Its rise towards the last bar line raises the right-hand peak base, which suppresses false boundaries inside long outros.
  - It also hides a real change 4 bars before the end in a short song (`test_pop_song_ssm_structure`, now a strict xfail with the reason).
  - Three edge treatments were tried: zeroing the last line, full windows only, and merging a partial last bar. All three lowered the benchmark (main 0.97 → 0.86–0.92 boundary F; held-out labels 92 % → 81–84 %), so none was kept.
  - The trailing-bar onset density is now computed from the real partial bar (it used to be 0.0 by accident). Tracks shorter than 8 bars are one "CLIP" (this removed 20 empty-slice warnings).
- **Each section now carries** `boundary_strength` (the novelty at its start) and `evidence` (level vs loudest, low end vs median, bass present, level rise, repeat group). The UI shows them on the cards and in the PNG.
- **UI:** narrow blocks show 3-letter tags (INT/GRV/BRK/BLD/DRP/OUT/VRS/PRE/CHR/BRG) with the full name in the tooltip. The legend lists only the tags present. Time labels are dropped instead of cut mid-word. The title is 3.2.
- **Tests:** `tests/test_sections_ground_truth.py`. `tests/test_genre_track_map.py` was updated:
  - the techno test signal is one 3-minute groove, so the map must NOT invent an INTRO / DROP / BREAKDOWN (3.1 reported 9 sectors);
  - the pop test now checks that the choruses are where the map says CHORUS.

## 28. Kick counting in the Track Map (full mix)

- **Problem (measured):** per-section "kicks" were peaks of the |< 100 Hz| envelope at least 0.2 s apart, so bass notes counted as kicks and the time was the envelope peak, not the attack. Real example: "Groove 4" of Club Impact showed 326 kicks in 83 s at 131 BPM (≈ 180 beats). On ground truth (`bench/validate_kicks.py`, every kick sample known) 3.1 scored **F 0.16** (±30 ms) and counted **2.25×** the true number.
- **Fix (`detect_kick_onsets`):**
  - A kick is an ≥ 8 dB rise of the 40–200 Hz level within 20 ms that reaches within 15 dB of the track's loud low end.
  - One kick can show two rises (its pitch sweep beats against the bass note), so rises within 150 ms are one kick.
  - The onset is where the level first reaches peak − 10 dB. Zero-phase filtering pre-rings, so "first rise above the floor" came 35–90 ms early.
- **Result:** synthetic **F 0.98**, count ×1.03; held-out F 0.99, ×1.01.
- **Real music**, against the kicks of the isolated drum stem (Gravity / Bronze Psalter / Vector Pulse, ±60 ms): **0.70 / 0.54 / 0.36**; 3.1 scored 0.04 / 0.38 / 0.36.
  - A lower rise threshold helps dense real mixes and hurts clean ones; the real-music mean is flat (0.53–0.55 for 4–8 dB), so 8 dB is kept.
  - In a dense full mix the count stays an **estimate**: the map sets `kicks_source = "mix_estimate"` and the UI, PNG and HTML label it "KICKS (EST.)". With a drum stem the count comes from the stem.
- **Tried and rejected:** a pitch-sweep test (zero-crossing frequency of the first 20 ms vs 40–80 ms; kicks 1.6–2.5×, bass ≈ 1.1×). On real mixes it removed true kicks: recall 0.68 / 0.13 / 0.16.
- **Genre family** now comes from the same measurement as the section vocabulary: low-end onset evenness over the 4 beat positions (≥ 0.65 = four-on-the-floor). The 3.1 rule used the kick count, which a sustained bass under the kick can hide (the static-techno test).

## 29. Live-patched 3.0 clients lost the Track Map

Verified end to end on a clean copy of the 3.0.0 portable build. It auto-updates from master to 3.2.0 and the 6 patched files are byte-identical to master. Processing works (Clean Chain 3.2, −1.19 dBTP, master and report written), but the Track Map was missing. The 3.0 updater can live-patch `remaster_engine.py` and the GUI, not `track_map_engine.py`, so the new engine called the bundled 3.0 map, which failed with `name 'phrase_8' is not defined` (caught and logged as a warning).

**Fix:** `remaster_engine._track_map_module()` uses the loaded `track_map_engine` only if it has sections v2 (`detect_sections`). Otherwise it loads the `track_map_engine.py` patched in next to `remaster_engine.py`. Re-checked on the same 3.0 copy: map present (131.1 BPM, 12 sections, kicks labelled as a mix estimate). `remaster_engine.py` changed, so it needs a re-signed manifest (see the release tool fix).

## 30. True peak through lossy codecs; precise true-peak pass

**Codec bench** (`bench/validate_codec_true_peak.py`, results `bench/results/codec_true_peak.json`; ffmpeg is a measuring instrument here, not part of the product). 6 AI-generated tracks, 60 s around the loudest second, mastered to −14 and −8 LUFS with the engine limiter at −0.3 / −1.0 / −2.0 dBTP, 24-bit WAV, then MP3 320/128, AAC 256, Vorbis 160, Opus 128 decoded and measured at 4X.

- Raw generator files: sample peak = true peak within 0.01 dB, peaks −2.8…−4.4 dBFS at −13…−15 LUFS.
- −14 LUFS: no master reached any ceiling (peaks −2.9…−6.2 dBTP); worst decoded peak −2.8 dBTP.
- −8 LUFS, peak growth (median / worst): MP3 320 +0.28 / +0.65, AAC 256 +0.32 / +0.82, MP3 128 +1.10 / +1.46, Vorbis 160 +1.14 / +1.59, Opus 128 +1.12 / +1.76 dB.
- Decoded samples above 0 dBFS at −8 LUFS: ceiling −0.3 → 6/6 tracks on MP3 128, Vorbis 160, Opus 128; −1.0 → 2/6, 4/6, 4/6; −2.0 → 0/6 on every format. The −2.0 masters were 0.1…0.7 LU quieter than −0.3 at the same input gain. This supports Spotify's −2 dBTP rule for masters louder than −14 LUFS; the engine default (−0.3) and the Club preset (−0.1) are lossless-delivery values.

**Limiter accuracy (problem).** 32X re-check of the 3.1 limiter: on 18 full-track masters at −8 LUFS (6 tracks × 3 ceilings) the output ended up to +0.019 dB over the ceiling, and the local tanh guard fired on 17 of 18, squashing up to 15 ms around each event by about 2 dB (max sample difference vs the fix −13…−15 dBFS). Stress signals: full-band white noise +0.3 dB over, noise low-passed at 16 kHz +0.1 dB over. Causes: 4X reads up to cos(π/8) = −0.69 dB low near Nyquist, and the final sample clamp after the guard creates new inter-sample peaks.

**Fix: precise pass (Clean Chain only, `limiter_precise`; Classic 3.1 keeps the 3.1 limiter bit-for-bit).** `_precise_gain_pass` re-measures the limited output at 16X (worst-case under-read cos(π/32) = −0.042 dB, used as the verification bound), only where the 4X envelope is within 0.75 dB of the ceiling. Residual overs are corrected with the same smooth gain law as the main stage (internal ceiling −0.2 dB, 2 ms hold, zero-phase 30 Hz, gain ≤ need), and only the samples whose gain changed are re-measured; up to 16 passes (music needs 0–1, white noise ~10). Results at 32X: all 18 masters −0.04 dB under the ceiling, tanh guard fired 0 of 18; white noise and 16 kHz noise −0.03 dB under. on a 97 s master 99% of samples change by < 0.012 dB; material below the ceiling is bit-identical. Cost: limiter stage 1.3–2.3× slower (worst case 22 → 49 s for a 4.4 min track). Tests: `tests/test_limiter_precise.py` (11). `remaster_engine.py` changed, so the next release needs a re-signed manifest.

**Article 05** rewritten from these measurements (3.2, corrected physics example, measured codec section, ceiling guidance by destination, the limits above).

## 31. Track Map beat grid: fitted to the beats (Theil–Sen)

**Problem.** `detect_bar_grid` built the grid as phase + k × period from the detected BPM alone; nothing tied later beats to the music. A tempo error therefore grew along the track: 0.1 % (0.13 BPM at 128) is about 0.2 s after 3 minutes, half a beat at 174 BPM.

**Fix.** `_fit_beat_grid` matches the strongest drum onset (kick + body + snare flux) within ±0.30 beat of each grid line, refines it to a sub-frame peak, keeps onsets ≥ 30 % of the median strong onset, and fits a line beat index → onset time with `theil_sen` (median of pairwise slopes, intercept = median residual; our own code). Three passes with the window shrinking to ±0.20 and ±0.12 beat. Safety: fewer than 8 matched onsets, or a fitted period more than 2 % from the tempo, keeps the 3.2 grid. The bar length returned is now the fitted one. `fit="lsq"` and `fit="none"` stay available for the bench.

**Bench** (`bench/validate_bar_grid.py`, results `bench/results/bar_grid.json`): 6 styles (four-on-the-floor 128/100, hip-hop 94, DnB 174, rock 110, half-time 140), 180 s, known beat times; stresses: clean, BPM given 0.1 % off, first 16 beats ±35 ms loose, 10 % extra off-grid hits, 0.73 s pickup, all at once. Mean over styles, |beat error| median / p95 / last 16 beats (ms):

| Stress | 3.2 grid | least squares | Theil–Sen |
|---|---|---|---|
| clean | 39.9 / 39.9 / 39.9 | 39.5 / 39.7 / 39.5 | 39.5 / 39.6 / 39.4 |
| BPM 0.1 % off | 44.8 / 102.0 / 80.0 | 39.9 / 47.1 / 44.8 | 39.4 / 39.5 / 39.4 |
| all at once | 44.6 / 99.8 / 81.6 | 39.6 / 40.4 / 39.4 | 39.2 / 39.3 / 39.2 |

Theil–Sen fitted on all 36 runs; it removes the drift completely, least squares does not when the tempo is off. Tests: `tests/test_bar_grid_fit.py` (4).

**Found, not fixed here (next steps):**
- The whole grid is ~39 ms **early** in every case (−36…−40 ms; ~1760 samples at both 44.1 and 48 kHz). It is the latency of the onset function (2048-sample STFT, flux peaks when the hit enters the window), present in 3.2 too. It shifts section starts, the audition start and any future cue export. Needs its own bench with soft attacks before a correction constant is trusted.
- Downbeat choice (which beat of 4 is the one) is right on only 67 % of clean runs (all methods; the fit does not change it). It decides where bars and sections start.

`track_map_engine.py` changed: the next release needs a re-signed manifest (3.0 clients load it through `_track_map_module()`, see 29).

## 32. Track Map player (added 2026-11-11): review fixes

- **Wrong file served.** `GET /api/{file}` matched a bare file name across uploads/, Remaster/, demo_audio/ and then the whole project with `os.walk` (backups, build, dist included), first hit wins. Two tracks with the same name, or an old copy in a backup, played instead of the right one, and every request walked the tree. Now the file is looked up only in the folder of the report that asked for it (its `Referer`, `/api/report?path=...`; else the latest report). The route carries a comment that it must stay the last GET /api route (FastAPI matches in order).
- **Local paths in shared reports.** Reports wrote absolute paths of the master, delta and original into `data-abs-path`. Now they hold relative paths only; served by PHARMAKON they play through the new `GET /api/report-audio?rel=...`, resolved against the report's folder (audio extensions only, absolute paths refused). Reports written before this still play through `/api/stream`.
- **Unescaped names.** File names went raw into `src="..."`; a `"` or `&` in a track name broke the tag. They are HTML-escaped; the original's relative path is URL-encoded like the other two.
- **Section end not strict.** The end check ran on `timeupdate` (~4 per second), so an audition overran its end by up to 0.25 s. A `requestAnimationFrame` watcher now checks every frame while an audition plays. A seek more than 0.5 s outside the section (from the main console) ends the audition instead of being pulled back into it. `startAudition` runs once even when both `loadedmetadata` and its 150 ms fallback fire.
- Tests: `tests/test_track_map_player.py` +3 (no local paths in audio tags, escaping, two same-named files in two folders served correctly, non-audio and absolute paths refused). The modal audition in the GUI was checked with `node --check` only, not in a browser.
- **Still open:** the hidden `tm-target-path` field of the report (used by "save track map") still holds the output folder.

## 33. Track Map grid was ~40 ms early: onset-function latency

**Cause.** The onset function (log spectral flux, 2048-sample STFT, hop 256, no boundary padding) rises as soon as a hit enters the far edge of the window, and `diff()` puts the rise one hop earlier. So frame m marks a hit about n_fft − hop = 1792 samples later than m / fps. Measured on single sharp hits: 1770–1800 samples at 44.1, 48 and 96 kHz (constant in samples, so not a tuning artefact); 10 ms attacks 1350–1530; hits 40 dB quieter 1430–1590. Every 3.2 downbeat, and so every section start and audition start, was 36–40 ms early.

**Fix.** `onset_latency_s(sr) = (ONSET_NFFT − ONSET_HOP) / sr`, derived from the STFT geometry, not fitted. `detect_bar_grid` adds it to the downbeat times; `_bar_features` and `_four_on_floor`, which map those times back to onset frames, subtract it.

**Bench** (`bench/validate_bar_grid.py`, new signed `bias_ms` and a `soft` stress: 10 ms attack ramp on every hit). Theil–Sen grid, mean over 6 styles: bias +1.2…+1.4 ms, p95 1.3–1.5 ms on clean, BPM-error, loose-intro, outlier, pickup and combined cases (was −39 ms / p95 39–40 ms); soft attacks +9.3 ms (later physical peak; the perceived onset of a soft attack is later too). Least squares with a BPM error still p95 21.8 ms; the unfitted grid 126 ms.

**Still open.** Downbeat choice (67 % on clean runs, unchanged). A kick with a 40 ms attack at 48/96 kHz locked the grid half a beat off (+215 ms): an extreme attack, but it shows the phase search can pick the off-beat.

## 34. Downbeat on the snare: backbeat rule

**Problem.** `detect_bar_grid` picks the one among the 4 grid offsets by spectral change plus low-end onset. A snare on 2 and 4 is a large broadband change too, so on some tracks the one landed on the snare: in `bench/validate_bar_grid.py` four-on-the-floor 128 and DnB 174 were wrong in every stress where it happened (Theil–Sen grid: 67 % of clean runs right).

**Fix.** Snare-band (2–6 kHz) onset strength is measured on the 4 offsets. If both beats of one pair (o, o + 2) carry ≥ 1.5× the snare of the stronger beat of the other pair, that pair is the backbeat, and the one is chosen from the other pair only (by the same score as before). One strong snare beat (half-time: snare on 3) is not a pair and leaves the choice open. On the diagnosed tracks the backbeat pair had 1.6–2.0 vs 0.02–0.39 of the other pair. `info["backbeat"]` reports the pair.

**Bench.** Downbeat right (±70 ms), Theil–Sen grid: 100 % on all 42 runs (6 styles × 7 stresses; was 67–100 % per stress). Sections bench unchanged to the third decimal: main hr0.5 0.979, labels 0.964; held-out (20 tracks) hr0.5 0.903, bar F 0.910, labels 0.894, before and after. Tests: `tests/test_bar_grid_fit.py` +3 (four-on-the-floor 128 and DnB 174 not on the backbeat; half-time snare not taken for a backbeat).

**Limit.** The rule assumes 4/4 with a backbeat; tracks without a snare on 2 and 4 keep the old score.

## 35. Section features back on the 3.2 clock (regression from 33)

**Found by comparing against 3.2 (commit 580bad1), track by track.** After note 33 the held-out section set (20 tracks) fell from hr0.5 0.913 / hr3 0.938 / labels 0.918 to 0.903 / 0.916 / 0.894: edm_4, edm_6, edm_10, edm_12 and song_15 lost a boundary or a label. The Theil–Sen grid alone (note 31) matched 3.2 track for track; the cause was note 33. `_bar_features` measured each bar's band energies from the corrected (40 ms later) bar lines, while the section thresholds had been set on the old alignment. Lowering the novelty prominence was tried (0.08 / 0.10) and rejected: it moves the threshold to hide the shift.

**Fix.** `_bar_features` steps back by `onset_latency_s` before measuring, so every bar feature is the 3.2 one; only the reported times are corrected. Prominence stays 0.12.

**Result.** Main set: hr3 0.99, labels 0.986 (3.2: 0.99 / 0.987); held-out: hr0.5 0.906, hr3 0.938, labels 0.919 (3.2: 0.913 / 0.938 / 0.918). Same boundaries as 3.2. The ±1-bar F drops (main 0.99 → 0.97, held-out 0.938 → 0.906) are a metric edge, not a change: three boundaries that 3.2 already places one bar late (e.g. edm_short_intro BUILDUP at 114.9 s vs 113.2 s) were 1 bar − 40 ms off on the early grid and are now 1 bar + 1 ms off, just outside the window. The one-bar-late boundary on risers/build-ups is a real, older weakness: next step.

## 36. Build-up boundaries one bar late: refine to the sharpest bar change

**Problem.** Section novelty compares 4-bar blocks (Foote kernel and block means). On a ramp (a riser and snare roll entering a build-up) the contrast keeps growing for a bar after the change starts, so the novelty peak, and the boundary, landed one bar late: edm_short_intro BUILDUP at 114.9 s vs 113.2 s; edm_10 and edm_12 on the held-out set likewise.

**Fix.** After the novelty peaks are chosen, each boundary may move to a neighbouring bar line when the single-bar feature step there (distance between consecutive bar vectors, same features as the novelty) is ≥ 2× the step at the peak; on a tie the earlier bar wins. The ratio was set before the run: on the diagnosed case the steps were 3.84 (true bar) vs 0.69 (peak bar); on the six correct boundaries of that track the peak bar already had the largest step (3.55–5.91 vs ≤ 4.3 neighbours). Breakdown edges measured from the low-end run are not moved.

**Result** (3.2 → after note 35 → now):
- main set: hr0.5 0.97 → 0.97 → **0.99**, bar F 0.99 → 0.97 → **0.99**, labels 0.987 → 0.986 → **0.987**;
- held-out (20 tracks): hr0.5 0.913 → 0.906 → **0.938**, hr3 0.938 → 0.938 → 0.938, bar F 0.938 → 0.906 → **0.938**, labels 0.918 → 0.919 → **0.921**.
No track is worse than in 3.2; edm_short_intro, edm_10 and edm_12 are now exact. Test: `test_buildup_boundary_on_its_own_bar`.

## 37. Stems mode dropped most Suno stems

**Problem.** `process_stems_folder` took ONE file per keyword (`find_stem`: first name containing "vocal", "drum", "bass", "other") and required all four. That fits PHARMAKON's own 4-stem split, not Suno, which exports 7–12 numbered stems. On four of Lex's Suno folders the 3.2 rule used 4 of 7–10 stems and left out backing vocals, keyboard, synth, percussion, guitar, woodwinds: main instruments, not detail. Loudest 10 s of each dropped stem relative to the mix: Metro keyboard −6.2 dB, synth −17.9; EVERYTHING'S ALRIGHT synth −4.5, keyboard −5.4, guitar −15.9; Pocket Blues synth −5.7; Acid Boo-da synth −5.1. In the Acid Boo-da folder an extra "(Drum Kit).wav" and "(Synth Bass).wav" render sorted first and replaced the Drums and Bass stems. Earlier processed folders in `uploads/` are all 4-stem PHARMAKON splits, so no past master was affected.

**Fix.** `group_stem_files` puts every stem into one of the 4 buses by keyword (vocals: vocal/vox/choir/voice; drums: drum/percussion/perc/kick/snare/hi-hat/cymbal; bass; everything else → other), skips PHARMAKON's own outputs, and, when ≥ 3 numbered stems ("0 Lead Vocals" …) are present, uses only that set. `load_stem_buses` sums each bus (common length, missing bus = silence, mixed sample rates refused). A 4-stem folder maps exactly as before. Each bus's files are printed in the log.

**Check against the original mixes** (whole track): correlation of the stem sum with the Suno mix 0.939 → 0.961 (Metro), 0.891 → 0.924 (EVERYTHING'S ALRIGHT), 0.913 → 0.921 (Pocket Blues); residual −7.8 → −9.1, −6.8 → −8.2, −7.1 → −7.6 dB. Acid Boo-da 0.922 → 0.906 (residual −6.6 → −6.8 dB): the old sum used the "(Drum Kit)/(Synth Bass)" renders, which match the mix's drums and bass better than Suno's separated stems, but it still lacked the synth and backing vocals. Even all stems leave a −7…−9 dB residual: Suno's stems do not sum exactly to its mix. Tests: `tests/test_suno_stem_buses.py` (5). `remaster_engine.py` changed: the next release needs a re-signed manifest.

**Also measured (not shipped):** own-maths vocal-presence features from the full mix (harmonic vocal-band share, stereo centre, harmonic flux, syllable-rate modulation, peak glide, partial frequency modulation from the phase vocoder), scored against the Suno vocal stem on 7 tracks (4 to choose, 3 held out). Best: AUC 0.68 / 0.66 for presence, 0.62 / 0.64 for steps at vocal on/off events. Too weak for section boundaries (it would add more false boundaries than it finds), so not added.

## 38. Own stem separation: the kick belongs to the drums

**Ruler.** Suno stems of 7 of Lex's own tracks, grouped into the 4 buses (vocals, drums, bass, other), are the reference for PHARMAKON's own separator (`split_audio_to_stems`, used by split-and-master). Metric: SI-SDR per bus on a 60 s excerpt from 30 % into each track (`D:\PHARMAKON_TRUTH\analysis\sep_bench.py`; the audio is private and stays outside the repository). A bus more than 40 dB below the mix in the excerpt is not scored. Reference row "no separation" (the mix used as every bus): vocals −15.0, drums −0.1, bass −2.6, other −9.3 dB.

**Problem.** 3.2 sent everything below 130 Hz to the bass (Butterworth low-pass) and separated drums only above it. The kick body went to Bass.wav and Drums.wav had no kick: drums −11.5 dB, worse than no separation at all; bass −3.8 dB, also below the no-separation row.

**Fix.** Below `STEM_BASS_HZ` = 150 Hz a full-band-resolution HPSS (4096-sample window, 17-frame / 17-bin medians, power-2 soft masks) splits the low end: percussive → drums (the kick), harmonic → bass (True-Mono as before). Above 150 Hz the 3.2 short-window path is kept (2048 window, medians 15, power 1.8, the same vocal stage). Tried and rejected: the long window over the whole band (drums −3.9, other −3.1, but vocals −9.1: it took consonants and short syllables for hits), and the same with the 3.2 HPSS re-applied for the vocal stage (vocals −9.0).

**Result** (mean of 7 tracks; vocals 6, one excerpt has none): drums −11.5 → **−4.4 dB** (better on 7/7), bass −3.8 → **−3.1** (7/7), vocals −8.2 → −8.4, other −3.6 → −4.0. Split-and-master's sound changes in the low end only. Not changed: the default single-file chain, which does not split.

**Also tried for the voice (not shipped):** bar-synchronous repetition on PHARMAKON's grid (accompaniment = per-bin median of the bars, globally or over the 4 or 8 neighbouring bars): vocals at best +0.1 dB, other −3.7 to −8.7 dB worse. Suno accompaniments vary too much from bar to bar for a repetition model. Next: a pitch-contour (harmonic comb) model of the voice.

**Voice by its pitch contour (research, not shipped).** Model: predominant f0 (harmonic summation over 8 harmonics, 80–1000 Hz, Viterbi with a jump penalty and an unvoiced state), vocal = Gaussian combs at h·f0, h = 1…20, above 150 Hz. On the mix: vocals −13.0 dB (worse than the current −8.4). Diagnosis on the same 6 excerpts:
- the comb model holds the voice: applied to the clean Suno vocal stem it keeps +3.8 dB SI-SDR;
- with the f0 tracked on the clean stem ("oracle f0") the comb pulls the voice out of the MIX at **−3.3 dB, 5 dB better than the current separator**;
- the f0 tracked on the mix matches the voice's f0 (within half a semitone) on only 30 % of voiced frames: the tracker follows synth leads and pads.
So the model is sound and the bottleneck is voice-f0 tracking in a mix. Next: make the tracker prefer a voice (pitch modulation, stereo centre, formant envelope, octave checks), scored by f0 agreement with the stem, then by vocal SI-SDR.

## 39. Test suite runs outside the author's machine (external review, 2026-11-22)

An external review cloned master (b8ac57c) on Linux and reported four problems. Checked here:
- **Bit-identical tests "fail" (2 tests).** Not a code regression: the same commit passes on the reference machine. The SHA-256 of the DSP output holds only on the environment recorded in `baseline.json` (Windows, Python 3.14.3, numpy 2.4.2, scipy 1.18.1); other platforms and library builds differ in the last float bits. Fixed: on the reference environment the hash stays strict; elsewhere the output must match `baseline.json["dsp_output_fingerprints"]` (100 ms block RMS and peak, within 0.01 dB), recorded from the hash-verified outputs. A real change (tested: a 0.1-level DC signal) is caught. The "post-decimation safety guard" warning in the same log is triggered on purpose by `test_diagnostic_logging_…`.
- **Plain `pytest` failed to import the engine.** True outside the repo root. `pytest.ini` now has `pythonpath = .`.
- **fastapi / httpx.** fastapi is already in `requirements.txt`; `TestClient` also needs httpx. New `requirements-dev.txt` (pytest, httpx) so the product install stays as it is.
- **Memory.** Measured (tracemalloc): `tests/test_limiter_precise.py` peaks at 5.1 GB. In the product, a 3.55 min track pushed 8 dB into the limiter peaks at 2.4 GB (standard and precise alike); 4 min of loud white noise at 2.5 GB standard and 5.1 GB precise (white noise needs ~10 precise passes, music 0–1). The 120 s chunk keeps the 4X envelope of the whole chunk in float64. Open: block-wise envelopes would cut this, but change chunk-boundary behaviour, so it needs its own validation.

## 40. Limiter memory (open item of 39)

**Where it went.** Per 120 s chunk the limiter held full-length float64 copies of the signal at 4X (detection), again at 4X (verification) and per channel at 4X (final true-peak reading), plus the 4X gain curves; the precise pass resampled whole runs at 16X, and on dense material one run is the whole chunk. Of each copy only the per-sample peak is used.

**Fix (Clean Chain / precise limiter).** `_upsampled_abs_max` measures the 4X peak in 10 s blocks with 1024 samples of context; the 16X runs of the precise pass are measured in 5 s pieces; the 4X gain arrays are freed as soon as they are used. Not bit-identical: scipy's polyphase filter sums in a slightly different order for a block, so the output differs by at most 1–2 float32 LSB (≈ −138 dBFS) on 6–9 % of samples; the reported true peak is the same. **Classic 3.1** (standard limiter) keeps the full-length calls and stays bit-for-bit 3.1 (checked on 130 s of noise and by the SHA-256 tests).

| Precise limiter, 48 kHz stereo | 3.2 peak | now | time |
|---|---|---|---|
| Don't ruin it, 3.55 min, +8 dB into the limiter | 2281 MB | **979 MB** | 34 s, unchanged |
| loud white noise, 4 min (worst case) | 5081 MB | **1033 MB** | 183 s, unchanged |

Tests: `tests/test_limiter_precise.py` +2 (block-wise peak = full call within 1e-6; memory on 20 s of noise < 60× the input, 3.2 needed 113×, now 39×). `remaster_engine.py` changed: the next release needs a re-signed manifest.

## 41. Vocal leakage of the own split, measured (no code change)

Lex heard the voice in every stem of split-and-master. Measured on the 6 excerpts with a voice (Suno vocal stem as reference; share of each estimated stem's energy explained by the true vocal, least-squares scale per 1 s block, energy-weighted): **Vocals 19 %, Other 16 %, Drums 2.6 %, Bass 0.8 %.** So the voice leaks mainly into Other, and the estimated Vocals stem is 4/5 not voice (stereo-centre + formant-band mask: it also takes centred keys, synths and pads).

Tried and rejected (both measured with the same ruler):
- Other = harmonic − vocal in full (was − 0.85 × vocal): voice in Other 16 % → 15 %, Other SI-SDR −3.4 → −3.7 dB.
- stricter vocal mask (mask²): Vocals purity 19 % → 16 %, vocal SI-SDR −8.4 → −9.6 dB; Other −3.1 dB but with more voice in it (17 %).

The mask cannot tell a voice from a centred instrument in the same band. The fix is the pitch-contour model of note 38 (with an oracle f0 it reaches −3.3 dB vocal SI-SDR from the mix), which needs a voice-f0 tracker that works in a mix.

## 42. No local path left in the report (open item of 32)

The hidden `tm-target-path` field of the Mastering Report held the absolute output folder (user name and folder structure in a report that gets shared). It existed only for "💾 SAVE EDITED MAP". The field is gone; the report sends no path, and `/api/save-track-map` saves `track_map.json` next to the report that sent the request (its Referer, as for report audio in 32). An explicit `target_path` from older reports still works. Tests: the no-local-path test now checks the whole report, not only the audio tags; new `test_edited_map_is_saved_next_to_the_report`.

## 43. Split-and-master overloaded the machine

**Report (Lex, 2026-11-22):** split-and-master loads, then stops working, "as if it overloads itself", on a 16 GB machine. Measured on a 3.55 min 48 kHz track (tracemalloc peaks):
- `split_audio_to_stems`: **7.2 GB in 3.2** and 8.3 GB after note 38 (whole-track spectrograms at 4096 and 2048 samples, several complex copies). The 3.3 kick split had been measured on 60 s excerpts only.
- `calc_audio_metrics` (every mode, not only stems): 3.6 GB: two full-length float64 4X copies for the true peak, and eight full-length filtered copies kept alive to the end of the function.
- stems mastering after the split: soft-clip at 4X 1.9 GB, vocal de-harsher 1.2 GB, limiter 1.0 GB (after note 40).

**Fix.**
- The split runs in 30 s blocks with 3 s of context each side; only each block's centre is kept. Block edges on multiples of 4096 samples keep every STFT frame on the whole-track grid, so the stems are **bit-identical** to a whole-track run (checked after PCM_24 export, all 4 stems). Unaligned 30 s blocks differed at −26…−34 dB: a different frame grid changes the masks everywhere. 8.3 → **2.2 GB**, 104 → 68 s.
- `calc_audio_metrics`: block-wise 4X true peak (`_upsampled_abs_max`) and the filtered copies freed after use: 3.6 → **1.1 GB**, every metric identical.
- Whole split-and-master on the same track before the metrics fix: 5.1 GB peak, 145 s.

Open: the 4X soft-clip and the vocal de-harsher of stems mode still work on the whole track.

## 44. Split: the kick moves from the Bass stem to Drums

**Measured first.** With the Suno stems as the ruler, a leakage matrix of the 3.3 split (16 tracks, 60 s excerpts; complex STFT of each estimated stem regressed on the STFTs of the true sources in 32 bands) showed two thirds of the drum energy in Bass.wav: the 0.4 s harmonic median of the low-band HPSS (note 38) takes a kick body or an 808 tail for a held note. Drums scored −2.06 dB SI-SDR, worse than the unseparated mix (−0.75 dB).

**Fix (commit 3204107).** After the split, the bass bus gives its kick back:
1. Kick gate: kick onsets from the Track Map detector on the mix; in [onset − 10 ms, onset + 120 ms] every bin keeps only what is above the bass floor (median power in the 0.5 s around the hit), the rest is kick (power subtraction).
2. What is left is split once more into hits and held notes with fine frequency resolution (8192 / hop 512, medians 17 × 9); the hits go to Drums as well.
Drums + Bass keep their sum; Vocals and Other are unchanged; 30 s blocks as the split.

**Measured (SI-SDR, 60 s excerpts):** 10 tracks: drums −2.85 → +3.49 dB, bass −2.33 → +0.86 dB, both better on every track; 6 more tracks: drums −0.74 → +3.14 dB, bass −0.60 → +1.04 dB, all 6; 2 held-out tracks (method frozen first): drums +5.6 / +6.7 dB, bass +3.6 / +1.9 dB. Gate lengths of 250-400 ms scored higher on average but took long bass notes on 2-3 tracks. Listened by Lex: fuller kick in Drums, no kick or vocal left in Bass, no clicks. Still heard: a whispered backing vocal in Drums (noise without pitch goes to the percussive part).

Tests: `tests/test_kick_to_drums.py` (synthetic kick + held bass note: the kick goes to Drums and both stems get closer to the truth; Drums + Bass keep their sum; no kick, no change).

## 45. Source diagnosis: infrasonic false alarm and a stale display

**Report (Lex, 2026-11-24):** loading an already mastered track still showed defects.

1. **Infrasonic Energy measured the sub-bass.** The check low-passed the mono mix at the sub cut-off (4th order, zero-phase) and took its power. That filter still passes 32-60 Hz, which on modern tracks is hundreds of times stronger than real infrasound. Example (Don't ruin it, PHARMAKON master after the infrasonic high-pass): reported −25.8 dB below 32 Hz (warning), actual −47 dB (exact FFT). Fix: `_energy_below_db`, a Welch power spectrum with a 4 s Blackman-Harris window (< 0.25 Hz bins), energy strictly below the cut-off over the total. Same master: −39 dB (OK); its source: −28 dB (warning, real rumble; the old reading was −23 dB, a defect). Thresholds unchanged (−35 / −25 dB). The Infrasonic Cut line of the treatment uses the same measure. Tests: `tests/test_diagnosis_infrasonic.py` (45 Hz sub tone with a 20 Hz rumble 50 dB down reads −50 ± 3 dB, the old measure gave about −22; a real rumble at −10 dB is still found; a clean sub reads OK).
2. **The previous track's diagnosis stayed on screen during a run.** Processing a new file did not clear the SOURCE / TREATMENT lines or the scope labels, so for the whole run (25-95 s) the old numbers looked like the new file's result. Now both run buttons clear them first ("measuring <file>…", "TRUE-PEAK: -- dBTP").

Checked in the app (Lex): the master now reads "no defects measured", its source "0 defect(s), 1 warning(s) measured - Infrasonic Energy" (−33.4 dB below 25 Hz → −45.6 dB after the cut).

## 46. Kick gate: bass notes stay in Bass, the 808 still goes to Drums

**Measured first.** After note 44 the kick gate also moved about a quarter of the 60-150 Hz bass into Drums: when a bass note starts on a hit it is not yet in the floor around the hit, so its harmonics count as kick. Protecting the bins on the bass note's harmonics inside the gate helps with the true bass pitch (oracle from the Suno bass stem, 10 tracks): drums +0.23, bass +0.51 dB. With a pitch tracked on the Bass bus it made things worse (up to −2 dB): on the bus the tracked pitch is the true bass in 64 % of the pitched frames, the pitched 808 / tom tone of the drum stems in 13 % (up to 33 % on some tracks) and neither in 22 %, so the 808 was protected too. The kick itself is not tuned onto the bass note: in the gate windows the drums put 9 % of their 30-200 Hz energy on the bass note's comb, which covers 16 % of the cells.

**Bass note or 808?** On the bus, per pitched frame of the note: the level of its harmonics over the last 120 ms (808 about −100 dB/s, bass about +4 dB/s; AUC 0.95), the pitch slope over the last 60 ms (808 about −2100 cents/s; AUC 0.89), purity f0 vs 2f0..5f0 (808 24 dB purer; AUC 0.82). A boosted-tree detector on 8 such features separates them at AUC 0.98 (leave one track out); the product uses the readable rule **decay > −30 dB/s and glide > −600 cents/s** (keeps 76 % of the bass frames, 2.4 % of the 808 frames).

**Fix.** `_bass_pitch_track` (own YIN at sr / 10, 30-300 Hz), `_bass_notes_only` (the rule), `_bass_comb`; in `_kick_part_of_bass` the gate's kick mask is multiplied by 1 − comb on the kept bass notes (harmonics up to 400 Hz, 3 % wide).

**Measured (SI-SDR, 60 s excerpts, change vs note 44):** 10 tracks drums +0.24 / bass +0.41 dB, better on every track (worst +0.08 / +0.08); 6 more tracks +0.18 / +0.39, all 6. Whole split vs the 3.3 split: drums −2.85 → +3.73 dB, bass −2.33 → +1.26 dB (note 44: +3.49 / +0.86); 6 more tracks drums +3.32, bass +1.43. Held-out tracks (rule frozen first): The Glass Architect drums +8.2 dB (note 44: +7.7), bass −1.4 (−2.6); Black Sea drums +3.7 (+3.7), bass −9.5 (−9.7). Vocals and Other unchanged. Listened by Lex: no clicks; the differences are small by ear in a quiet bass stem. Still heard, unchanged: spoken words (no pitch) land in Drums.

Tests: `tests/test_bass_note_protection.py` (a steady bass note counts as bass, a decaying sliding 808 does not; with a new note on every hit the Bass stem gets closer to the bass and the kick part does not get worse).

## 47. Split: the four stems add back to the mix (masks on the simplex)

**Measured first.** The four stems of the split did not add back to the mix: on 16 tracks (60 s excerpts) the difference mix − (sum of the stems) was only 23.4 dB below the mix on average, 17.4 dB at worst. Two causes: Vocals took the full vocal mask of the harmonic Mid while Other gave up only 0.85 of it, so the stems held the mix plus 0.15 × Vocals; and the harmonic Side below 150 Hz went to no stem (Bass is True-Mono). Split-and-master sums the stems at unity, so the centre / voice part came out about 15 % (≈ 1.2 dB) over the balance of the original mix.

**Fix.** Each STFT cell is one point on the simplex (shares ≥ 0, sum 1): in the harmonic Mid, Vocals take `STEM_VOCAL_SHARE` (0.85) × the vocal mask and Other takes the rest; the low harmonic Side goes to Other. The stems now sum to the mix to float precision (184 dB below it; 120 dB after a 24-bit export).

**Measured (SI-SDR against Suno stems, 16 tracks):** unchanged on every track and every bus (Other is the same signal; Vocals is 1.41 dB quieter and SI-SDR is scale-invariant). Variants tried and not taken: Vocals with the full mask and Other = harmonic − Vocals (Other −0.15 dB mean, worse on 10 of 16); mask smoothing averaged in Fisher–Rao (√) or Aitchison (log-ratio) geometry (Vocals −0.25 / −0.70 dB); a softer share (Aitchison power 0.7: +0.10 dB mean but worse on 5 of 16). Demo 1 split-and-master: −0.43 / −11.18 → −0.46 / −11.25 dBTP / LUFS. Listened by Lex (instrumental track): the new version sounds less harsh, with the lead instruments forward and the background lower, as in the original mix.

Tests: `tests/test_stem_split_simplex.py` (the stems sum back to the mix > 90 dB; Vocals and Bass stay mono; a wide low end lands in Other).
