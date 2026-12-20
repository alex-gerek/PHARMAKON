# PHARMAKON 3.3.3 — macOS & Linux, an Honest Δ, Safer Updates

**Release date:** 2026-12-20

An update on top of 3.3.2. The mastering sound is unchanged: Demo 1 (Bronze Psalter) still masters to −0.46 dBTP / −11.54 LUFS, the same on Windows, macOS and Linux.

## macOS and Linux

- **Full studio console from source on macOS and Linux.** `bash scripts/run_mac_linux.sh` creates a private Python environment inside the folder, installs the libraries, starts the console and opens it in the browser. `--stop` stops it. Native file and folder dialogs on macOS, Finder for "open report" and "reveal". Checked on every push on macOS and Ubuntu (GitHub Actions: tests, the real start script, both demos mastered through the console API) and on a real MacBook Air.
- **Updates on macOS work without "Install Certificates".** Python from python.org on macOS has no HTTPS trust store until that script is run, so update checks failed as "offline". The updater now uses the certifi bundle on every platform.

## Δ (the difference you hear)

- **Δ is a sample-exact null, matched in loudness.** It used to subtract the original and master players in the browser, which run milliseconds apart, and add +6 dB: on Demo 1 that played at about −1.4 LUFS, louder than both tracks. Δ is now `DELTA_POISON.wav` = original − master matched to the original's integrated loudness, played in step with the master. On Demo 1: −24 LUFS, i.e. what the master really removed or added.
- **Listening boost on the Δ monitor only:** +12 dB behind a limiter, so the quiet difference is audible. The WAV on disk stays at unity.

## Console

- Only the **report** link under each scope opens the Mastering Report (a click on the empty side of the strip opened it by mistake).
- The source icon shows ✅ when no defect is measured, ⚠️ / ❌ otherwise; picking a new file clears the previous track's verdict, so no stale ✅ appears before processing.

## Security and robustness

- Live patches mount only with a valid Ed25519 signature on the manifest, not only matching file hashes.
- The console rejects `Origin: null` and tokens in the URL; stopping the console needs the session token (launchers from 3.3.2 and older can still stop it).
- The track name is escaped in the HTML report and the in-app report window.
- True-peak measurement works in blocks, without full-length 4× copies (less memory on long tracks).
- Stems: a clear error on an empty stem set.

## Installer

- The Windows installer and shortcut tool show the version from the signed manifest instead of "3.2". New installs go to `Programs\PHARMAKON`; an existing `PHARMAKON 3.2` folder is updated in place, and its old shortcuts are replaced.

## Upgrade

- **Windows, installed 3.x:** the built-in updater offers 3.3.3 (signed manifest, Ed25519). Portable: download `PHARMAKON_v3.3.3_Windows_Portable.zip` and unzip.
- **macOS / Linux:** download `PHARMAKON_v3.3.3_macOS_Linux.zip`, unzip, then in Terminal: `cd ` + drag the folder in + Enter, then `bash scripts/run_mac_linux.sh`. Needs Python 3.9+ (python.org or Homebrew). Later updates arrive through the same signed updater.
