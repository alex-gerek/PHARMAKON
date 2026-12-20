<p align="center">
  <img src="gui/static/studio_icon.png" width="130" height="130" alt="PHARMAKON Logo">
</p>

# PHARMAKON 3.3
## Studio-Grade Audio Antidote, AI De-Harshing, Limiter-Aware Sub-Sync & True-Peak Mastering Console
### Created by Lex Gerek // Abbey Road 1974 × Blade Runner 2049

<p align="center">
  <a href="https://github.com/alex-gerek/PHARMAKON/releases/download/v3.3.5/PHARMAKON_v3.3.5_Windows_Portable.zip">
    <img src="https://raw.githubusercontent.com/alex-gerek/PHARMAKON/e11f761df30fd53277858605c9e21bc7ca200a04/assets/badges/btn_download_v3.svg" alt="Download Windows Portable v3.3.5">
  </a>
  &nbsp;
  <a href="https://github.com/alex-gerek/PHARMAKON/releases/download/v2.0.3/PHARMAKON_v2.0.3_Windows_Portable.zip">
    <img src="assets/badges/btn_download_v2.svg" alt="Download Legacy v2.0.3">
  </a>
  &nbsp;
  <a href="https://x.com/LexGerek/status/2134647580080365764" target="_blank">
    <img src="assets/badges/btn_watch_x.svg" alt="Watch the 3.3.4 demo video on X">
  </a>
  &nbsp;
  <a href="https://github.com/alex-gerek/PHARMAKON/archive/refs/heads/master.zip">
    <img src="assets/badges/btn_source_zip.svg" alt="Download Source Code ZIP">
  </a>
</p>

**PHARMAKON is a free, open-source mastering console for AI-generated music (Suno, Udio).**
Raw AI audio has measurable, repeatable defects: narrow resonant peaks that wear out the ears, a wide and phase-smeared low end, inter-sample overs above 0 dBFS and energy below 32 Hz that only eats headroom.
PHARMAKON measures them on your track and treats only what it measured, with plain DSP math and no AI models. Every change is listed in a before → after report, and the **Δ** button lets you hear exactly what was removed.
Everything runs locally on your computer: a portable build for Windows, and from source on macOS and Linux.

<p align="center">
  <img src="assets/screenshots/console.jpg" width="900" alt="PHARMAKON 3.3 console: Demo 1 (Bronze Psalter) processed, raw audio and PHARMAKON master on two live oscilloscopes">
</p>
<p align="center"><sub>Demo 1 (Bronze Psalter) after one click: raw AI audio (red) against the PHARMAKON master (green), with the measured diagnosis under each screen.</sub></p>

<p align="center">
  <img src="assets/screenshots/report_window.jpg" width="720" alt="PHARMAKON report window inside the app for the Bronze Psalter demo: metrics, source diagnosis, treatment, track intelligence map, band balance and RTA spectrum">
</p>
<p align="center"><sub>The report for the same demo inside the app (MASTERING REPORT button): diagnosis, treatment, track map and spectrum, with PNG export and the full HTML report one click away.</sub></p>

<p align="center">
  <img src="https://raw.githubusercontent.com/alex-gerek/PHARMAKON/e11f761df30fd53277858605c9e21bc7ca200a04/assets/badges/badge_version_3.svg" alt="Version 3.3.5">
  <img src="assets/badges/badge_track_map.svg" alt="Track Map">
  <img src="assets/badges/badge_sub_sync.svg" alt="Sub-Sync">
  <img src="assets/badges/badge_true_peak.svg" alt="True Peak Guard">
  <img src="assets/badges/badge_pcm_24.svg" alt="24-Bit PCM_24">
  <img src="assets/badges/badge_auto_sync.svg" alt="Auto-Sync">
  <img src="assets/badges/badge_dsp_core.svg" alt="DSP Core">
  <img src="assets/badges/badge_crt_scope.svg" alt="CRT Scope">
  <img src="assets/badges/badge_monitoring.svg" alt="Monitoring">
  <img src="assets/badges/badge_lufs.svg" alt="LUFS">
  <img src="assets/badges/badge_platform.svg" alt="Platform">
  <img src="assets/badges/badge_author.svg" alt="Lex Gerek">
  <img src="assets/badges/badge_license.svg" alt="License">
</p>

