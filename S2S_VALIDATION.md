# Sub-seasonal and medium-range forecast validation

Independent validation of every weather-forecast configuration joined to the seasonal forecast for the Kenya Short
Rains (`scripts/blend_subseasonal.py`, `scripts/forecast_runs.py`) and of the sub-seasonal crop application
(`crop_engine/hindcast_s2s.py`), against CHIRPS, with explicit verdicts. Made with `scripts/validate_s2s.py`
(scores and verdict rules in `scripts/s2s_skill.py`, tests in `crop_engine/tests/test_s2s_validation.py`). Results:
`outputs/verification/s2s_validation.json` (not committed). Verdicts: `config/s2s_verification.json` (committed,
small): `forecast_runs.py` puts each source's verdict in `backend/forecast_runs/index.json` ("verification") and
`crop_engine/dashboard.py` in the Crop outlook tab's `index.json` runs and `skill.json` ("s2s" "verdicts"); the
Forecast tab's Sub-seasonal / Medium-range view and the Crop outlook tab show the label beside the Experimental notes.
Without the file every reader works as before.

Made 5 Dec 2026, CHIRPS to 30 Nov 2026. Updated 6 Dec 2026: ECMWF ENS days 1-15 (s2s-ecmwf, mr-ecmwf_ens_median)
are now bias-corrected with the extended-range reforecasts, as the extended range is (`ens` below), and their
verdicts follow; the real-time scores are still those of the runs made with the earlier provisional correction.

## Verdicts

