# PHARMAKON 3.3.4 — Stems That Add Up

**Release date:** 2026-12-20

A small update on top of 3.3.3. Engineering record: DEV_NOTE_MATH_AUDIT_FIXES.md, note 47.

## Stems

- **The four stems of the split now add back to the mix exactly.** Each time-frequency cell of the mix is shared between Drums, Bass, Vocals and Other with shares that sum to 1 (a point on the simplex). Before, the stems held the mix plus 15 % of the vocal stem, and the wide low end (stereo below 150 Hz) went to no stem: the sum missed the mix by only 23 dB on average over 16 tracks. Now it matches to float precision.
- **Separation quality unchanged:** SI-SDR against Suno stems is the same on all 16 tracks and all four buses.
- **Split-and-master keeps the balance of the original mix.** It sums the stems at unity, so the centre / voice part was about 1.2 dB too loud; on instrumentals that part holds the centred lead instruments. Demo 1: −0.46 dBTP / −11.25 LUFS.

## Upgrade

Installed 3.x copies (Windows, and macOS / Linux run from source) update through the built-in updater (signed manifest, Ed25519). Downloads: `PHARMAKON_v3.3.4_Windows_Portable.zip`, `PHARMAKON_v3.3.4_macOS_Linux.zip`.