---

## 1. Why PHARMAKON: The Anatomy of "AI Poison"

> 📺 **Demo video, PHARMAKON 3.3.4 (38 s: raw → master → Δ delta → report):**  
> [**Watch on X**](https://x.com/LexGerek/status/2134647580080365764)  
> Earlier walkthrough, recorded with PHARMAKON 2.0: [Treating Generative Audio: Pure Mathematical DSP](https://x.com/LexGerek/status/2116217723654955252)

> **Pharmakon** *(Ancient Greek: φάρμακον)* — an ancient philosophical paradox denoting simultaneously **poison**, **remedy**, and **antidote**.

Generative audio models (**Suno v3/v3.5/v4**, **Udio 1.5**, Stable Audio) have revolutionized music creation. Yet producers, composers, and audio engineers face an inescapable reality: **raw AI audio suffers from severe systemic sonic defects**.

### Common AI Audio Pathologies:
1. **Metallic AI Harshness (4.5–7 kHz):**  
   Neural vocoders generate artificial resonant spikes on vocal sibilants ("s", "sh"), cymbals, and upper mids. This synthetic harshness causes immediate listener ear fatigue ("glass sand").
2. **High-Frequency Spectral Cutoff (>15.5 kHz):**  
   Most generative models operate with compressed bandwidth (cutoff above 15–16 kHz). Static high-shelf equalizers fail because there is **no acoustic information above the brickwall** - boosting merely amplifies quantization hiss.
3. **Phase-Smudged Sub-Bass (Sub Mud):**  
   Low frequencies (20–120 Hz) are often rendered out-of-phase across the stereo panorama. On mono systems (smartphones, club subwoofers), the kick and bass experience devastating phase cancellation.
4. **Transient Smearing & Kick-Bass Phase Clashes:**  
   Drum attacks lose punch, and low-end waveforms cancel each other out when overlaid without phase alignment.
5. **Inter-Sample Peak (ISP) True-Peak Clipping:**  
   AI services normalize audio directly to 0 dBFS. During digital-to-analog conversion (DAC) and lossy streaming transcoding (Spotify, Apple Music, YouTube), severe inter-sample overshoots (+1.5 dBFS or higher) destroy fidelity.

**PHARMAKON is a dedicated analog-digital resuscitation console.**  
Fusing **Abbey Road 1974** analog tape warmth with **Blade Runner 2049** telemetry, it surgically extracts digital venom, resynthesizes lost acoustic silk, and bonds the master using pure mathematical DSP.

---

## 2. 🌿 Clean Chain — the default sound profile (since PHARMAKON 3.2)

**Goal: music you can listen to for hours without fatigue.** PHARMAKON removes the *measurable* defects that make long listening tiring, and leaves matters of taste — tonal balance, character, the author's intent — as close to the original as possible.

We do not claim to measure how tired a particular person gets: thresholds differ from listener to listener. Instead every processing decision follows one rule that holds for **any** listener:

- **Defects** — things that were never part of the music: AI "metallic" resonances, intermodulation distortion, digital aliasing, clicks. PHARMAKON must reduce them and must never increase any of them. If a version has less of every defect, it is better for every listener, whatever their personal threshold (componentwise / Pareto dominance).
- **Taste** — brightness, tonal balance, density. These belong to the author, so PHARMAKON keeps them within a small tolerance of the original instead of imposing its own "sound".

What the Clean Chain changes compared with Classic 3.1, measured on 14 AI tracks of different genres (techno, trance, pop, acoustic guitar, classical), all loudness-matched:

| | Classic 3.1 | Clean Chain 3.2 |
|---|---|---|
| Persistent AI resonances ("metallic" colouring) | left in place; old detector cut **musical notes** by 8–10 dB | removed only where they occur; notes untouched (0/12 false detections) |
| Added sharpness vs the original | +0.04…+0.08 acum on every track | ≈ 0 (−0.01…+0.01) |
| Added "air" 10–20 kHz / brilliance 5–10 kHz | +1.5…+2.0 dB / +0.3…+1.7 dB | +0.1…+0.6 dB / −0.3…+0.5 dB |
| Saturation distortion on music | −30…−38 dB, depending on how hot the source was rendered | −44 dB on every track (calibrated operating level) |
| Chain intermodulation (SMPTE test) | −24 dB | −33 dB |
| Dynamics (crest factor) | 11.5 dB | 12.8 dB |

Loudness, the True-Peak ceiling, mono low end and Sub-Sync are unchanged.

**Classic 3.1 switch.** The previous processing remains available bit-for-bit (`SOUND PROFILE → CLASSIC 3.1` in the console, or `classic_31: true` in the parameters). It is brighter and its saturation depends on the source level. Full engineering evidence: [`docs/DEV_NOTE_MATH_AUDIT_FIXES.md`](docs/DEV_NOTE_MATH_AUDIT_FIXES.md) (sections 14–19) and `bench/`.

---

## 3. ⚡ What's New in PHARMAKON 3.0 (Comparison with v2.0)

Compared to PHARMAKON 2.0, version 3.0 represents a major evolutionary leap from static single-track heuristics to **dynamic musical intelligence and transient-guarded mastering**:

1. **Limiter-Aware Transient-Guarded Sub-Sync (Local Guard)**:
   - In v2.0, stem phase alignment was calculated as a single global time-shift across the entire song. In complex arrangements, this static shift frequently overshot True-Peak limits or smeared percussive punch in dense passages.
   - In v3.0, **Local Guard** isolates every individual kick transient (e.g. 134 detected events in our *Vector Pulse* benchmark) and evaluates proposed micro-shifts against a **Virtual Micro-Limiter Cost Function**. If a shift risks transient distortion or excessive headroom loss, the engine executes an **Autonomous Acoustic Safe-Bypass (0 ms)**.
2. **Real-Time 4x Oversampling True-Peak Limiter Guard**:
   - Integrated polyphase brickwall ceiling, default **-0.3 dBTP** (4x-oversampled True-Peak per ITU-R BS.1770-4 Annex 2). For EBU R128 broadcast delivery and the -1 dBTP recommendation of Spotify / Apple Music, set the ceiling to **-1.0 dBTP**.
3. **PHARMAKON Track Intelligence Map**:
   - Automated 9-sector structural musical segmentation: **Intro, Drop, Groove, Development, Dense Middle, Interlude, Breakdown, Buildup, Outro**.
   - Musical bar and BPM awareness, dynamic crest factor measurement, sub-bass energy (<100 Hz), and per-section mastering verdicts.
   - **Interactive Section Inspector**: click any card or timeline segment in the GUI to open an enlarged high-resolution diagnostic card with intra-section kick onset mapping.
4. **Subjective Listening Verdict**:
   - Noticeably expanded 3D stereo stage with rock-solid centered sub-bass.
   - Tighter, punchier kick-bass definition without muddy drone.
   - Vocal formants and instrumental lines remain bright, open, and articulate with zero ear fatigue.
5. **Engineering Transparency & Multi-Genre Research Roadmap**:
   - **Current status**: Fully operational and stable in production, with current mathematical calibration benchmarked on high-energy club music (**Techno / EDM**).
   - **Where we are going next**: Actively extending automated genre heuristics across **Drum & Bass, Hip-Hop/Trap, Rock/Metal, and Ambient/Pop**, followed by genre-adaptive dynamic processing curves.
   - **Legacy PHARMAKON 2.0 LTS & Frozen Archive Policy**: For producers and engineers who prefer the established sound, workflow, or specific sonic character of version 2.0, **PHARMAKON v2.0.3 remains permanently available for download**. Please note that **version 2.0 is now a finalized, frozen archive**: it will receive no further DSP updates, patches, or feature expansions. All future engineering, mathematical research, and multi-genre developments will occur exclusively on PHARMAKON 3.0+.

---

## 4. DSP Core Innovations

### 🔬 1. Auto Spectral Antidote (Resonance Peak Detection)
Performs Welch Power Spectral Density FFT analysis and algorithmically isolates resonant whistling peaks via `scipy.signal.find_peaks` (e.g. 5307.9 Hz at +9.1 dB excess), automatically tuning notch center frequency and Q-factor.

### ⚡ 2. Dynamic De-Harshing Ducker (Anti-AI)
Unlike crude static EQ cuts that dull the entire performance, **PHARMAKON uses an envelope-following dynamic ducker** (5ms attack, 45ms release). It ducks the harsh band only in the precise milliseconds when resonant energy exceeds psychoacoustic comfort.

### 💨 3. Harmonic Air Exciter (>16 kHz Silk Synthesizer)
An authentic harmonic synthesizer that extracts program material from the 8–13 kHz donor band, creates polyphonic even and odd harmonics via asymmetric non-linear saturation, high-passes above 15.5 kHz, and injects pure silky air (16–22 kHz) into the mix.

### 🎯 4. Low-End Phase Alignment (Sub Sync for Stems)
When mastering stems (Drums + Bass + Vocals + Other), cross-correlation in the <100 Hz band estimates low-end phase offset and polarity within a bounded lag window to reduce destructive sub-bass cancellation. See research article: [Death in the Club](articles/04_death_in_the_club_sub_phase_cancellation.md) ([Original publication on X](https://x.com/LexGerek/status/2118355503122182427)).

### 🛡 5. 4x Polyphase True-Peak Limiter & OOM Streaming Chunking
A 4x polyphase oversampled lookahead limiter (`scipy.signal.resample_poly`) enforces zero inter-sample clipping across the master bus. Streaming chunking with raised-cosine crossfading prevents memory exhaustion (OOM) on long tracks and DJ sets.
- Default True-Peak Ceiling: -0.3 dBTP. Use -1.0 dBTP for EBU R128 broadcast delivery and streaming platform recommendations.

### 📊 6. ITU-R BS.1770-4 Integrated Loudness Metering
Integrated LUFS per ITU-R BS.1770-4: two-stage K-weighting (coefficients match the ITU 48 kHz table to machine precision and are derived exactly for any sample rate), 400 ms blocks with 75% overlap, -70 LKFS absolute / -10 LU relative gating.
- **Verified** against EBU Tech 3341 integrated-loudness test cases 1–5 (±0.1 LU) at 44.1 kHz and 48 kHz — see `tests/test_ebu_tech3341_compliance.py`.
- Scope: integrated loudness and 4x True-Peak only. Momentary / short-term loudness and Loudness Range (EBU Tech 3342) are not implemented, so PHARMAKON is not a full EBU R128 meter.

### 📼 7. 4x Polyphase Asymmetric Tape Saturation & 10 Hz DC-Blocker
Calibrated to Technical Whitepaper v2.6: combines 3.5 kHz HF pre-emphasis, 4x polyphase oversampling, global-asymptote scaled asymmetric `tanh` waveshaping (H2 = -38.0 dBc at 0 dBFS / 1 kHz; odd H3 dominates at high levels, even H2 below about -15 dBFS; aliasing <= -48 dBc), and a 10 Hz recursive one-pole DC-blocker (`|DC| < 1e-7` steady-state in `float32`).

### 🔒 8. Verified 24-Bit PCM_24 Export & Diagnostic Telemetry
Every rendered studio master, `RAW_SUM`, `DELTA_POISON`, and stem WAV is explicitly written as 24-bit `PCM_24` and verified post-export (`verify_wav_export`) for frame count, sample rate, channel layout, and subtype, backed by non-intrusive `pharmakon.dsp` diagnostic logging.

---

## 5. Monitoring Bay: A / B / Δ (Delta Residue)

Three click-free, phase-aligned auditioning modes:

| Button | Key | Mode | Function |
|---|:---:|---|---|
| **[A] RAW** | `A` | Untreated Track | Original AI file with harsh digital sibilance and ISP clipping (Ruby CRT beam). |
| **[B] MASTER** | `B` | PHARMAKON Master | Full analog-modeled master: cohesive sub-bass, warm tape glue, silky air (Emerald CRT beam). |
| **[Δ] DELTA** | `D` | Subtraction Bay | **Audition the raw null difference** ($\text{Raw} - \text{Master}$; note: `DELTA_POISON.wav` is exported without loudness gain-matching so overall level/saturation/width shifts are audible alongside extracted resonances, whereas spectral delta metrics apply RMS gain-matching). |

> **Pro Mastering Tip:**  
> Switch to **`[Δ] DELTA`** during playback. If you hear only the metallic whistle, harsh clicks, and muddy rumble - with no vocal fundamentals or harmonic body leaking through - **your master calibration is acoustically transparent**!

---

## 6. Visualizers & CRT Oscilloscopes

- **⚡ DUAL BEAMS (Key `1`):** Twin 60 FPS P1 green phosphor CRT oscilloscopes displaying RAW and MASTER simultaneously.
- **📺 SINGLE SCOPE (Key `2`):** Focused single-channel cathode-ray tube view.
- **📊 RTA SPECTRUM (Key `3`):** Real-time spectrum analyzer with 20 Hz – 20 kHz log grid and dB calibration.
- **🎯 DSP CURVES (Key `4`):** Interactive frequency response curves of dynamic filters and exciter.
- **🌊 WAVEFORM (Key `5`):** Full overview waveform with timeline scrubbers.
- **🧭 PHASE SCOPE (Key `6`):** **Lissajous Vector Goniometer** ($X = \text{Side}$, $Y = -\text{Mid}$) with 45° radar reticle and phase correlation meter ranging from **-1.0 (out of phase)** to **+1.0 (mono coherent)**.

---

## 7. Surgical Punch-In Caliper

Repair isolated defects (such as a screeched AI vocal note at 0:45) without altering the rest of your song:
1. Drag calipers directly on the waveform to select the damaged segment.
2. Adjust `IN` and `OUT` points (or click `+3s`, `+5s`).
3. Render applies a seamless **35ms raised-cosine equal-gain crossfade**.
4. **100% of the audio outside the calipers remains byte-for-byte untouched!**

---

## 8. Studio AI Presets

| Profile | Description | Factory Settings |
|---|---|---|
| **⚡ AUTO SCAN** | Automatic Welch PSD FFT resonance scanner | Dynamic peak search, adaptive Q-factor |
| **🟡 SUNO v3.5/v4** | Neural vocoder detox, high-frequency air synthesis | Notch: 5200 Hz, Exciter: 18%, Sub: 35 Hz |
| **🟣 UDIO 1.5** | Glassy harshness smoothing, 3D Mid/Side widening | Notch: 6100 Hz, Exciter: 14%, Tape: 1.06x |
| **🔴 CLUB PUNCH** | High-energy kick/bass density, EDM transient puncher | Mono < 140 Hz, Drum Punch: +35%, -0.1 dBFS |
| **⚪ AUDIOPHILE** | Transparent analog correction for acoustic & jazz | Subtle saturation, True-Peak: -0.5 dBFS |

---

## 9. Stem Separation: Built-In Fast DSP vs Dedicated AI Splitters (Demucs / UVR5)

PHARMAKON provides two streamlined workflows for stem mastering:

### 1. Autonomous Built-In Splitter (`🧬 SPLIT & STEM MASTER` button):
* **Technology:** Proprietary lightweight pure SciPy mathematical DSP (STFT Harmonic-Percussive Source Separation with Wiener soft masks and stereo coherence filtering). Since 3.3.1 a kick gate moves the kick from Bass to Drums; since 3.3.2 bass notes that start on a kick stay in Bass; since 3.3.4 the four stems add back to the mix exactly (see the [release notes](docs/releases/) for the measurements against Suno stems).
* **Advantages:** Zero downloads, no PyTorch or GPU required, runs on any laptop CPU. Isolates Drums transients, True-Mono Bass, Center Vocals, and Stereo Other.
* **Acoustic Limitation:** Pure spectral math cannot distinguish human vocal formants from heavily distorted lead guitars centered in the exact same mid-range.

### 2. High-Precision Studio Vocal Extraction (Recommended Open-Source AI Tools):
If your production demands surgically isolated acapellas free of centered guitar solos:
* 🔗 **[Meta AI Demucs](https://github.com/facebookresearch/demucs)** (by Alexandre Défossez, MIT License) — state-of-the-art deep neural separation distinguishing vocal timbres from instrument overtones.
* 🔗 **[Ultimate Vocal Remover GUI (UVR5)](https://github.com/Anjok07/ultimatevocalremovergui)** — the gold standard free open-source desktop application housing top MDX-Net, Demucs, and VR-Arch separation engines.

> **Studio Workflow:**  
> Separate your song in UVR5 or Demucs into 4 stems (`vocals.wav`, `drums.wav`, `bass.wav`, `other.wav`), place them in a folder, and click **`📁 BROWSE STEMS...`** in Section 01.  
> PHARMAKON will lock low-end kick/bass phase (**Sub Sync Alignment**), tame AI vocoder harshness, punch drum transients, and master through the analog console and 4x True-Peak limiter!

---

## 10. Studio Mastering Certificate & Export

1. **📄 OPEN FULL REPORT:** Opens an interactive HTML diagnostic report in your default browser with SVG spectrograms, LUFS/True-Peak metrics, and unique mastering serial number.
2. **📸 EXPORT PNG CARD:** Generates a studio quality certificate card via native Windows "Save As..." dialog.
3. **⬇ DOWNLOAD MASTER (.WAV):** Exports header-verified 24-bit `PCM_24` studio master WAV files with custom destination folder selection.
4. **⚡ DELTA POISON (.WAV):** Exports the isolated null-difference artifact residue (`Raw - Master`) in verified 24-bit `PCM_24` WAV format.
5. **📦 DOWNLOAD STEMS (.ZIP):** Packages all 4 separated or processed 24-bit `PCM_24` stems into a lossless studio archive.

<p align="center">
  <img src="assets/screenshots/mastering_certificate.png" width="720" alt="PHARMAKON Mastering Certificate PNG card for the Bronze Psalter demo: true-peak, loudness, antidote bands, diagnosis, track map and spectrum">
</p>
<p align="center"><sub>The PNG card from EXPORT PNG CARD for Demo 1 (Bronze Psalter): every line is a measurement on this file, before and after.</sub></p>

---

## 11. 🚀 Installation & Quick Start

### Option 1: Zero-Install Windows Package (Recommended for Producers & Creators)
> **No Python, no command-line, no compilers, no external libraries required.**

1. **Download & Extract:**  
   Download **[PHARMAKON_v3.3.5_Windows_Portable.zip](https://github.com/alex-gerek/PHARMAKON/releases/download/v3.3.5/PHARMAKON_v3.3.5_Windows_Portable.zip)** (80 MB). All versions are on the [Releases page](https://github.com/alex-gerek/PHARMAKON/releases); the frozen 2.0 line stays available as v2.0.3.  
   > *Important:* Right-click the downloaded `.zip` file and select **"Extract All..."** into a folder of your choice (e.g. `Downloads`, `Desktop`, or `C:\PHARMAKON`). Running directly from inside an unextracted zip runs in a temporary cache.

2. **Choose your installation method:**

   * **Method A: Graphical Setup Wizard (`Install_PHARMAKON.bat`)**  
     Double-click **`Install_PHARMAKON.bat`**.  
     - A dark-themed graphical installer opens.
     - **Destination Folder:** Select where to install (default: a `PHARMAKON` folder under `%LOCALAPPDATA%\Programs`, or browse to any custom folder on `C:`, `D:`, etc.).
     - **Desktop Shortcut:** Automatically creates a high-resolution Desktop shortcut with the custom studio gold icon.
     - **Start Menu:** Adds PHARMAKON to your Windows Start Menu.
     - Click **INSTALL PHARMAKON** - setup completes in under 3 seconds with zero admin prompts.

   * **Method B: Instant Desktop Shortcut (`Create_Desktop_Shortcut.bat`)**  
     If you prefer keeping the extracted folder right where it is (or on an external SSD/USB drive):  
     - Double-click **`Create_Desktop_Shortcut.bat`**.  
     - Instantly generates a PHARMAKON shortcut on your Windows Desktop pointing directly to this directory.

   * **Method C: Direct Standalone Launch**  
     - Double-click **`Start_Pharmakon.bat`** (or `Pharmakon.exe`).  
     - To cleanly stop the background engine when finished, double-click **`Stop_Pharmakon.bat`**.

3. **🔄 Smart Online Auto-Update (`AUTO-SYNC`):**  
   - On launch (or when clicking the header **`AUTO-SYNC v3.3.5`** status pill, which shows your installed version), PHARMAKON checks the Ed25519-signed GitHub `VERSION.json` for verified DSP & UI patches, syntax-validates them atomically into `_live_patches/`, and hot-mounts updates on the fly.  
   - **100% Offline Ready:** Remains completely standalone and functional with zero internet connection.

---

### Step-by-Step Studio Workflow:
1. **Launch Console:** Launch via the Desktop shortcut or `Start_Pharmakon.bat`. Your browser or desktop window will open to `http://127.0.0.1:7860`.
2. **Load Audio:** Drag and drop any Suno, Udio, or vocal track (WAV, MP3, FLAC, OGG) onto the drop zone, or click **Browse**.
3. **Select Processing Mode:**
   - **Execute Pro Surgical Master:** Runs full-mix de-harshing, dynamic resonance notch, tape saturation, stereo widening, and 4x True-Peak limiting.
   - **Split & Stem Master:** Separates the track into 4 stems (Vocals, Drums, Bass, Other), locks sub-bass mono phase, and masters each stem with custom dynamics.
4. **Inspect & Compare:**
   - Press `A` to listen to the raw track, `B` for the mastered result, or `D` (Delta) to audition solely the extracted digital artifacts and harshness.
   - Switch visualizers with keys `1` to `6` (Dual CRT, RTA Spectrum, Lissajous Phase Scope).
5. **Export Master:** Click **Download Master (.WAV)** to save your pristine 24-bit studio master, and export the official **Mastering Certificate** as an interactive HTML report or high-resolution PNG card.

---

### Option 2: For Developers & Source Build (Python 3.9+)

<details>
<summary><b>Expand source installation instructions</b></summary>

#### 1. Clone the repository
```bash
git clone https://github.com/alex-gerek/PHARMAKON.git
cd PHARMAKON
```

#### 2. Install dependencies
```bash
pip install -r requirements.txt
```

#### 3. Launch console
Double-click:
```text
Start_Pharmakon.bat
```
*(Or run in terminal: `python gui/server.py`)*

Open your browser at: 👉 **`http://127.0.0.1:7860`**

#### Demo audio
The repository keeps only the five demo files the app offers (`demo_audio/`, about 15 MB). The Bronze Psalter stems and the original stem downloads are in [`demo-sources.zip`](https://github.com/alex-gerek/PHARMAKON/releases/download/v3.3.2/demo-sources.zip) (31 MB, an extra download on the [v3.3.2 release](https://github.com/alex-gerek/PHARMAKON/releases/tag/v3.3.2)); unzip it into the repository root to restore them.

#### macOS / Linux
[![macOS & Linux](https://github.com/alex-gerek/PHARMAKON/actions/workflows/macos-linux.yml/badge.svg)](https://github.com/alex-gerek/PHARMAKON/actions/workflows/macos-linux.yml)

There is no packaged app for macOS or Linux; PHARMAKON runs from source with the full studio console. You need Python 3.9+ (macOS: [python.org](https://www.python.org/downloads/macos/) or `brew install python`; Linux: `python3` and `python3-venv`).

Download **[PHARMAKON_v3.3.5_macOS_Linux.zip](https://github.com/alex-gerek/PHARMAKON/releases/download/v3.3.5/PHARMAKON_v3.3.5_macOS_Linux.zip)** (34 MB) and unzip it. In Terminal type `cd ` (with a space), drag the unzipped `PHARMAKON` folder into the window, press Enter, then run the script. Or clone the repository:

```bash
git clone https://github.com/alex-gerek/PHARMAKON.git   # or the unzipped release folder
cd PHARMAKON
bash scripts/run_mac_linux.sh          # opens the console in your browser
bash scripts/run_mac_linux.sh --stop   # stops it
bash scripts/run_mac_linux.sh "My Track.wav"   # command-line mastering of a file or stems folder
```

The first start creates a private Python environment in `PHARMAKON/.venv` (nothing is installed system-wide). Signed updates arrive through the same built-in updater as on Windows. On macOS you can also double-click `scripts/PHARMAKON.command` (the first time: right-click → Open). File dialogs use the system pickers on macOS; on Linux they need `python3-tk` or `zenity`, otherwise paste the path or drag the file in.

Every push is checked on macOS and Ubuntu by GitHub Actions: the full test suite, then this script starts the console and masters both bundled demos through the same API the browser uses (Demo 1 gives the same −0.46 dBTP / −11.54 LUFS as on Windows). Real-world reports from Mac and Linux users are welcome in Issues.

#### 4. Run DSP regression & benchmark suites
```bash
pytest -v
python tests/hunter_bench/run_hunter_bench.py
```

</details>

### Studio Hotkeys:
* `Space` — Play / Pause
* `A` — Monitor RAW
* `B` — Monitor MASTER
* `D` — Monitor DELTA (Isolated poison)
* `1` ... `6` — Switch Scopes (Dual, Single, RTA, DSP, Wave, Phase Scope)
* `L` — Loop 5-second region
* `Escape` — Clear surgical calipers

---

## 12. Engineering Guides, Monographs & White Papers

### 📚 Guides
Architectural and operational documentation for producers, audio engineers, and AI creators:
- [🔬 **PHARMAKON 3.0 Architectural Blueprint: Limiter-Aware Sub-Sync, Track Intelligence Map & True-Peak Ceiling Guard** (PHARMAKON_3_ARCHITECTURAL_GUIDE.md)](docs/PHARMAKON_3_ARCHITECTURAL_GUIDE.md)  
  *Micro-transient phase alignment, Virtual Micro-Limiter cost function, 9-sector macro segmentation, and subjective listening evaluation.*
- [📖 **The Definitive Guide to Stem Mastering AI Music** (STEM_MASTERING_GUIDE.md)](docs/STEM_MASTERING_GUIDE.md)  
  *4-stem Wiener decomposition, sub-bass Linkwitz-Riley LR4 mono-locking, resolving kick-bass phase clashes, and streaming loudness targets.*
- [🔬 **Neural Audio Detox: AI Audio Restoration Workflow** (AI_AUDIO_RESTORATION_WORKFLOW.md)](docs/AI_AUDIO_RESTORATION_WORKFLOW.md)  
  *Root cause analysis of Suno & Udio metallic whistle, ballistic resonance ducking @ 5.2 kHz, asymmetric Studer A800 tape saturation, and reading the Spectral Diagnosis Certificate.*

### Monographs & white papers
Mathematical proofs, transfer functions, and AES/IEEE calibrations are documented in [`articles/`](articles/):
* [01. Why Equalizers Cannot Cure AI Audio: The Physics of Dead Air Above 16 kHz](articles/01_why_equalizers_cannot_cure_ai_audio.md)
* [02. Spectral Geometry vs Gigabyte Weights: Fast Deterministic DSP for Vocal Isolation](articles/02_neural_weights_vs_wiener_estimation.md)
* [03. Beyond tanh: Engineering Asymmetric Saturation for Digital Audio](articles/03_magnetic_tape_physics_and_tanh_saturation.md) ([PDF Whitepaper](docs/PHARMAKON_Saturation_Whitepaper.pdf))
* [04. Death in the Club: A Kick, a Bassline, and a Phase Problem That Refuses to Die](articles/04_death_in_the_club_sub_phase_cancellation.md) ([Original publication on X](https://x.com/LexGerek/status/2118355503122182427))
* [05. The Peak Your Meter Never Shows: Inter-Sample Overs, Lossy Codecs and a Limiter That Leaves the Music Alone](articles/05_intersample_peaks_and_4x_oversampling.md)
* [06. From Python to C++20: Architecting the Real-Time DSP Engine of PHARMAKON PRO](articles/06_from_python_to_cxx20_architecting_pharmakon_pro.md)
* [07. Who Put Plastic in My Music? Hunting Down the Math Behind a Cleaner Sound](articles/07_who_put_plastic_in_my_music.md) ([Original publication on X](https://x.com/LexGerek/status/2120167917488676895))
* [08. Two Mistakes Can Sound Right](articles/08_two_mistakes_can_sound_right.md) ([Original publication on X](https://x.com/LexGerek/status/2124566669762683097))

---

## 13. Real-Time DAW Plugin: PHARMAKON PRO
Looking for zero-latency, sample-accurate DAW integration?

**PHARMAKON PRO** is the commercial real-time C++20 DAW plugin (VST3, AU, CLAP, Standalone) built on JUCE 8 with dual 60 FPS vector CRT displays, 45-degree Lissajous phase goniometer, and AVX2-accelerated DSP for Ableton Live, Cockos REAPER, FL Studio, Logic Pro, and Cubase.
* Architecture white paper: [Article 06: From Python to C++20](articles/06_from_python_to_cxx20_architecting_pharmakon_pro.md)

---

## 14. Author & License
Conceived and engineered by **Lex Gerek**  
* X / Twitter: [@LexGerek](https://x.com/LexGerek)

* GitHub: [@alex-gerek](https://github.com/alex-gerek)  

Released under the **MIT License**. Free for personal, commercial, and studio use.