| Source (forecast run) | Status | Rain skill shown (Short Rains area) | Evidence |
|---|---|---|---|
| `s2s-ecmwf` ECMWF ENS + extended range | partly verified (proxy) | weeks 1-3 (and the fortnight weeks 3-4); weeks 1-2 (ENS with the reforecast correction) judged on the extended-range reforecasts; not weeks 4-6 | ECMWF extended-range reforecasts 2006-2025, 7 starts, leave-one-year-out |
| `s2s-gefs` NOAA GEFS 35-day | experimental | none | GEFSv12 reforecasts 2000-2019, 20 starts near 1 Nov, 5 members |
| `mr-ecmwf_ens_median` ECMWF ENS | verified (proxy) | weeks 1-2 (with the reforecast correction, on the same model's extended-range reforecasts) | as s2s-ecmwf (proxy) |
| `mr-ecmwf_ifs025`, `mr-gfs_global`, `mr-gem_global`, `mr-icon_global`, `mr-ukmo_global_deterministic_10km` | experimental | none tested (no reforecasts) | this season's runs only |
| Crop outlook of `s2s-ecmwf` (AquaCrop, rule 1) | per site, crop and start (below) | the 46-day rain adds skill over the observations alone in 8 of 36 cells (Genco Tana River 5 of 6) | crop hindcast with the ECMWF reforecasts 2006-2025 |

A run whose days were corrected provisionally gets the verdict of that correction (`variants` in
`config/s2s_verification.json`, picked per run from its `bias_correction` by `s2s_skill.run_verification`): the runs
built before 6 Dec 2026 (ENS provisional: s2s-ecmwf partly verified, week 3; mr-ecmwf_ens_median experimental) and any
run with no reforecast model-version date within 7 days of its date (the dates on disk, 1 Oct - 17 Nov, cover runs of
24 Sep - 24 Nov; later runs, such as those of December 2026, are corrected provisionally throughout and are
experimental).

Key results:
- **The reforecast bias correction is what makes the extended range skilful.** Corrected as the blend corrects it
  (`bc`), the ECMWF extended range beats climatology in weeks 1, 2 and 3 (RPSS 0.17, 0.17, 0.08; lower 90% bounds
  0.06, 0.10, 0.02) and in the fortnight weeks 3-4 (0.12); from week 4 its tercile forecasts are no better than
  climatology (RPSS 0.00, -0.03, -0.07), although the CRPSS stays above 0 to week 4 and in weeks 5-6. Raw, the same
  forecasts discriminate as well (ROC area 0.78 week 1) but are worse than climatology from week 3 (RPSS -0.13 to
  -0.17): their amounts are biased and their spread too narrow.
- **ECMWF ENS days 1-15 now take the reforecast mapping, which is skilful in weeks 1-2; the provisional correction
  they had before shows no skill.** Applied to the same reforecasts' weeks 1-2, the SEAS5 mapping (`prov`) gives RPSS
  0.07 (-0.04 to 0.17) and 0.02 (-0.08 to 0.11) and CRPSS 0.00; the reforecast mapping as ENS now gets it (`ens`:
  leads 1-15 with the extended-range reforecasts, ENS first taken at their 1.5 deg grid points) gives RPSS 0.17 (0.06
  to 0.26) and 0.17 (0.10 to 0.24) and CRPSS 0.22 and 0.19. With it, s2s-ecmwf has skill shown in weeks 1-3 and
  mr-ecmwf_ens_median in weeks 1-2, both on the extended-range reforecasts standing in for ENS (proxy). GEFS and the
  deterministic medium-range models keep the provisional mapping.
- **GEFS**: no lead week is skilful, raw or with the provisional correction (week 2 RPSS 0.07, -0.06 to 0.20; week 3
  worse than climatology). With 5 members the tercile probabilities are coarse, which lowers the RPSS (the CRPSS is
  not affected and is not skilful either).
- **One season of real-time runs** (below) is reported for every source but cannot give a verdict.

## Results

### ECMWF extended range (reforecasts 2006-2025), Short Rains (OND) mask

Weekly totals, 7 start dates (1 Oct - 17 Nov) x 20 years x 757 cells; 90% intervals over years. `n` = years /
samples (year x start x cell). The Kenya land mask (842 cells) gives the same verdicts (values within 0.04).

Corrected as the blend corrects it (`bc`, leave-one-year-out):

| Lead | Verdict | RPSS | CRPSS | ROC below | ROC above | Corr. area mean | Rel. slope above | n |
|---|---|---|---|---|---|---|---|---|
| 1 | skilful | 0.17 (0.06 to 0.26) | 0.22 (0.15 to 0.28) | 0.78 (0.74 to 0.81) | 0.82 (0.79 to 0.85) | 0.88 (0.83 to 0.92) | 0.753 | 20 / 105980 |
| 2 | skilful | 0.17 (0.10 to 0.24) | 0.19 (0.13 to 0.25) | 0.75 (0.71 to 0.78) | 0.79 (0.75 to 0.81) | 0.76 (0.64 to 0.84) | 0.797 | 20 / 105980 |
| 3 | skilful | 0.08 (0.02 to 0.14) | 0.12 (0.06 to 0.17) | 0.70 (0.66 to 0.73) | 0.72 (0.68 to 0.76) | 0.62 (0.48 to 0.71) | 0.696 | 20 / 105980 |
| 4 | not skilful | -0.00 (-0.05 to 0.04) | 0.07 (0.02 to 0.11) | 0.63 (0.60 to 0.66) | 0.66 (0.62 to 0.69) | 0.51 (0.33 to 0.61) | 0.574 | 20 / 105980 |
| 5 | not skilful | -0.03 (-0.09 to 0.04) | 0.05 (-0.00 to 0.09) | 0.60 (0.55 to 0.65) | 0.64 (0.59 to 0.68) | 0.42 (0.23 to 0.51) | 0.547 | 20 / 105980 |
| 6 | not skilful (worse than climatology) | -0.07 (-0.12 to -0.01) | 0.04 (-0.01 to 0.09) | 0.59 (0.55 to 0.62) | 0.61 (0.56 to 0.66) | 0.43 (0.18 to 0.55) | 0.458 | 20 / 105980 |
| 3-4 | skilful | 0.12 (0.04 to 0.20) | 0.15 (0.08 to 0.21) | 0.71 (0.66 to 0.76) | 0.74 (0.69 to 0.78) | 0.69 (0.55 to 0.77) | 0.763 | 20 / 105980 |
| 5-6 | not skilful | 0.00 (-0.07 to 0.08) | 0.08 (0.01 to 0.15) | 0.64 (0.58 to 0.69) | 0.64 (0.58 to 0.69) | 0.52 (0.26 to 0.64) | 0.571 | 20 / 105980 |

Raw (no correction):

| Lead | Verdict | RPSS | CRPSS | ROC below | ROC above | Corr. area mean | Rel. slope above | n |
|---|---|---|---|---|---|---|---|---|
| 1 | not skilful | 0.00 (-0.10 to 0.11) | 0.05 (-0.05 to 0.12) | 0.71 (0.68 to 0.74) | 0.78 (0.75 to 0.80) | 0.88 (0.82 to 0.92) | 0.553 | 20 / 105980 |
| 2 | not skilful | -0.05 (-0.15 to 0.05) | 0.02 (-0.07 to 0.10) | 0.68 (0.65 to 0.71) | 0.74 (0.70 to 0.76) | 0.79 (0.68 to 0.86) | 0.52 | 20 / 105980 |
| 3 | not skilful (worse) | -0.13 (-0.23 to -0.03) | -0.03 (-0.11 to 0.04) | 0.64 (0.61 to 0.67) | 0.69 (0.65 to 0.72) | 0.65 (0.51 to 0.73) | 0.453 | 20 / 105980 |
| 4 | not skilful (worse) | -0.17 (-0.24 to -0.09) | -0.05 (-0.12 to -0.00) | 0.60 (0.57 to 0.62) | 0.63 (0.60 to 0.66) | 0.54 (0.39 to 0.62) | 0.346 | 20 / 105980 |
| 5 | not skilful (worse) | -0.14 (-0.21 to -0.07) | -0.04 (-0.08 to 0.00) | 0.57 (0.54 to 0.61) | 0.62 (0.59 to 0.65) | 0.48 (0.28 to 0.57) | 0.357 | 20 / 105980 |
| 6 | not skilful (worse) | -0.15 (-0.21 to -0.08) | -0.04 (-0.08 to 0.00) | 0.57 (0.54 to 0.60) | 0.60 (0.57 to 0.63) | 0.46 (0.27 to 0.57) | 0.311 | 20 / 105980 |

Weeks 1-2 as ENS days 1-15 are corrected since 6 Dec 2026 (`ens`: ENS at the reforecasts' 1.5 deg points, then the
reforecast mapping by lead from the run date; on the reforecasts, already at those points, the members are `bc`'s at
leads 1-14, so the scores are `bc`'s):

| Lead | Verdict | RPSS | CRPSS | ROC below | ROC above | Corr. area mean | Rel. slope above | n |
|---|---|---|---|---|---|---|---|---|
| 1 | skilful | 0.17 (0.06 to 0.26) | 0.22 (0.15 to 0.28) | 0.78 (0.74 to 0.81) | 0.82 (0.79 to 0.85) | 0.88 (0.83 to 0.92) | 0.753 | 20 / 105980 |
| 2 | skilful | 0.17 (0.10 to 0.24) | 0.19 (0.13 to 0.25) | 0.75 (0.71 to 0.78) | 0.79 (0.75 to 0.81) | 0.76 (0.64 to 0.84) | 0.797 | 20 / 105980 |

Weeks 1-2 with the provisional correction (`prov`, the SEAS5 mapping ENS had before 6 Dec 2026 and GEFS and the
medium-range models still get):

| Lead | Verdict | RPSS | CRPSS | ROC below | ROC above | Corr. area mean | Rel. slope above | n |
|---|---|---|---|---|---|---|---|---|
| 1 | not skilful | 0.07 (-0.04 to 0.17) | -0.00 (-0.14 to 0.11) | 0.75 (0.71 to 0.79) | 0.79 (0.76 to 0.82) | 0.88 (0.81 to 0.92) | 0.613 | 20 / 105980 |
| 2 | not skilful | 0.02 (-0.08 to 0.11) | -0.01 (-0.15 to 0.11) | 0.71 (0.67 to 0.74) | 0.75 (0.71 to 0.78) | 0.79 (0.68 to 0.87) | 0.579 | 20 / 105980 |

All the configurations are overconfident (reliability slopes 0.3-0.8 < 1); the reforecast mapping is the least
(0.75-0.80 in weeks 1-2).

### NOAA GEFSv12 (reforecasts 2000-2019), Short Rains mask

The Wednesday 00 UTC run nearest 1 Nov of each year (GEFSv12 runs to day 35 on Wednesdays only), members c00 and
p01-p04, `scripts/fetch_gefs_reforecast.py` (about 23 MB per member and start from AWS; 100 member runs). Weekly
totals, 20 starts x 757 cells.

| Lead | Provisional correction (as the blend): verdict, RPSS | CRPSS | ROC above | Corr. area mean | Raw: RPSS | n |
|---|---|---|---|---|---|---|
| 1 | not skilful, -0.03 (-0.20 to 0.13) | -0.11 (-0.33 to 0.07) | 0.73 (0.67 to 0.79) | 0.76 (0.51 to 0.92) | -0.07 (-0.24 to 0.07) | 20 / 15140 |
| 2 | not skilful, 0.07 (-0.06 to 0.20) | 0.08 (-0.13 to 0.23) | 0.74 (0.68 to 0.80) | 0.80 (0.64 to 0.91) | 0.01 (-0.11 to 0.13) | 20 / 15140 |
| 3 | not skilful (worse), -0.22 (-0.32 to -0.12) | -0.21 (-0.35 to -0.09) | 0.56 (0.51 to 0.61) | 0.03 (-0.18 to 0.30) | -0.23 (-0.33 to -0.12) | 20 / 15140 |
| 4 | not skilful, -0.07 (-0.19 to 0.06) | 0.05 (-0.10 to 0.16) | 0.65 (0.56 to 0.72) | 0.74 (0.54 to 0.86) | -0.06 (-0.19 to 0.07) | 20 / 15140 |
| 5 | not skilful (worse), -0.17 (-0.26 to -0.09) | -0.11 (-0.26 to 0.02) | 0.56 (0.51 to 0.62) | 0.29 (-0.10 to 0.69) | -0.15 (-0.23 to -0.07) | 20 / 15140 |
| 3-4 | not skilful, -0.12 (-0.26 to 0.03) | -0.07 (-0.27 to 0.07) | 0.64 (0.56 to 0.71) | 0.57 (0.29 to 0.76) | -0.10 (-0.24 to 0.03) | 20 / 15140 |

One start a year and 5 members: half the ECMWF sample's information, so its intervals are about twice as wide.

### Real time, Short Rains 2026 (one season: an indication, never a verdict)

208 of the 285 runs on disk rebuilt and scored against CHIRPS to 30 Nov (77 not scored: 22 GEFS runs whose input
was deleted, and 55 runs too recent for a whole window of their forecast days to be observed). OND mask; CRPSS and
RPSS against the CHIRPS 1993-2025 climatology, CRPSS also against the parent SEAS5 run on the same days; 90%
intervals over calendar weeks (too narrow: consecutive runs overlap).

| Source | Window | Runs | Weeks | CRPSS vs clim | RPSS vs clim | CRPSS vs parent | ROC above | Runs better than parent (CRPS) |
|---|---|---|---|---|---|---|---|---|
| s2s-ecmwf | d1-5 | 31 | 6 | 0.06 (-0.20 to 0.21) | 0.28 (0.10 to 0.47) | 0.09 (-0.08 to 0.23) | 0.89 | 18 of 31 |
| s2s-ecmwf | d6-10 | 26 | 5 | 0.14 (-0.04 to 0.26) | 0.15 (-0.00 to 0.32) | 0.19 (0.12 to 0.30) | 0.86 | 21 of 26 |
| s2s-ecmwf | week 2 | 22 | 5 | 0.08 (-0.07 to 0.17) | 0.10 (-0.10 to 0.29) | 0.11 (0.06 to 0.19) | 0.83 | 15 of 22 |
| s2s-ecmwf | week 3 | 15 | 4 | 0.09 (0.06 to 0.15) | 0.07 (-0.03 to 0.14) | 0.08 (-0.02 to 0.26) | 0.70 | 11 of 15 |
| s2s-ecmwf | week 4 | 9 | 3 | 0.14 (0.07 to 0.18) | 0.12 (0.06 to 0.14) | 0.26 (0.17 to 0.30) | 0.58 | 9 of 9 |
| mr-ecmwf_ens_median | d1-5 | 30 | 6 | 0.04 (-0.24 to 0.22) | 0.30 (0.11 to 0.48) | 0.07 (-0.12 to 0.24) | 0.90 | 18 of 30 |
| mr-ecmwf_ens_median | d6-10 | 25 | 5 | 0.07 (-0.14 to 0.21) | 0.11 (-0.01 to 0.23) | 0.14 (0.02 to 0.27) | 0.85 | 19 of 25 |
| s2s-gefs | d1-5 | 5 | 2 | 0.49 (-0.06 to 0.61) | 0.61 (0.26 to 0.69) | 0.56 (0.03 to 0.67) | 0.29 | 5 of 5 |
| mr-ecmwf_ifs025 | d1-5 | 30 | 6 | -0.47 (-0.83 to -0.22) | 0.05 (-0.23 to 0.33) | -0.43 (-0.64 to -0.19) | 0.81 | 6 of 30 |
| mr-gfs_global | d1-5 | 30 | 6 | -0.47 (-0.69 to -0.24) | 0.04 (-0.20 to 0.29) | -0.43 (-0.61 to -0.12) | 0.78 | 8 of 30 |
| mr-icon_global | d1-5 | 28 | 6 | -0.23 (-0.34 to -0.04) | 0.18 (-0.07 to 0.41) | -0.20 (-0.37 to 0.07) | 0.82 | 10 of 28 |
| mr-ukmo_global_deterministic_10km | d1-5 | 27 | 6 | -0.58 (-0.84 to -0.26) | 0.09 (-0.18 to 0.32) | -0.56 (-0.83 to -0.14) | 0.82 | 6 of 27 |
| mr-gem_global | d1-5 | 27 | 6 | -1.14 (-1.78 to -0.79) | -0.11 (-0.42 to 0.17) | -1.09 (-1.53 to -0.78) | 0.76 | 2 of 27 |
| parent (SEAS5) | d1-5 | 32 | 6 | -0.03 (-0.14 to 0.06) | 0.03 (-0.08 to 0.13) | - | 0.65 | - |
| parent (SEAS5) | week 3 | 15 | 4 | 0.01 (-0.16 to 0.09) | 0.03 (-0.11 to 0.18) | - | 0.64 | - |

Every window of every source, with the reliability and the Kenya-land scores, is in the JSON and in
`outputs/verification/s2s_validation_tables.md`.

Rule-1 onset (cells of the Short Rains mask whose observed onset came on or after the run date; mean absolute
error in days of the members' median onset):

| Source | Runs | Cells (run x cell) | MAE forecast | MAE parent | Runs better |
|---|---|---|---|---|---|
| mr-ecmwf_ens_median | 13 | 689 | 5.5 | 7.1 | 10 of 13 |
| s2s-ecmwf | 14 | 686 | 6.5 | 7.0 | 9 of 14 |
| mr-ukmo_global_deterministic_10km | 10 | 532 | 6.7 | 7.5 | 5 of 10 |
| mr-ecmwf_ifs025 | 13 | 689 | 6.9 | 7.1 | 7 of 13 |
| mr-gem_global | 11 | 547 | 8.3 | 7.5 | 4 of 11 |
| mr-icon_global | 11 | 547 | 8.8 | 7.5 | 3 of 11 |
| mr-gfs_global | 13 | 689 | 10.5 | 7.1 | 3 of 13 |

Reading: this season the ECMWF-based runs (s2s-ecmwf, mr-ecmwf_ens_median) beat their parent SEAS5 run at every
window (CRPSS vs parent 0.07 to 0.26; lower bound above 0 from days 6-10) and in onset timing, consistent with the
reforecast evidence for the extended range. Their week 1-2 scores are better here than the reforecast proxy of
ENS's provisional correction suggests; one season cannot settle that. These runs had ENS's provisional correction;
the real-time part was not rerun with the reforecast correction (rerun it at the end of the season: the December runs
fall outside the reforecast dates and keep the provisional correction anyway). The deterministic models discriminate wet
from dry (ROC 0.76-0.82) but, as one forecast copied into all 25 members, have no spread and score far worse than
climatology and the parent in CRPS; only ICON and UKMO come close to the parent's onset timing. GEFS has only 5
scorable runs (2 calendar weeks, late November): its high scores and low ROC come from too few cases to read.

### Sub-seasonal crop hindcast (AquaCrop, Agri rule 1, 2006-2025)

Does the 46-day rain of the ECMWF extended range improve the crop outlook over the observations alone?
`r` = rank correlation of the members' median yield with the yield grown in the observed weather, forecast vs
observations only (0 where every observations-only member has the same median yield: it ranks nothing); `diff` =
forecast minus observations only, 90% paired bootstrap interval over the 20 years.

| Site | Crop | 1 Oct | 17 Oct | 1 Nov |
|---|---|---|---|---|
| El Karama | early maize | skilful, no added skill shown: r 0.60 vs 0.60, diff -0.00 (-0.27 to 0.28) | skilful, no added skill shown: r 0.50 vs 0.55, diff -0.05 (-0.40 to 0.28) | skilful, no added skill shown: r 0.68 vs 0.61, diff 0.07 (-0.13 to 0.33) |
| El Karama | sorghum | skilful, no added skill shown: r 0.62 vs 0.61, diff 0.01 (-0.30 to 0.31) | skilful, no added skill shown: r 0.45 vs 0.61, diff -0.16 (-0.56 to 0.18) | skilful, no added skill shown: r 0.70 vs 0.61, diff 0.09 (-0.15 to 0.46) |
| Genco Maralal | early maize | skilful, no added skill shown: r 0.63 vs 0.74, diff -0.11 (-0.31 to 0.00) | skilful, no added skill shown: r 0.70 vs 0.75, diff -0.05 (-0.38 to 0.27) | skilful, no added skill shown: r 0.79 vs 0.70, diff 0.10 (-0.07 to 0.38) |
| Genco Maralal | sorghum | skilful, no added skill shown: r 0.54 vs 0.68, diff -0.14 (-0.49 to 0.10) | skilful, no added skill shown: r 0.78 vs 0.79, diff -0.02 (-0.44 to 0.31) | skilful, no added skill shown: r 0.71 vs 0.71, diff -0.00 (-0.17 to 0.19) |
| Genco Tana River | early maize | **adds skill**: r 0.66 vs -0.15, diff 0.80 (0.37 to 1.18) | **adds skill**: r 0.69 vs -0.14, diff 0.83 (0.42 to 1.19) | **adds skill**: r 0.68 vs 0.34, diff 0.34 (0.03 to 0.70) |
| Genco Tana River | sorghum | **adds skill**: r 0.58 vs -0.08, diff 0.66 (0.30 to 0.98) | **adds skill**: r 0.65 vs -0.07, diff 0.72 (0.31 to 1.05) | skilful, no added skill shown: r 0.62 vs 0.39, diff 0.23 (-0.06 to 0.62) |
| KALRO Kiboko | early maize | no skill shown: r -0.15 vs -0.07, diff -0.09 (-0.62 to 0.51) | skilful, no added skill shown: r 0.44 vs -0.07, diff 0.51 (-0.19 to 1.07) | no skill shown: r 0.27 vs 0.23, diff 0.03 (-0.49 to 0.57) |
| KALRO Kiboko | sorghum | no skill shown: r -0.36 vs -0.12, diff -0.23 (-0.60 to 0.15) | skilful, no added skill shown: r 0.44 vs -0.12, diff 0.57 (-0.12 to 1.12) | no skill shown: r 0.28 vs 0.19, diff 0.09 (-0.46 to 0.62) |
| Kapiti | early maize | no skill shown: r -0.19 vs 0.00, diff -0.19 (-0.32 to 0.00) | **adds skill**: r 0.49 vs 0.00, diff 0.49 (0.06 to 0.82) | no skill shown: r 0.24 vs 0.00, diff 0.24 (-0.21 to 0.62) |
| Kapiti | sorghum | no skill shown: r 0.13 vs 0.20, diff -0.07 (-0.64 to 0.53) | no skill shown: r 0.40 vs 0.20, diff 0.20 (-0.18 to 0.59) | no skill shown: r 0.12 vs -0.06, diff 0.18 (-0.45 to 0.76) |
| Livemo Memerush | early maize | no skill shown: r 0.35 vs 0.00, diff 0.35 (0.00 to 0.61) | no skill shown: r 0.31 vs 0.00, diff 0.31 (-0.16 to 0.72) | **adds skill**: r 0.39 vs 0.00, diff 0.39 (0.02 to 0.75) |
| Livemo Memerush | sorghum | no skill shown: r 0.37 vs 0.00, diff 0.37 (0.00 to 0.64) | no skill shown: r 0.33 vs 0.00, diff 0.33 (-0.11 to 0.75) | **adds skill**: r 0.44 vs 0.00, diff 0.44 (0.09 to 0.77) |

36 cells: adds skill 8, skilful but no added skill shown 15, no skill shown 13. The forecast's failure Brier skill
score and ROC area, and their differences, are in the JSON; the failure BSS difference is above 0 (lower bound) only
at Genco Tana River on 1 and 17 Oct, and below 0 at Kapiti (early maize 1 Oct and 1 Nov, sorghum 1 Nov: the
forecast's failure chances are worse than the observations alone there). These are AquaCrop's crops in the observed
weather, not measured yields.

## Inventory of configurations

| Configuration | Produced by | Days from the run date | Bias correction | Members | Tested here |
|---|---|---|---|---|---|
| s2s-ecmwf | `forecast_runs.py`, `Blender.ecmwf` | ENS days 1-15, then extended range to day 46, then SEAS5 | ENS and extended range by reforecast (ENS at the reforecasts' 1.5 deg points, since 6 Dec 2026; provisional before, and for runs with no reforecast date within 7 days) | ENS k; 25 of 100 by rank | reforecasts (`ens` weeks 1-2, `bc` weeks 3-6; `prov` the earlier ENS correction), real time (earlier ENS correction) |
| s2s-gefs | `Blender.gefs` | GEFS days 1-35, then SEAS5 | provisional | 25 of 31 by rank | GEFSv12 reforecasts, real time |
| mr-ecmwf_ens_median | `Blender.ens_only` | ENS days 1-15, then SEAS5 | by reforecast, as s2s-ecmwf's ENS days | ENS k | reforecast proxy (`ens`; `prov` the earlier correction), real time (earlier correction) |
| mr-ecmwf_ifs025, mr-gfs_global, mr-gem_global, mr-icon_global, mr-ukmo_global_deterministic_10km | `Blender.nwp` | the model's 7-16 days (0.5 deg), then SEAS5 | provisional | one forecast in all 25 | real time only |
| gap days (any run) | `Blender.start` | the days between the last observation and the run: the extended-range run started that day, lead day 1 | reforecast | 25 of 100 | lead day 1 of `bc` week 1 |
| 1001w "Oct 01 + obs + weather forecasts" | `blend_subseasonal.py main` (`outputs/ecmwf_oct_s2s`) | as s2s-ecmwf, latest ENS run | as s2s-ecmwf | as s2s-ecmwf | as s2s-ecmwf; the run is retired (the dashboard opens Oct 01 + latest obs for `run=1001w`, and its output folder is no longer on disk) |
| Crop outlook per source | `crop_engine.run_all` (latest run of each of the 8 sources) | the source's joined rain | as the source | as the source | rain as the source; AquaCrop with the ECMWF reforecasts (`hindcast_s2s.py`) |

Runs on disk on 5 Dec 2026 (`backend/forecast_runs/index.json`, 285): s2s-ecmwf 37 (25 Oct - 2 Dec), s2s-gefs 32
(31 Oct - 1 Dec), mr-ecmwf_ens_median 38, mr-ecmwf_ifs025 37, mr-gfs_global 37, mr-gem_global 35, mr-icon_global 35,
mr-ukmo_global_deterministic_10km 34 (25 Oct - 4 Dec). Their inputs on disk: ENS from 25 Oct, the medium-range
models from 25 Oct, GEFS only from 22 Nov (`fetch_gefs_35day.py` deletes older runs).

## Method

**Truth.** CHIRPS (the platform's record: v3, 1993-2025, and the 2026 days to 30 Nov) on the 0.25 deg Kenya grid:
842 land cells (the runs' land mask) and the 757 of them in the Short Rains (OND) mask (`backend/demo_data.npz`
`mask_kenya_ond`, as `scripts/realtime_rain.py`). Scores are for weekly rainfall totals per cell: lead week k = lead
days 7(k-1)+1 .. 7k (lead day 1 = the start date), the fortnights 3-4 and 5-6, and in real time days 1-5 and 6-10.

**ECMWF extended-range reforecasts.** `data/ecmwf_s2s_reforecast/refc_tp_<date>_kenya.nc`: 7 model-version dates
(1, 9, 17, 25 Oct, 1, 9, 17 Nov), each started on the same day and month of 2006-2025, 10 members, 46 days, 1.5
deg. Each hindcast is put on the 0.25 deg grid by nearest cell (as `Blender`) and corrected exactly as
`Blender.correct_ext` corrects a real-time run started that day - the same transfer
(`process_ecmwf_september._build_qm_transfer`: cube-root quantile mapping with wet-day frequency adjustment), model
sample = the reforecasts of the model-version dates within 7 days (25 Oct and 1 Nov pool each other), leads L +/- 3,
all members; observed sample = CHIRPS 1993-2025 on the same valid days of the same years - **with the verified year
left out of both samples**. Configurations: `raw` (no correction), `bc` (the blend's reforecast mapping: what
s2s-ecmwf uses after ENS's 15 days), `ens` (weeks 1-2 as ENS days 1-15 are corrected since 6 Dec 2026,
`Blender.correct_ens`: the reforecast mapping by lead from the run date, with the same pooling, on ENS taken at the
reforecasts' 1.5 deg grid points; on the reforecasts, which are those points, its members are `bc`'s at leads 1-14),
`prov` (weeks 1-2 with the provisional mapping, `Blender.correct`: the SEAS5 October-start mapping for the same valid
day, 1993-2016, the verified year left out where it is one of them; how ENS was corrected before). `ens` and `prov` on
the extended-range reforecasts stand in for ENS days 1-15: the same IFS ensemble, 10 members instead of 25-50.

**ENS on the reforecasts' grid.** The mapping is built from 1.5 deg values, which are ECMWF's values at the 1.5 deg
grid points (not cell means), and is not meant for ENS's own 0.25 deg cells, whose local climate the 1.5 deg sample
does not know. So `Blender` takes ENS at the 1.5 deg points first (bilinear: the mean of the four 0.25 deg points
around each; `blend_subseasonal.to_points`) and puts that on the 0.25 deg grid by nearest point, exactly as the
extended range and the reforecasts are; the mapping's CHIRPS sample then gives each 0.25 deg cell its own climate. On
the 8 runs started 25 Oct - 20 Nov 2026 (days 1-15, the 1.5 deg points of 3 S - 3 N, 34.5 - 40.5 E; ENS's 50
members, the extended range's 100 started the same day) ENS taken this way has the extended range's spread and
heavy-rain quantiles (s.d. 5.21 mm/day against 5.25, 99th percentile 23.8 against 23.4); a 1.5 deg cell mean of ENS
is smoother (4.60, 21.2) and wet on more days (76% of days above 1 mm against 60%), so it would not match the
mapping's model sample.

**GEFSv12 reforecasts.** Daily totals (each 6-hour accumulation on the UTC day it starts, as the real-time archive),
the Kenya box at 0.25 deg (days 11-35 from 0.5 deg by nearest point), put on the grid by nearest point (as
`Blender.regrid`), then the provisional mapping exactly as `Blender.gefs` (verified year left out where it is a
1993-2016 calibration year).

**Scores** (`scripts/s2s_skill.py`). Tercile edges per cell from the CHIRPS climatology of the same calendar window,
1993-2025 without the verified year (32 years): below normal <= lower tercile < normal <= upper tercile < above
normal; cells whose two edges tie (dry weeks) have no tercile forecast and are left out of the tercile scores.
Tercile probabilities = the share of members in each category. RPSS against the climatology's own category
frequencies; CRPSS of the members (fair CRPS) against the 32 climatological values used as an ensemble; ROC area of
the below- and above-normal probabilities; correlation of the area-mean weekly anomaly of the ensemble mean (against
the forecast's mean over the other years of that start) with the observed area-mean anomaly (against the
climatology); reliability per probability level (in the JSON) and its weighted slope (1 = reliable, < 1 =
overconfident). Scores are pooled over cells, starts and years.

**Intervals and verdict rule.** 90% percentile bootstrap (1000 resamples) over whole years: a year's starts and
cells stay together, so the spatial correlation of a year's errors does not narrow the interval. Per lead window, on
the RPSS of the Short Rains mask:
- **skilful**: lower bound of the 90% interval > 0, from at least 15 independent seasons;
- **not skilful**: the interval includes 0 ("worse than climatology" when its upper bound is below 0);
- **insufficient sample**: fewer than 15 seasons. Every real-time result is one season: reported, never a verdict.

A source's status takes each lead week in the configuration the source uses there (s2s-ecmwf: `ens` for weeks 1-2,
`bc` for weeks 3-6; mr-ecmwf_ens_median: `ens`, weeks 1-2): **verified** when skill is shown at every lead week the
source forecasts, **partly verified** when at some of them, **experimental** when at none; **(proxy)** is added when a
week with skill shown is judged on another configuration of the same model (ENS on the extended-range reforecasts).
The dashboard label names the weeks with skill shown and calls the rest experimental. The verdicts of the runs
corrected provisionally (`variants`: ENS provisional, extended range provisional, both) take `prov` for ENS's weeks and
no skill shown for the extended range's (its provisional correction is not tested).

**Real time.** Every run in `backend/forecast_runs/index.json` whose input is still on disk is rebuilt with
`Blender` as `forecast_runs.joined_rain` builds it, but with the observations cut the day before the run, so every
day from the run date is the forecast as joined (the runs on disk were rebuilt as observations came in, so their saved
onset dates are not forecasts). Only the forecast's own days are scored: after them the joined members carry the
parent's saved members, which hold the observations. The parent (Oct 01 + latest obs, SEAS5 only) on the same days
is the 2026 SEAS5 members with the SEAS5 run's own mapping (`Blender.correct`). The climatology is CHIRPS 1993-2025
(2026 is not in it). Bootstrap units are calendar weeks (of the window's start); runs of consecutive days overlap, so
these intervals are too narrow. Onset: Agri rule 1 (`onset_rules.RULES[1]`, from 15 Aug) in the observations,
counted when 21 days of observations follow it (onset by 9 Nov); for each run, the members' median rule-1 onset with
observed rain to the day before the run, then the run's forecast, then SEAS5, against the parent alone (observed
rain, then SEAS5), over the Short Rains cells whose observed onset is on or after the run date.

**Crop.** From `outputs/crop_engine/verification/hindcast_s2s.json` (CROP_ENGINE.md, "Sub-seasonal reforecasts":
AquaCrop, Agri rule 1, 6 sites x early maize, sorghum x starts 1 Oct, 17 Oct, 1 Nov x 2006-2025 x 10 members, the
46-day rain quantile-mapped leave-one-year-out): per cell the rank correlation, failure Brier skill score and failure
ROC area (as `crop_engine.hindcast.scores`) of the forecast and of the observations-only reference, with 90% paired
bootstrap intervals over years for each and their difference. Verdicts: **adds skill** (the difference in rank
correlation or failure BSS has its lower bound > 0); **skilful, no added skill shown** (the forecast's own rank
correlation or failure BSS has its lower bound > 0, the difference does not); **no skill shown**; **insufficient
sample** (< 15 years).

## Commands

```
python scripts/fetch_gefs_reforecast.py --threads 4                       # GEFSv12, ~50 min on this network
python scripts/validate_s2s.py --base <repo with data> --parts reforecast crop --workers 1   # ~35 min (reforecast 33, crop 2)
python scripts/validate_s2s.py --base <repo with data> --parts gefs       # ~4 min
python scripts/validate_s2s.py --base <repo with data> --parts realtime   # ~17 min
python scripts/validate_s2s.py --base <repo with data> --parts summary --summary config/s2s_verification.json
python -m pytest crop_engine/tests/test_s2s_validation.py
```
Each part adds to the JSON on disk. About 0.6-0.8 GB of memory for the reforecast part (one worker), 1.6 GB for the real-time part
(the SEAS5 hindcasts and one day's mapping at a time). Not part of the daily update: the verdicts change only when
the method or the reforecasts change; rerun the real-time part at the end of the season.

## Limitations

- **Sample.** 20 hindcast years and 7 start dates (1 Oct - 17 Nov) for ECMWF, 20 starts near 1 Nov for GEFS: the
  verdicts are for the Short Rains onset period, not other months. The ECMWF starts of one year are not independent
  of each other (they share the season), which is why the bootstrap resamples whole years.
- **Proxies.** ENS days 1-15 are judged on the extended-range reforecasts (1.5 deg, 10 members) with ENS's correction;
  ENS's own forecasts (50 members, a finer model run, taken at the 1.5 deg points) were not hindcast. The
  deterministic medium-range models have no reforecasts here.
- **Reforecast dates.** The 7 model-version dates on disk (1 Oct - 17 Nov) serve runs of 24 Sep - 24 Nov; outside
  that the ENS and extended-range days fall back to the provisional mapping (logged, named in the run's
  `bias_correction`, and given that correction's verdict). More dates (`fetch_ecmwf_reforecast.py`) would widen it.
- **Ensemble size.** Tercile probabilities from 10 (ECMWF) or 5 (GEFS) members are coarse; the RPSS of a small
  ensemble is biased low (no ensemble-size correction is applied; the CRPSS uses the fair CRPS and is not).
  The real-time runs use 25 members.
- **Model version.** The reforecasts are the current model versions (ECMWF's of the 2026 dates, GEFSv12); earlier
  real-time behaviour is not represented.
- **Real time** is one season, with overlapping runs; its scores are an indication only, and GEFS can be checked
  only from 22 Nov (older inputs deleted).
- **Truth.** CHIRPS v3 (with its own errors, larger in dry and data-sparse areas). Tercile scores leave out cells and
  weeks whose terciles tie.
- **Crop.** AquaCrop's crops in the observed weather are the truth, not measured yields; 20 years per cell, so a
  rank correlation is uncertain by about +/-0.3 (see the intervals).
