# Crop Model Engine (experimental)

The crop engine turns the platform's forecast rainfall ensembles into crop growth, yield and risk at the monitored
sites. It sits beside the climate pipeline: it reads that pipeline's outputs and never changes them, and a failure
in the crop engine does not affect the forecasts.

**Status:** pilot (phases P0–P2 of the integration plan, and the P4 Crop outlook tab). One crop model (AquaCrop-OSPy), the six Kenya monitored
sites, the 2026 Short Rains, four maturity classes, two planting rules. **Maize calibrated (phenology and harvest
index, calibration sets kiboko_v2 and kiboko_v3), sorghum set against the Kiboko trials; not verified:** results are for development and discussion, not advice.

## What it does

For each forecast run — the seasonal forecast itself (ECMWF SEAS5, Oct 01 + latest observations) and the latest
run of every sub-seasonal and medium-range model — and for each site, variety and planting rule:

1. builds the run's **daily weather** for each of its 25 members (below);
2. takes each member's **sowing date** from the platform's own onset method (the dates the dashboard shows for that run);
3. simulates the crop with **AquaCrop** from 1 Aug to 31 Mar (`config.SEASON_END`: the FAO water balance's start,
   and a month past its 28 Feb cessation search end, so a medium-maturity crop sown in November can mature);
4. summarises the members: yield distribution, chance of crop failure, sowing and harvest dates, water-stress days,
   the share re-sown, the yield without water stress (AquaCrop's potential), the weekly canopy cover of the sown
   crops (median and 10th–90th percentiles), and the chance of a below- or above-normal yield compared with a **benchmark** — the same crop, rule and soil
   grown in the observed weather of 1993–2025 (terciles from 1993–2016, as the climate forecasts).

```
python -m crop_engine.run_outlook                       # all runs (2 worker processes)
python -m crop_engine.run_outlook --sources seasonal    # one run
python -m crop_engine.run_outlook --climatology --force # rebuild the benchmark and every run
python -m pytest crop_engine/tests                      # unit tests (synthetic data)
python -m crop_engine.calibration.run --set kiboko_v1 --benchmark   # a calibration set (see Calibration sets)
python -m crop_engine.run_scenarios                     # management scenarios of the seasonal run (see below)
python -m crop_engine.hindcast --workers 3              # hindcast verification, 1993–2016 (see below)
```

Outputs (not committed; `outputs/crop_engine/`): `weather/<run>.nc` (the daily inputs), `results/<run>.json` (every
member's outcome: sowing and harvest dates, yield, yield without water stress, biomass, maximum canopy, water-stress
days, season rain, sowings; the summaries and the canopy band), `results/index.json`, `climatology.json` (the
benchmark, with the same canopy band over the observed seasons).

The daily update runs `python -m crop_engine.run_all --workers 1`: one process per source, so each run's memory is
released before the next. It then writes the **Crop outlook** tab's data, `frontend/public/tracker/data/crop/`
(`crop_engine/dashboard.py`: the latest run of each source and the benchmark, about 0.8 MB), which the daily publish
commits with the other tracker data.

## Crop outlook tab

`frontend/src/components/CropOutlookTab.jsx`, Kenya only. Pick a site, crop, sowing rule and forecast (seasonal,
sub-seasonal or medium-range run). The tab starts from the dashboard's own choices — the forecast type and model,
the onset method when it is also a sowing rule (Agri rule 1, FAO agricultural), the map's site — and says so in a
notice whenever it cannot follow one: a seasonal run other than Oct 01 + latest obs (the only one simulated), a
climate onset method (Dunning, rules 2–3), a forecast without a crop run, another season, or a map location that is
not a crop site (the nearest site is shown, with its distance). It shows:

- **the season at the site, step by step**: rain so far → soil water → sowing → crop growth → yield. Each step
  takes its figure from where the platform shows it, and links there, so the tabs read as one chain:
  1. **Rain so far**: CHIRPS since 1 Oct and its 1993–2016 normal, from the *Near real-time rainfall tracking*
     tab's own station table (`tracker/data/sites.csv`). It links to that tab.
  2. **Soil water**: the plant-available water (PAW/TAW) of the platform's FAO water balance on its last observed
     day (`outputs/fao_wb/historical/daily_<year>.nc`; the run's `soil_water`), and the 1 Aug start. It links to the
     Forecast tab.
  3. **Sowing**: the rule's sowing dates and opportunity, and the FAO agricultural onset of the same forecast. It
     links to the Forecast tab.
  4. **Crop growth**: the canopy's peak and the harvest date. It scrolls to the canopy chart.
  5. **Yield if sown**: AquaCrop's and WOFOST's yield and failure. It scrolls to the two-model panel.

  "Open … →" in another tab sets the dashboard's site to the crop site, so the Forecast tab opens at that location;
- headline figures, each against the **simulated past seasons** (AquaCrop in the observed weather of 1993–2025, not
  measured yields): the chance of a **sowing opportunity** under the rule (with the sowing dates and the share
  re-sown), the **yield if sown** (median, 8 in 10 sown crops, and the yields **measured** in trials at the site),
  the **crop failure if sown** (and the share that failed to establish), and the harvest; then the all-members
  figures (no crop counted as no yield), model errors, and what water stress costs the sown crops (their yield
  against AquaCrop's yield without water stress);
- the chance of more than each yield, for the forecast members and for the simulated past seasons;
- what happens to the crop: matured, died before maturity, failed to establish, not grown;
- how the canopy develops: the sown crops' canopy cover week by week (median and 8 in 10 band) against the past
  seasons' median;
- **how this outlook has changed**:
  - The outlook as made on each day its run was rebuilt (new observations, or a new crop model): AquaCrop's
    yield if sown (median and 8 in 10 band) and failure if sown, with WOFOST's beside it.
  - Data: `history.json`, written by `dashboard.write_history` for the seasonal and the two sub-seasonal
    outlooks. It is one point per source and day, about 9 kB a day.
  - It is kept in `outputs/crop_engine/history.json`, and its published copy restarts it on a new machine.
  - Each point carries the configuration hash, and a change of it is drawn as "crop model updated", with the
    lines broken there. A recalibration does not read as a change of forecast.
  - The record starts with the first daily update that has this code (10 Nov 2026). The earlier days were made
    by other model versions and are not reconstructed.
- every forecast side by side for the same site and crop (sowing opportunity, yield and failure if sown, yield
  without water stress), with the simulated past seasons and the measured trials as reference rows;
- the **management scenarios** of the seasonal forecast (below), next to the outlook itself;
- each member's outcome (re-sown members marked); and the inputs behind the result.

**The two crop models as a confidence signal.** One rule, applied to the two models' summaries of the same members
everywhere the platform shows the crop outlook (the tab's headline and its forecast table, the Forecast tab's card, the
bulletin's crop page):
- **agree**: the yields if sown are within 1 t/ha and the chances of failure if sown within 15 points;
- **the outcome depends on the crop model**: either differs by more than twice that;
- **partly agree**: in between.

The tab's banner also gives the share of members on which both models reach the same failure verdict. Where the
outcome depends on the model, the banner says so in the caution style: the answer there rests on the model as much as
on the forecast. The constants are `AGREE_T`, `AGREE_P` in `CropOutlookTab.jsx` and `backend/bulletin_crop.py`.

**How past forecasts did** (`skill.json`, `dashboard.write_skill`): the hindcast scores (*Hindcast verification*),
compacted for the platform:
- seasonal: AquaCrop and WOFOST each against its own crop in the observed weather, with the season-length, Oct–Dec
  rain and onset forecasts as baselines;
- sub-seasonal: observations only against the forecast's rain, and with its temperature.

**The hindcast year by year** (`hindcast.json`, `dashboard.write_hindcast`; the tab's section *How well past
forecasts did (hindcast)*, `CropHindcastPanel.jsx`): for the chosen site, crop, rule and model, the scores as tiles
in plain words (rank correlation, failure ROC area, failure Brier skill score, the seasons that failed), the
platform's season-length, Oct–Dec rain and onset forecasts scored against the same crop with a verdict (the crop
model better, on a par or worse than the best of them), a chart of each hindcast year (the crop in the observed
weather, the forecast median, the forecast's chance of failure, the failed years marked) with its table and a CSV,
the check against the county Short Rains maize yields (HarvestStat), every site for the same crop and rule, every
crop and rule at the site, the sub-seasonal scores by start date (Agri rule 1), and what each score means. The file
is rewritten from the hindcast files on disk with the rest of the tab's data, so it follows the next hindcast run.

Each part records when it was made, and the tab says so when it was made with an earlier crop configuration than the
outlook's. The tab gives a line under the headline for the chosen site, crop and rule. The **Forecast performance**
tab (Kenya, Short Rains) ends with a card for the crop site nearest the map's location, beside the onset, cessation
and LGP skill above it.

**The bulletin's crop page** (`backend/bulletin_crop.py`): a Kenya Short Rains bulletin for a location within 25 km of
a crop site gets a crop page. It is page 2 of the PDF, or is added below the PNG. `include_crop: false` in the request
leaves it out. The page holds:
- the season so far;
- every crop's outlook, AquaCrop and WOFOST, with the simulated past seasons and the models' agreement;
- what management could change, both models, with the largest gain short of full irrigation;
- how past forecasts did;
- the partners' form.

It is drawn from the tab's own published data: the repository's `frontend/public/tracker/data/` when present, else
the live platform's copy (`CROP_DATA_URL`). The page and the tab therefore always agree, and the Render backend,
deployed without the frontend, can still draw it.

**The crop bulletin download** (Crop outlook tab, "Download the crop bulletin (PDF)"): the same page for each crop site,
made by every daily update from the data it has just written (`dashboard.write_bulletins` →
`tracker/data/crop/bulletins/<site id>.pdf`, listed in `index.json` "bulletins"). It is a vector PDF of about 45 kB,
with its text searchable and the partners' form link clickable. It is a static file, so it needs no backend; the
button shows only when the site's file exists.

From the rest of the platform:
- **Forecast tab** (Kenya, Short Rains): a card above the charts gives the crop outlook at the map's location, or
  at the nearest crop site with its distance. It shows early maize, sown by the dashboard's sowing rule or else the
  FAO agricultural onset, with yield and failure if sown for both models, and an "Open the Crop outlook →" button.
- **Near real-time rainfall tracking**: the station bar links to the Crop outlook for the selected station
  (`#/crop?country=kenya&season=short_rains&site=<lat>,<lon>`). Inside the app this changes only the address; opened
  on its own, it points to the live platform.

## Management scenarios (`crop_engine/scenarios/management.py`, `crop_engine/run_scenarios.py`)

The seasonal run's crops grown again in the same weather members with one management choice changed, so the
outlook can be read against what a farmer could do differently. Each scenario changes one thing of every member:

| Group | Scenarios | What changes |
|---|---|---|
| Sowing date | 14 days earlier; 14 and 28 days later | each member's sowing date (the rule's onset) shifted; members with no onset stay unsown, a date past 31 Mar leaves no time to mature |
| Calendar sowing | 15 Oct, 1 Nov, 15 Nov | every member sown on that date, onset or not (AquaCrop's germination still needs a wet topsoil) |
| Plant density | × 0.67, × 1.2 | the variety's plant population. AquaCrop-OSPy derives only the initial canopy cover from it (CCo = population × seed size): the canopy closes sooner or later, its maximum (CCx, calibrated at Kiboko) does not change |
| Initial soil water | wilting point, field capacity on 1 Aug | in place of the ERA5-Land plant-available water |
| Water management | supplementary irrigation, up to 100 mm a season | AquaCrop-OSPy `IrrigationManagement` method 1: irrigate whenever the root zone's water falls below 30 % of its available water from canopy growth to flowering (soil-moisture targets 30, 30, 30, 0 % by growth stage, none before the crop has emerged with rain: `start_stage` 2, *Supplementary irrigation's false start* below), at most 25 mm a day and 100 mm a season reaching the soil (about 130 mm drawn from a pan or tank at 75 % efficiency; the cap is on net water) |
| | full irrigation | method 1, 70 % throughout, no seasonal cap: the yield with water no longer limiting |
| | mulch, 50 % residue cover | `FieldMngt`: mulches on 50 % of the surface, soil evaporation there × 0.5 |
| | tied ridges or pits (no surface runoff) | `FieldMngt(sr_inhb=True)`: surface runoff fully inhibited, the rain infiltrates where it falls, as tied ridges or zai pits make it. AquaCrop's bunds (`bunds`, `z_bund`) are their own scenario (*More of AquaCrop* below). In the first run 20 cm bunds stopped the crop (canopy under 8 %) in most members at Kapiti, Kiboko and Livemo; that was an AquaCrop-OSPy bug, fixed (*Bunds* below), not waterlogging |

Each member records the irrigation it received (`irrigation_mm`); the scenario summaries give the sown crops'
median (`irrigation_mm_median`), shown under the scenario's name on the dashboard. The outlook itself stays
rain-fed on bare soil with free runoff.

First water-management results (early maize, FAO onset sowing, 1 Oct 2026 run with observations to 5 Nov; median
yield over all members in t/ha, chance of failure in brackets; outlook re-simulated within 0.006 t/ha):

| Site | Outlook (rain-fed) | Supplementary irrigation, 100 mm | Full irrigation (water applied) | Mulch | Tied ridges or pits |
|---|---|---|---|---|---|
| El Karama | 1.1 (40 %) | 5.3 (12 %) | 7.6 (0 %), 325 mm | 2.4 (28 %) | 1.6 (32 %) |
| Genco Maralal | 0.0 (76 %) | 0.6 (48 %) | 7.4 (32 %), 414 mm | 0.0 (68 %) | 0.0 (68 %) |
| Genco Tana River | 1.6 (0 %) | 1.9 (0 %) | 5.1 (0 %), 330 mm | 1.7 (0 %) | 1.8 (0 %) |
| KALRO Kiboko | 3.2 (24 %) | 5.5 (8 %) | 5.9 (0 %), 205 mm | 4.3 (16 %) | 3.8 (20 %) |
| Kapiti | 5.7 (12 %) | 7.5 (0 %) | 7.7 (0 %), 273 mm | 5.9 (8 %) | 6.2 (8 %) |
| Livemo Memerush | 1.4 (44 %) | 4.9 (16 %) | 6.0 (0 %), 308 mm | 2.2 (44 %) | 1.7 (44 %) |

100 mm of supplementary water raises early maize by 0.3–4.2 t/ha and cuts the chance of failure by up to 28 points in
this season; the water-unlimited yield needs 205–414 mm. Mulch adds up to 1.3 t/ha and tied ridges up to 0.6. At
Genco Maralal even full irrigation leaves a third of the members failing: the crop sown on the FAO onset there is
too late or too cold, not too dry. These are one season's forecast, not general responses.

Re-sowing after a failed establishment works as in the outlook, and the summaries are the outlook's (same
benchmark), so each scenario reads directly against the outlook's own row ("baseline", copied from the run's
results). The sowing dates are the run's own (`results/<run>.json`) and the weather its own file
(`weather/<run>.nc`): the onset forecasts are not recomputed. Each site is simulated on the soil of the grid cell
the run records. As a control, the outlook's own crops are re-simulated unchanged with the scenarios: if any member's
yield differs from the outlook's by more than 0.05 t/ha the run stops and writes nothing (`meta.baseline_reproduced_within_t_ha`).

**WOFOST in the scenarios** (November 2026): when the run has WOFOST results, WOFOST grows the same scenarios for its
varieties (early maize and sorghum), except plant density, which it cannot represent (it has no plant population).
Irrigation is AquaCrop's method 1 replayed day by day in PCSE (the root zone refilled to field capacity whenever it
falls below the stage's threshold, the same daily and seasonal caps), mulch cuts WOFOST's open-soil evaporation as
AquaCrop's, and tied ridges give the surface 10 cm of storage (the adapter's module doc). WOFOST's own outlook is
re-simulated as its control (a cell whose control differs by more than 0.05 t/ha keeps AquaCrop's scenarios only), and
its scenarios are summarised against WOFOST's own benchmark; each cell carries `baseline_wofost` and every scenario a
`wofost` summary, shown as the last column of the tab's scenario table (`--no-wofost` leaves it out). On the same 1 Oct
2026 run every WOFOST control reproduced, and the change in median yield (t/ha, FAO onset sowing), AquaCrop / WOFOST:

| Site | Early maize: supplementary irrigation | Full irrigation | Mulch | Tied ridges | Sorghum: supplementary irrigation | Mulch |
|---|---|---|---|---|---|---|
| El Karama | +4.2 / +3.8 | +6.5 / +7.0 | +1.2 / +1.7 | +0.4 / 0.0 | +4.2 / +0.5 | +1.4 / +0.3 |
| Genco Maralal | +0.6 / +0.3 | +7.4 / +7.8 | 0.0 / +0.2 | 0.0 / 0.0 | +1.1 / +0.4 | 0.0 / +0.2 |
| Genco Tana River | +0.3 / +0.5 | +3.5 / +3.5 | +0.1 / +0.1 | +0.2 / +0.2 | 0.0 / +0.4 | 0.0 / +0.1 |
| KALRO Kiboko | +2.3 / +2.3 | +2.7 / +3.6 | +1.0 / +0.8 | +0.6 / +0.3 | +1.4 / +0.9 | +0.3 / 0.0 |
| Kapiti | +1.8 / +1.7 | +2.0 / +5.0 | +0.2 / +0.4 | +0.5 / 0.0 | +2.4 / −0.1 | 0.0 / +0.1 |
| Livemo Memerush | +3.6 / +2.5 | +4.7 / +5.1 | +0.5 / +0.8 | +0.4 / 0.0 | +3.2 / +1.4 | +0.6 / +0.5 |

For early maize the two models agree on what 100 mm of supplementary water is worth (within 1.1 t/ha at every site,
equal at Kiboko) and on mulch's size; full irrigation's gain is larger in WOFOST where its rain-fed crop is lower.
Tied ridges add almost nothing in WOFOST (0–0.3 t/ha): its one-zone balance has no curve-number runoff to stop, only
the water that cannot infiltrate at once. Sorghum's gains are smaller in WOFOST because its rain-fed sorghum is already
higher (3.1 against 0.7 t/ha at El Karama): there the two models disagree about the crop more than about the practice.
Where both models agree on a practice's gain, the gain depends less on the model.

All scenarios for every site, variety and rule are about 12,000 member seasons (~100 min on one worker), and how
management changes the crop moves little from day to day, so the daily update refreshes them **weekly**:
`crop_engine.run_all` runs `run_scenarios --max-age-days 7 --workers 2` after the forecast runs, in the crop step's
time left (stopped at the limit, the previous scenarios kept). The tab shows them with the observations they were
made from, and only while they match the seasonal run's configuration (`dashboard.write_scenarios`). When they do
not (a change of the crop configuration voids them), the tab would have none, so `run_all` rebuilds them right after
the regional grid, before the forecast runs, for at most `SCENARIO_MINUTES` (`catch_up`; the forecast runs that no
longer fit keep their previous results that night): at the end, the ~2.5 h rebuild never fit (17 Dec 2026, after #96
changed the configuration). Nitrogen levels the tab would not show are rebuilt first the same way. Output (not
committed): `outputs/crop_engine/scenarios/<run>.json`; the tab's copy `frontend/public/tracker/data/crop/scenarios.json`.

First run (1 Oct 2026 SEAS5 run, observations to 31 Oct; 528 runs in 17 min on six workers, the outlook reproduced
within 0.011 t/ha). Early maize, Agri rule 1, median yield over all members (the outlook's in brackets):

| Site | 14 d earlier | 14 d later | 1 Nov (all) | density × 0.67 / × 1.2 | dry / wet soil on 1 Aug |
|---|---|---|---|---|---|
| KALRO Kiboko (1.7) | 2.3 | 0.0 | 2.1 | 1.6 / 1.7 | 1.4 / 6.2 |
| Genco Tana River (4.0) | 2.3 | 0.0 | 1.4 | 3.9 / 4.0 | 3.6 / 5.1 |
| Kapiti (0.0; 4.7 if sown) | 0.3 | 0.0 | 5.6 | 0.0 / 0.0 | 0.0 / 7.2 |

Sowing late costs most; density moves yields by about 0.1 t/ha (only the canopy's start changes in AquaCrop-OSPy);
a soil at field capacity on 1 Aug raises the median by 1–7 t/ha, so the ERA5-Land starting water is one of the
outlook's most sensitive inputs. At Kapiti most members sow late or not
at all on the rule, so a calendar date sows a crop the rule does not: the rule waits for an onset that, in these
members, comes late.

### More of AquaCrop: CO2, water tables, bunds, irrigation methods, fertility, weeds, salinity (November 2026)

**CO2, in every AquaCrop run.** AquaCrop-OSPy's bundled series is Mauna Loa to 2009 and the IPCC A1B projection after,
which puts 2020 at 418 ppm (observed 412.5) and 2026 at 435. The adapter now gives AquaCrop `crop_engine/data/
co2_annual.csv`: Mauna Loa 1959–1978, NOAA GML's global annual mean 1979–2025 (2025: 425.6 ppm), SSP2-4.5 from 2026
joined to 2025 (2026: 428.6). The change is small (irrigated early maize −0.25 %), but it is in the outlook, so the
outlook's configuration hash includes the file and every AquaCrop normal and run is rebuilt once.

**AquaCrop-OSPy's own options, now used** (scenarios, AquaCrop only; `adapters/aquacrop_adapter.py`):

- **Water table** at 1.5 or 2.5 m (`GroundWater`, constant depth): capillary rise into the root zone and the field
  capacity above the table raised, as AquaCrop does. AquaCrop-OSPy 3.1.0's capillary rise asserted on the SoilGrids
  profiles (their 0–5 cm layer is thinner than a 10 cm compartment) and every member errored; `patch_capillary_rise`
  passes the check for a profile with no layer below its 2 m (the code it guards is marked broken in AquaCrop-OSPy
  and has nothing to do then).
- **Bunds** 10 cm high (`FieldMngt` bunds): the rain held on the field until it infiltrates (the crop's failure
  under bunds in the first trial was an AquaCrop-OSPy bug: *Bunds: the submerged-days counter* below).
- **Irrigation methods 2–5**: every 7 days to field capacity (up to 30 mm); a fixed schedule from each member's
  sowing (25 mm at sowing, 30 mm at 20, 40 and 60 days); the **net irrigation requirement** (the root zone kept at
  60 % of its available water, the water counted, not applied: what a crop would need); drip at 3 mm a day.

**FAO AquaCrop 7's soil fertility stress, weeds and salinity, ported** (`adapters/aquacrop_stress.py`). AquaCrop-OSPy
3.1.0 has none of the three. They are ported from AquaCrop 7.3's Fortran (KU Leuven, BSD-3) into AquaCrop-OSPy's
daily step, by wrapping seven of its functions; without a scenario's setting the wrappers do nothing, so the
outlook is unchanged. Each follows AquaCrop's equations, in growing degree days as AquaCrop's GDD mode:

- **Soil fertility stress** (a level in %, AquaCrop's semi-quantitative approach): smaller canopy growth and maximum,
  lower water productivity, a canopy that declines through mid-season, the time to full canopy recomputed; the WP
  reduction builds up with the season's transpiration; each day the level is readjusted from the crop's biomass so
  far, so a season already short of water is not penalised twice. Response shapes: AquaCrop's generic crop. The
  stress-biomass relationship this needs is AquaCrop's, from a reference season run in Python over the member's own
  temperatures. **Check**: with water not limiting, the season's biomass lands on AquaCrop's own target for the level
  (10 %: 0.93 of the unstressed biomass against 0.93; 25 %: 0.79 / 0.78; 50 %: 0.52 / 0.52; 75 %: 0.22 / 0.25).
- **Weeds** (their share of the canopy at closure, %): the total canopy grows (AquaCrop's multiplier on CCx, CCo,
  CDC; none under fertility stress, as AquaCrop), transpires and shades the soil; the crop gets its share of the
  transpiration. Irrigated early maize: 10, 25, 50 % weeds → 0.93, 0.82, 0.61 of the weed-free yield.
- **Salinity** (dS/m; the soil's initial ECe, the irrigation water's ECw, the water table's ECgw): salt per soil
  compartment carried by AquaCrop-OSPy's own drainage and capillary rise, with AquaCrop's diffusion between
  compartments; the root zone's ECe and soil-water ECsw act through AquaCrop's canopy and stomatal responses.
  Tolerance (ECe at which yield starts to fall, and at which it is nil): FAO 29 (Ayers and Westcot 1985; Maas and
  Hoffman 1977): maize 1.7–10, sorghum 6.8–13, bean 1.0–6.3. **Check** (irrigated maize, a saline soil): 2, 4, 6 dS/m
  → 0.92, 0.74, 0.53 of the yield on a fresh soil, against FAO 29's 0.96, 0.72, 0.48; at 8 dS/m 0.10 (FAO 29:
  0.24): near the crop's limit AquaCrop's root-zone stomata nearly close as the soil water's salinity rises when the
  soil dries below field capacity (AquaCrop 7's own cap, kept). (With the root-zone rule alone, the first port: 0.95,
  0.76, 0.51 and 0.01; *Salinity in each compartment* below.) Saline irrigation water acts slowly from a fresh profile (ECw 4:
  0.97 in one season): the salt builds up over years (FAO 29's ECe ≈ 1.5 ECw is that steady state).
- **Salt cells** (since *More of AquaCrop, part 3*): each compartment holds its salt in AquaCrop 7's cells, and the
  salt evaporation and the roots leave behind is gathered in the wettest cells, as AquaCrop 7 does. The first port
  mixed incoming water with the whole compartment; the yields above hardly moved (0.93, 0.74, 0.51, 0.11).
  AquaCrop's quirks are kept where they are its behaviour (no salinity effect on the first canopy day; the time to
  full canopy recomputed for fertility only; no weed expansion under fertility stress).

The levels in the scenarios (fertility stress 25 and 50 %, weeds 20 and 50 %, saline soil 4 dS/m, saline
irrigation water 2 dS/m, saline water table 4 dS/m at 1.5 m) are assumptions to show what each would change; none
is measured at any site. WOFOST and DSSAT leave every one of these scenarios out (`management.aquacrop_only`).

**First run** (sandbox, 1 Oct 2026 SEAS5 run, FAO onset sowing, 6 sites × 4 varieties × 25 members; 15 scenarios
in 15 min on three workers). Compared with the stored outlook, which predates #71 and the CO2 series, so Genco Tana
River's gains below are mostly #71's late-germination fix; the first daily run after merging gives like-for-like
figures. Median yield over all members:

- **Bunds 10 cm** (in this first run): early maize at Kiboko 0.2, Kapiti 0.0 and Livemo 0.0 t/ha (outlook 2.9,
  5.3, 1.0), the crops matured but transpired nothing after a pond: an AquaCrop-OSPy bug, fixed since (*Bunds: the
  submerged-days counter* below), after which bunds give 3.9, 5.5 and 3.1.
- **Irrigation methods**: every 7 days and the net requirement reach full irrigation's yields; the net requirement
  counts 142–330 mm of early maize's water against full irrigation's 212–397 mm applied; drip at 3 mm a day comes
  close with 276–384 mm; the fixed 115 mm schedule ranges from 0.7 t/ha at Maralal to 6.9 at Kapiti.
- **Water table at 1.5 m**: early maize at Kapiti 5.3 → 6.2 t/ha, Livemo 1.0 → 1.4; nothing at Kiboko and El
  Karama, whose clay carries little capillary rise (a season's rise at Kiboko is about a sixth of a loam's).
- **Soil fertility stress** 25 / 50 %: early maize at Kapiti 5.3 / 3.5, Kiboko 2.9 / 2.5. Where water is short, a
  smaller canopy can leave more water for the grain and the yield rises (Livemo 1.0 → 1.5 at 50 %): AquaCrop's
  canopy-water trade-off, not an error.
- **Weeds** 20 / 50 %: Kapiti 4.6 / 3.1, Kiboko 2.4 / 1.7.
- **Salinity**: a saline soil (ECe 4) costs the bean most (Kiboko 1.3 → 0.7, Kapiti 2.0 → 1.5; FAO 29's bean
  threshold is 1 dS/m), sorghum least; saline irrigation water (ECw 2) and a saline water table change nothing in
  one season (the salt builds up over years).

### AquaCrop's soil: layers on the compartments and coarse fragments (November 2026)

Two corrections in `aquacrop_adapter.make_soil`, in every AquaCrop run (the outlook included):

- **Layers on the compartments' boundaries.** AquaCrop-OSPy 3.1.0 gives a layer the compartments down to its
  thickness counted from where the previous layer's compartments ended. The SoilGrids 0–5 cm layer is thinner than
  the 10 cm top compartment, so it got none and was dropped; every layer below moved up 5 cm, and the 100–200 cm
  layer was lost, its compartments filled with the 60–100 cm layer's soil. (It is also why the water table's
  capillary rise asserted, *More of AquaCrop* above.) The SoilGrids layers are now resampled onto the compartments'
  boundaries (`aligned_layers`: 0–10, 10–30, 30–60, 60–100, 100–200 cm), each with the depth-weighted texture, organic
  matter and coarse fragments of the layers it overlaps, and every compartment takes its own layer.
- **Coarse fragments**, as FAO AquaCrop 7 (its GravelVol): a layer holds water only in its fine earth, so its
  saturation, field capacity and wilting point are its texture's × (1 − coarse fragments, % volume / 100); the
  saturated conductivity stays the texture's. The SoilGrids coarse fragments at the sites rise from 4–7 % at the
  surface to 13–20 % at 1–2 m (Kiboko 20.5 %), so the deep soil holds up to a fifth less water.

Effect, observed seasons 1993–2016, FAO onset sowing, median (mean) yield before → after, t/ha:

| Site | Early maize | Sorghum | Bean |
|---|---|---|---|
| El Karama | 1.97 → 2.02 (2.73 → 2.87) | 2.22 → 2.76 (2.85 → 3.09) | 0.75 → 0.73 (1.06 → 1.08) |
| Genco Maralal | 0.99 → 1.13 (1.92 → 1.99) | 1.81 → 2.02 (2.59 → 2.60) | 1.11 → 1.34 (1.35 → 1.36) |
| Genco Tana River | 0.49 → 0.59 (1.45 → 1.50) | 0.57 → 0.66 (1.33 → 1.39) | 0.83 → 0.86 (0.84 → 0.88) |
| KALRO Kiboko | 0.60 → 0.81 (1.33 → 1.53) | 0.59 → 0.72 (1.34 → 1.50) | 0.62 → 0.78 (0.86 → 0.91) |
| Kapiti | 0.59 → 0.92 (1.70 → 1.85) | 0.56 → 1.07 (1.65 → 1.88) | 0.72 → 1.05 (0.97 → 1.21) |
| Livemo | 0.03 → 0.06 (0.98 → 1.05) | 0.00 → 0.00 (0.95 → 1.06) | 0.10 → 0.17 (0.58 → 0.63) |

Small gains and a few fewer failed seasons (early maize at Kapiti 12 → 10 of 24 below 0.5 t/ha). Most of it is the
layers (early maize, layers alone: Kiboko 0.60 → 0.88, Kapiti 0.59 → 0.86): the topsoil is back and the deep soil is
its own. A stonier soil holds less water but its smaller store fills sooner after rain, so the coarse fragments add
a little where establishment after the first rains decides the season. The regression seasons are regenerated for
it (`tests/reference/aquacrop_synthetic.json`: their soil has the SoilGrids layering and 5 % coarse fragments).

### Bunds: the submerged-days counter (November 2026)

Bunds had stopped the crop at Kapiti, Kiboko and Livemo (10 cm: early maize 0.0–0.2 t/ha, most members matured
with nothing in the grain). Not waterlogging: AquaCrop-OSPy 3.1.0 resets its submerged-days counter only in the
runoff step of a field without bunds. On a bunded field a pond that stood the crop's LagAer days (3) left the counter
there for the rest of the season, every compartment got full aeration stress and the crop transpired nothing from
then on, with no water standing (a Kapiti member: 7.7 t/ha without bunds, 0.05 with). FAO AquaCrop 7 resets the
counter on every day the surface holds no water (`simul.f90`); `aquacrop_adapter.patch_submergence` does the same
after AquaCrop-OSPy's transpiration step, on bunded fields only (the outlook has none). After it, 1 Oct 2026 run,
early maize, median (failure): Kiboko 3.90 t/ha (20 %), Kapiti 5.47 (16 %), Livemo 3.08 (36 %), El Karama 1.70
(32 %): bunds hold the rain as tied ridges do (3.97, 5.58, 2.08, 1.56). Water that stands for days still stresses
the crop for lack of air, as AquaCrop intends: a clay field holding a 4-day storm for 16 days yields 3.9 instead of
5.2 t/ha (`test_bunds_after_a_pond_drains`).

### Supplementary irrigation's false start (November 2026)

Supplementary irrigation (100 mm a season) had killed every Genco Tana River member in October, and the scenario was
kept at 100 % application efficiency because a lower one made it worse. Neither was a bug of the efficiency. The
FAO onset sows Tana River on 3 Sep, into dry soil: rain-fed, the seed waits for the November rains and matures in
December (about 4 t/ha); irrigated from sowing, the first irrigations germinated it in September (AquaCrop-OSPy's
trigger, the depletion plus the day's demand over the available water, passes 1 in a dry seedbed, so even a
soil-moisture target of 0 % irrigated at sowing), the cap was spent keeping a full canopy alive in a dry October and
the crop died before the rains (75 % efficiency: smaller doses, the cap gone 5 days sooner, and every member dead
instead of most). A farmer with 100 mm keeps it for an established crop: the scenario now irrigates from canopy
growth only (`start_stage` 2, AquaCrop only: the stage-1 trigger never fires), the cap counted in net water. 1 Oct
2026 run, early maize, median (failure, water used): Tana River 4.84 t/ha (0 %, 75 mm; was 1.9), Kiboko 5.38 (0 %,
75 mm), El Karama 5.05 (4 %, 100 mm), Kapiti 6.71 (4 %, 75 mm), Livemo 4.68 (20 %, 100 mm). WOFOST and DSSAT
irrigate from sowing as before.

### AquaCrop's fertility fitted to the nitrogen trials (November 2026, `calibration/aquacrop_fertility.py`)

AquaCrop's soil fertility stress has a level and four response shapes; the shapes need canopy measurements under
stress, which the trials do not have, so they stay AquaCrop's generic crop's, and the level is fitted, as AquaCrop's
own calibration does (`crop_engine/aquacrop_fertility.yaml`; `outputs/crop_engine/calibration/aquacrop/
fertility.json`):

- **Kiboko's own field** (the 2013 irrigated trial, water not limiting): medium maize yields the trial's 0.22, 0.51
  and 0.80 of its 160 kg N/ha yield at stress levels **71, 51 and 24 %** (0, 40, 80 kg N/ha).
- **Regional** (early maize, observed Short Rains 1993–2016 at Kiboko and Kapiti, FAO onset; the trials' 0.62 of the
  fertilised yield, DSSAT's target): **63 %** on CHIRPS v3 (refit 5 Dec 2026, 17 seasons whose unstressed crop yields
  at least 0.5 t/ha). The level lowers these rain-fed yields gradually (10 %: 0.98 of unstressed, 30 %: 0.87, 50 %:
  0.76, 70 %: 0.51, 80 %: 0.30).
- **First fit, on CHIRPS v2** (13 Nov 2026, 27 seasons): **74 %**. Up to about 50 % the level hardly lowered the yields
  (0.98–1.0): AquaCrop readjusts the stress each day from the biomass so far, so a season already short of water is not
  penalised twice; above 60 % it bit (70 %: 0.79, 80 %: 0.36). The same fit on v2 with the 5 Dec engine gives 73 %
  (24 seasons), so the change to 63 % is the rainfall record's, not the engine's: at 74 % the v3 seasons yield 0.42 of
  unstressed, not the trials' 0.62. Seventeen seasons make the median a coarse one.
- Kiboko's field (an irrigated trial: no rain enters) is unchanged by the record. An unfertilised dryland maize field
  is at about 63–71 % in AquaCrop's terms.

The scenario **No fertiliser** grows maize and sorghum at 63 % (74 % before the v3 refit; sorghum takes maize's level:
no sorghum nitrogen trial) and the bean at none (it fixes its nitrogen). The weekly scenarios pick a new level up
within seven days (its description is part of their hash). 1 Oct 2026 run at 74 %, early maize, median, from the
stored outlook (before these fixes) to no fertiliser: Kapiti 5.30 → 1.37 t/ha, Kiboko 2.92 → 1.12. This forecast is wetter than most
of the calibration seasons, so the stress is relaxed less than in the median season. The generic
25 and 50 % levels stay as sensitivity scenarios.

### Salinity in each compartment (November 2026)

The first port applied salinity's stomatal effect to the root zone as a whole, and maize collapsed at an ECe of 8
dS/m (0.01 of a fresh soil; FAO 29: 0.24). The guess that AquaCrop 7's compartment-by-compartment rule would soften
it was wrong: AquaCrop 7 (`simul.f90 calculate_transpiration`) does both, a root-zone cap on the day's transpiration
(TpotMAX = RedFactECsw × Tpot) and each compartment's own limit (alfa, AdjustedKsStoToECsw of that compartment's ECe and
ECsw on its water-stress Ks × (1 − RedKsSto)), then takes what one compartment holds back from the others, up to the
cap. The salinity transpiration step now does all three (`aquacrop_stress.py`: the cap; each compartment's alfa over
AquaCrop-OSPy's own KsComp; the cap's water shared out by the compartments' salt-limited extraction, each at most its
water above the wilting point). Irrigated maize on a saline soil of 2, 4, 6, 8 dS/m: **0.92, 0.74, 0.53, 0.10** of
a fresh soil (FAO 29: 0.96, 0.72, 0.48, 0.24; root zone alone: 0.95, 0.76, 0.51, 0.01). The crop keeps drawing on its
wetter, less saline compartments near its limit; the rest of the gap at 8 dS/m is AquaCrop 7's own root-zone cap.
Without the redistribution, the compartments' limits alone only threw water away (6 dS/m: 0.19).

### More of AquaCrop, part 2 (November 2026)

Eight additions made with code and public data only. None changes the outlook's numbers except where noted.

- **Water use** (`aquacrop_adapter.water_balance`). Every simulated member records where its season's water went,
  sowing to harvest, from AquaCrop-OSPy's daily water flux: transpiration, soil evaporation (their sum the crop's
  evapotranspiration), surface runoff, drainage below the profile, capillary rise, the water productivity (kg of
  yield per m3 of evapotranspiration) and the share of the season's rain lost to runoff and drainage. The summaries
  carry their medians (`water_use`); the Crop outlook tab says where the rain went.
- **The regional grid first** (`run_all.py`). The grid now runs before the weekly scenarios and nitrogen levels.
  The scenarios could take the whole time left, so on 13 Nov the published map was still the 11 Nov build, made
  before the delayed-germination fix. Each summary and the grid's log carry the share of matured members with a
  harvest index below 0.15 (`run_outlook.low_harvest_index`): the sign of that fault, which should stay near 0.
- **Partial runoff reduction** (scenarios `contour_ridges`, `terraces`). AquaCrop's field-practice adjustment of
  the runoff curve number, 15 % and 30 % lower (assumed levels): between bare soil and tied ridges (no runoff at
  all). DSSAT lowers its own curve number by the same share; WOFOST has none and skips them.
- **Water drawn for irrigation.** The summaries give, beside the net depth reaching the soil, the water drawn from
  the source at 75 % efficiency (`config.IRRIGATION_EFFICIENCY`, an assumed level for furrow or bucket irrigation).
- **Rootable soil depth** (`data/soil_depth.py`, `data/soil_depth.yaml`). A restrictive layer stops the roots in
  every engine: AquaCrop's Zmax (AquaCrop-OSPy stores its own `z_res` but never uses it), DSSAT's root depth and
  WOFOST's RDMSOL. iSDAsoil's depth to bedrock (Earth Engine `ISDASOIL/Africa/v1/bedrock_depth`, the median over
  each 0.25 deg cell) is 2 m or more at all six sites and all 97 grid cells, so nothing changes until a site
  reports a shallower soil (source `measured` in the table). The configuration hashes include only the
  restrictions in effect, so recording iSDAsoil's values rebuilt nothing.
- **Soil water on 1 Aug from SMAP** (`data/smap.py`, scenario `soil_smap`). NASA SMAP Level 4 root-zone soil
  moisture (0-100 cm, 9 km, from 2015), the mean of 29 Jul to 3 Aug, turned into the site's plant-available
  fraction. `--compare` scores ERA5-Land against it per site (`outputs/crop_engine/verification/initial_water_smap.json`);
  the scenario grows the season from SMAP's value when the season's values are on disk. First comparison
  (2015-2026, plant-available fraction on 1 Aug, mean over the years):

  | Site | ERA5-Land | SMAP | SMAP - ERA5-Land | Correlation across years |
  |---|---|---|---|---|
  | El Karama | 0.41 | 0.66 | +0.25 | 0.85 |
  | Genco Maralal | 0.60 | 0.62 | +0.02 | 0.83 |
  | Genco Tana River | 0.10 | 0.06 | -0.04 | 0.52 |
  | KALRO Kiboko | 0.14 | 0.00 | -0.14 | n/a |
  | Kapiti | 0.25 | 0.51 | +0.26 | 0.82 |
  | LiveMo Kajiado | 0.13 | 0.23 | +0.10 | 0.63 |

  The two agree on which years start wetter (0.82-0.85 at three sites) but not on the level: SMAP starts Kapiti
  and El Karama about a quarter of the available water wetter, which would cut early establishment failures there.
  At Kiboko SMAP's soil moisture is below SoilGrids' wilting point every year (0): the two soils differ, and the
  comparison says nothing there. Neither is a measurement; soil moisture readings at the sites would settle it.
- **Heat and cold at flowering** (`aquacrop_adapter.flowering_temperature`). AquaCrop's crop files start pollination
  heat stress at 40 °C for maize, sorghum and the bean, above the thresholds reported for them, so the model rarely
  applies it here (and AquaCrop-OSPy applied it only above 45 °C, a bug fixed in *part 3*, which also adds the
  published thresholds as an option). Each member counts its flowering days above about 35 °C (maize), 36 °C (sorghum) and 32 °C
  (bean), and its nights below the crop file's cold threshold; the summaries carry the share of members with any.
  Counted, not modelled: changing the model's thresholds needs evidence of heat damage at these sites.
- **Temperature spread** (`data/seas5.py`, off by default). With `CROP_TEMPERATURE_SPREAD=1`, SEAS5 temperature is
  corrected for its day-to-day spread as well as its mean (mean-and-variance adjustment per lead day and site,
  ratio clipped to 0.5-2). It stays off until the hindcast shows it helps:
  `CROP_TEMPERATURE_SPREAD=1 python -m crop_engine.hindcast --temperature seas5 --tag _spread` against the run
  without it.
- **Crop-parameter uncertainty** (scenario `parameters`, AquaCrop only). Each member is grown with its own draw of
  the maximum canopy cover (±10 %), the reference harvest index (±15 %) and the normalised water productivity
  (±8 %): relative standard deviations, truncated at ±2, seeded. Phenology is not drawn. Its yield range beside the
  outlook's shows what the calibration adds to the weather's uncertainty.

### More of AquaCrop, part 3 (November 2026)

- **Weeding** (`aquacrop_stress`, scenarios `weeds_50_weeded_1`, `weeds_50_weeded_2`). AquaCrop's weeds keep one
  relative cover all season. With weeding days the weeds start from a clean seedbed, regrow towards the season's
  cover at 1/28 of it a day in the open, slowed by the crop's own cover (weeds under a closed canopy hardly grow), and
  each weeding removes 90 % of them. Assumed levels; AquaCrop has no weeding events. Irrigated early maize on the
  tests' synthetic season, weeds at 50 %:

  | Weed-free | No weeding | Weeded once at 4 weeks | Twice, at 3 and 6 weeks | Once, late (60 days) |
  |---|---|---|---|---|
  | 6.87 t/ha | 0.61 of it | 0.87 | 0.95 | 0.73 |

  Weeding in the crop's first six weeks recovers most of the loss; a late weeding much less.
- **Salt in AquaCrop 7's cells** (`aquacrop_stress.SaltProfile`): the port of `calculate_saltcontent`,
  `ConcentrateSalts` and the capillary rise's salt. Each compartment holds its salt in cells (fine pores and one
  macropore cell), in solution and deposited above 100 g/L; infiltrating irrigation water's salt enters the wettest
  cell, the wet cells mix, drainage empties the wettest cells first, neighbouring compartments exchange salt by their
  soil water's ECsw, a water table's salt rises with capillary rise, and the salt that evaporation and the roots leave
  behind gathers in the wettest cells at the end of each day, so it stays in the drying topsoil. Not ported: a water
  table's horizontal inflow (the compartments under it are set to its ECgw). Irrigated maize on a saline soil, share
  of the fresh soil's yield at ECe 2, 4, 6 and 8 dS/m: 0.93, 0.74, 0.51, 0.11 (before 0.92, 0.74, 0.53, 0.10; FAO 29
  0.96, 0.72, 0.48, 0.24).
- **A water table that rises and falls** (`aquacrop_adapter.groundwater`, scenario `gw_seasonal`): a depth per month,
  interpolated daily (AquaCrop-OSPy's "Variable" method). The scenario's course is assumed (3 m in Aug-Sep, 1.5 m in
  Dec-Jan, 2.5 m in Mar: a site near a river or a valley bottom); measured depths go in the site conditions below.
- **A site's measured conditions in the outlook** (`data/site_conditions.py`, `site_conditions.yaml`). A site's
  soil fertility stress, weeds and weeding, salinity or water table, once its managers or a soil test report them,
  reach that site's AquaCrop outlook, benchmark and scenarios through its soil profile, so the forecast is still read
  against a normal grown the same way; a scenario's own setting replaces the site's. The table is empty: nothing
  changes until a site reports. AquaCrop only.
- **Pollination heat stress** (`aquacrop_adapter.patch_pollination_heat`, `HEAT_POLLINATION`). AquaCrop-OSPy 3.1.0
  compares the day's maximum with its two thresholds the wrong way round: no stress up to 45 °C, complete failure
  above. FAO AquaCrop 7 lowers pollination from 40 °C to none at 45 °C; the patch applies that order in every run (an
  outlook day above 40 °C at flowering is rare at these sites). The crops' published thresholds (maize 35, sorghum
  36, bean 32 °C, complete failure 5 °C above) are a scenario (`heat_literature`) and, for every run,
  `CROP_HEAT_THRESHOLDS=literature`, off until the hindcast shows it helps. Irrigated maize with 38 °C every day:
  6.43 t/ha with the crop file's thresholds, 1.92 with the published ones (6.87 at 28 °C).
- **Transplanting** (`aquacrop_adapter.transplant_kw`, scenario `transplanted`): seedlings raised 3 weeks in a nursery
  and set out on the sowing date, about 50 cm2 each (FAO AquaCrop's transplanted crops; AquaCrop-OSPy reads the
  planting method but never uses it): no germination to wait for (a patch germinates them at once), the canopy starts
  from the seedlings' cover and every stage comes the nursery days' growing degree days sooner. On a synthetic rain-fed
  season early maize that died when sown matured when transplanted (5.86 t/ha); sorghum matured either way (5.83 sown,
  5.65 transplanted, three weeks sooner).
- **Not done.** Perennial forage: AquaCrop-OSPy has no perennial crops; DSSAT's forage models are the better route.
  Frost and tile drainage: FAO AquaCrop has neither process (frost is only its cold stress at pollination, which runs).

### Questions for partners (November 2026)

The water-management amounts above are the engine's assumptions. A questionnaire to the managers of the six sites
asks what farmers near each site actually do, so the scenarios can be set to it: whether and how they irrigate in
the Short Rains (source, method, timing) and how much water one farmer can apply in a season; how much of the soil
crop residues cover after sowing and whether residues go to livestock instead; which water-harvesting practices are
used (tied ridges, zai pits, furrows, fanya juu terraces, half-moons) and how high or deep; and any other practice
to test. Answers go into a per-site table; where practice varies a lot, two levels are shown (e.g. 50 and 150 mm).

For DSSAT's nitrogen levels (*Nitrogen (DSSAT)*) the questionnaire also asks, per crop: whether farmers near the site
apply fertiliser or manure in the Short Rains, which product and how much per hectare (kg or bags of 50 kg of DAP,
CAN or urea; manure in carts or tonnes), when (at sowing, at top-dressing, both) and what share of farmers do; and
for the site's own fields, any soil test (organic carbon, total nitrogen, mineral nitrogen at sowing, extractable
phosphorus, pH) with its depth and year, and yields with and without fertiliser where the site has compared them.
The answers go into `dssat_cultivars.yaml`: `nitrogen.sites.<site>` (the rates grown, kg N/ha) and
`soil.sites.<site>` (the site's organic nitrogen factor, refitted to its fields).

## Hindcast verification (`crop_engine/hindcast.py`)

Does the crop outlook tell good seasons from bad ones, and does it say more than the forecasts the platform already
gives? The crop is grown in each past seasonal forecast (SEAS5 1 Oct runs, 25 members, 1993–2016) and scored
against the same crop grown in that season's observed weather (the benchmark, `climatology.json`).

The weather of a past forecast is what a forecast issued on 1 Oct of that year would have had: observed CHIRPS,
temperature and ET0 to 30 Sep; SEAS5 member k bias-corrected to CHIRPS from 1 Oct to 28 Feb (the platform's own
hindcast rain, `outputs/ecmwf_oct/ECMWF_bc_daily_all_years.nc` and the Jan–Feb extension); March from the observed
March of another calibration year (never the same year); temperature and ET0 from 1 Oct the 1993–2016 day-of-year
climatology. Each member is sown on its Agri rule 1 onset from the platform's hindcast onsets
(`outputs/ecmwf_oct/icpac_rule1/`): the assembled rain reproduces those onsets exactly (checked: 150 of 150
members at Kiboko and Kapiti in 1997, 2005 and 2010). The FAO agricultural onset rule sows each member on its FAO
water-balance onset of the same 1 Oct run (observed CHIRPS v3 and ERA5-Land to 30 Sep, then the member), computed
once by `python -m crop_engine.hindcast --fao-onsets` into `outputs/crop_engine/verification/fao_oct/` (its own
folder: the platform's run folders are untouched).

`--temperature seas5` runs the same hindcast with the weather the outlook now uses: SEAS5 member k's temperature
from 1 Oct, bias-corrected to ERA5-Land with the season's own year left out of the correction, the ET0 climatology
scaled by it, and SEAS5 March rain. Only the years whose 182-day SEAS5 file is on disk run (14–16 of 24 so far);
the climatological-temperature members of the same years are scored alongside (`climatology_same_years`,
`comparison` in `hindcast_scores_seas5t.json`), so the two are compared on equal terms.

Scores per site, crop and rule over the 24 years:

| Score | What it says |
|---|---|
| `spearman` | rank correlation of the members' median yield with the observed-weather yield |
| `rpss` | ranked probability skill score of the yield terciles (leave-one-out terciles of the observed-weather yields) against 1/3 each; not given where a third or more of the seasons failed |
| `failure_bss`, `failure_auc` | Brier skill score of the chance of crop failure against the leave-one-out failure rate, and its ROC area |
| baselines | the same correlation and ROC area for the platform's other forecasts of the season read as yield predictors: the members' median season length by the sowing rule's own method (the Agri rules' LGP for rule 1, the FAO water balance's for the FAO onset), Oct–Dec rain and the onset itself (later = worse) |

The crop forecast adds information where its scores beat the baselines'. The reference is a simulation, so these
scores measure how well the forecast weather reproduces the crop the model grows in the real weather, not yield
accuracy; county yields (`crop_engine/yields`) are the next reference. About 14,000 member seasons (one to two
hours on three workers); `--score-only` re-scores the saved members. Outputs (not committed):
`outputs/crop_engine/verification/hindcast_members.json`, `hindcast_scores.json` (`_seas5t` added with SEAS5 temperature, then the `--tag`).

Seasons the observed-weather crop had already sown before 1 Oct (an August or September onset) are known when the
forecast is issued, not forecast: the forecast sows them on the same observed date in the same observed weather.
They count in the scores above, as they would for a user, but they flatter the forecast, so every cell also has
`crop_from_oct` and `baselines_from_oct`: the same scores over the seasons not sown by 1 Oct only (at least 8),
and `n_success` / `sown_before_oct_success`, how many seasons the observed-weather crop succeeded in and how many
of those were sown before October.

### First results (November 2026, 1 Oct runs, rule 1, 1993–2016)

Rank correlation and failure ROC area over the seasons not sown by 1 Oct, crop forecast against the season-length
(Dunning LGP) forecast scored over the same seasons; *ok* = seasons the observed-weather crop succeeded in (of 24):

| Site | Early maize: r crop / LGP | AUC crop / LGP | ok | Sorghum: r crop / LGP | Bean: r crop / LGP |
|---|---|---|---|---|---|
| El Karama | **0.57** / 0.36 | 0.67 / 0.68 | 10 | **0.41** / 0.32 | 0.41 / 0.39 |
| Genco Maralal | **0.45** / 0.21 | **0.93** / 0.70 | 4 | **0.74** / 0.48 | **0.76** / 0.63 |
| Genco Tana River | 0.38 / **0.59** | 0.76 / 0.83 | 10 | 0.37 / **0.56** | 0.47 / **0.58** |
| KALRO Kiboko | 0.70 / 0.64 | 0.90 / 0.93 | 6 | 0.70 / 0.64 | 0.56 / 0.55 |
| Kapiti | 0.31 / 0.36 | 0.61 / 0.66 | 5 | 0.33 / 0.34 | 0.13 / **0.35** |
| Livemo Memerush | 0.20 / **0.51** | 0.82 / 0.86 | 4 | 0.20 / **0.45** | 0.43 / **0.51** |

- For early maize, sorghum and bean the crop forecasts are skilful (positive correlation, failure ROC area above
  0.5 at every site), but they are not
  generally better than the season-length forecast: better at El Karama and Genco Maralal, level at Kiboko and
  Kapiti, worse at Genco Tana River and Livemo. Where they are worse, yield depends on rain the onset and season
  length already capture, and the crop adds noise (sowing dates, a single soil).
- Medium maize cannot be scored at most sites: it succeeds in 0–6 of 24 seasons in the observed weather (Kapiti
  never), and the perfect scores at Genco Maralal come from its two successful seasons, both sown in August.
- Terciles (`rpss`) are not scored anywhere but one cell: a third or more of the observed-weather seasons fail.
- With all seasons counted, Genco Maralal and El Karama score higher (r 0.6–1.0) because of the August sowings.

24 seasons and 1–17 successes per cell: differences of 0.1–0.2 in r are within sampling noise. The reference is
the model in the observed weather, not measured yields.

### The FAO agricultural onset (November 2026, 1 Oct runs, 1993–2016)

The FAO onset sows more seasons that succeed (6–17 of 24 at every site but Kapiti's medium maize, against 1–17 by
rule 1), so medium maize and some terciles (`rpss`) can now be scored. Over the seasons not sown by 1 Oct, against
the FAO water balance's own season-length forecast:

| Site | Early maize: r crop / LGP | AUC crop / LGP | Sorghum: r crop / LGP | Bean: r crop / LGP |
|---|---|---|---|---|
| Genco Tana River | 0.40 / **0.63** | 0.74 / 0.78 | 0.49 / **0.74** | 0.25 / 0.29 |
| KALRO Kiboko | 0.51 / 0.62 | 0.80 / 0.85 | 0.51 / 0.63 | 0.42 / 0.42 |
| Kapiti | 0.49 / 0.48 | 0.68 / 0.68 | 0.46 / 0.47 | **0.41** / 0.24 |
| Livemo Memerush | **0.63** / 0.51 | **0.88** / 0.79 | 0.56 / 0.51 | 0.41 / 0.35 |

At El Karama and Genco Maralal 12–14 of the successful seasons are sown in August or September, which leaves too
few seasons to score from October (all-season r 0.8–0.96 there is flattered by those sowings). The conclusion is
rule 1's: the crop forecast is skilful and about level with the season-length forecast (better at Livemo and for
Kapiti's bean, worse at Genco Tana River and slightly at Kiboko).

### County yields (November 2026, maize, 1 Oct runs, 1993–2025)

The crop forecast against the county's measured Short Rains maize yields (HarvestStat Africa, dry t/ha): rank
correlation over the years with both a forecast and a county yield, against the same for the crop grown in the
observed weather and for the season-length forecast (`county` in the scores; run with `--years 1993 2025
--varieties maize_early maize_medium --tag _1993_2025_maize`; 2017–2025 are outside the SEAS5 rain correction's
calibration years). Sorghum and bean have at most two county Short Rains years and are not scored.

| Site (county, years) | Forecast | Observed-weather crop | Season-length forecast |
|---|---|---|---|
| Genco Tana River (Tana River, 14) | **0.68–0.69** | 0.31–0.51 | 0.54–0.56 |
| Kapiti (Machakos, 15) | 0.24–0.41 | 0.13–0.48 | 0.16–0.30 |
| Livemo Memerush (Kajiado, 13) | 0.13–0.23 | −0.36 to 0.13 | 0.19–0.35 |
| KALRO Kiboko (Makueni, 16) | −0.04 to 0.13 | −0.30 to 0.10 | 0.07–0.09 |
| El Karama (Laikipia, 12) | −0.17 to 0.19 | −0.09 to 0.14 | −0.31 to 0.03 |
| Genco Maralal (Samburu, 6) | −0.21 to 0.20 | −0.21 to 0.37 | −0.44 to 0.71 |

(ranges over early and medium maize and both sowing rules.) Only Genco Tana River's 0.68 is clearly above the
noise of 12–16 years (about 0.5 for 5 % significance), and there the crop forecast tracks the county's good and
bad seasons better than both the season-length forecast and the observed-weather crop. Elsewhere none of the three
tracks the county: a county average mixes sowing dates, varieties, soils and inputs a single site's crop does not
have, and at Kiboko and El Karama the site's rain is not the county's. The forecast's median over 25 members can
correlate better than the single observed-weather crop because it smooths out one season's sowing date.

### WOFOST (November 2026, `--engine wofost`)

The same 1 Oct SEAS5 forecasts of 1993–2016 (climatological temperature, both sowing rules) grown by WOFOST, each
scored against WOFOST's own observed-weather crop (`climatology_wofost.json`), as AquaCrop's are against its own:
does each model forecast its own crop? Rank correlation of the members' median yield with the observed-weather
yield, AquaCrop / WOFOST (`hindcast_scores.json` / `hindcast_scores_wofost.json`):

| Site | Early maize, FAO onset | Early maize, rule 1 | Sorghum, FAO onset | Sorghum, rule 1 |
|---|---|---|---|---|
| El Karama | 0.81 / 0.66 | 0.72 / 0.57 | 0.83 / 0.66 | 0.64 / 0.43 |
| Genco Maralal | 0.96 / 0.69 | 0.74 / 0.67 | 0.95 / 0.82 | 0.85 / 0.47 |
| Genco Tana River | 0.24 / **0.62** | 0.30 / **0.56** | 0.14 / **0.52** | 0.31 / **0.55** |
| KALRO Kiboko | 0.51 / 0.54 | 0.70 / 0.47 | 0.51 / 0.64 | 0.70 / 0.40 |
| Kapiti | 0.49 / 0.54 | 0.31 / 0.20 | 0.46 / 0.66 | 0.33 / 0.20 |
| Livemo Memerush | 0.63 / 0.63 | 0.20 / 0.23 | 0.56 / 0.61 | 0.20 / 0.54 |

WOFOST is higher in 11 of the 24 cells, equal in 1 and lower in 12: on the whole the two forecast their own crops
about equally well. WOFOST is clearly better at Genco Tana River, where AquaCrop's hindcast is weakest, and worse at
the cool sites (El Karama, Genco Maralal), where its slower development pushes grain filling past the forecast's
signal; with the FAO onset it is as good or better at Kiboko, Kapiti and Livemo, with rule 1 mostly worse. Failure
ROC areas follow the same pattern (WOFOST 0.56–1.00, AquaCrop 0.54–1.00). Neither model is the better forecaster
everywhere, which is one more reason to show both. County maize yields: WOFOST's forecast tracks Genco Tana River's
(r 0.41–0.63 over the 7 county years within 1993–2016) and not the others', as AquaCrop's.

### Sub-seasonal reforecasts (November 2026, `crop_engine/hindcast_s2s.py`)

Does the ECMWF extended range's 46-day forecast improve the crop outlook over the observations alone? From ECMWF's
extended-range reforecasts (the current model started on the same day and month of 2006–2025, 10 members, 46 days,
1.5°; `scripts/fetch_ecmwf_reforecast.py`, rain and, with `--kind temperature`, the daily maximum and minimum 2 m
temperature), started on 1 Oct, 17 Oct and 1 Nov of each year. Each member's season is observed weather to the day
before the start, the reforecast's 46 days, then the observed weather of another year (climatology) to 31 Mar. The
rain is quantile-mapped to the site's CHIRPS per lead day (±3 days) and the temperature delta-corrected to ERA5-Land
per lead day, both trained on the other years only (leave-one-out); ET0 on the forecast days is the climatology × the
member's Hargreaves ratio. Three forecasts are grown by AquaCrop, sown by rule 1 and scored against the crop grown in
the observed weather (`climatology.json`): the reference ("observations only": climatology from the start), the
forecast's rain with climatological temperature ("forecast"), and its rain and temperature ("forecast_t"). Scores per
site, crop and start: the rank correlation of the members' median yield with the observed-weather yield, the failure
Brier skill score and ROC area and the tercile RPSS, for each forecast and the reference, also over the years whose
observed sowing falls on or after the start (the season still open). 6 sites × 2 crops × 3 starts × 20 years × 10
members × 3 forecasts: 21,600 member seasons (`outputs/crop_engine/verification/hindcast_s2s.json`; about 70 minutes
with 2 workers).

Mean over the sites and crops, observations only / with the forecast's rain (rank correlation: the cells where the
reference's median yield varies, 9 of 12; failure ROC area and Brier skill score: all 12):

| Start | Rank correlation | Failure ROC area | Failure Brier skill score |
|---|---|---|---|
| 1 Oct | 0.27 / 0.36 | 0.70 / 0.71 | 0.15 / 0.21 |
| 17 Oct | 0.28 / 0.56 | 0.70 / 0.78 | 0.16 / 0.27 |
| 1 Nov | 0.41 / 0.54 | 0.77 / 0.76 | 0.22 / 0.21 |

Rank correlation, observations only / forecast rain / forecast rain and temperature, at the sites where the forecast
changes most (— where every observations-only member has the same median yield):

| Site | Early maize, 1 Oct | 17 Oct | 1 Nov | Sorghum, 1 Oct | 17 Oct | 1 Nov |
|---|---|---|---|---|---|---|
| Genco Tana River | −0.15 / 0.66 / 0.70 | −0.14 / 0.69 / 0.69 | 0.34 / 0.68 / 0.67 | −0.08 / 0.58 / 0.62 | −0.07 / 0.65 / 0.65 | 0.39 / 0.62 / 0.61 |
| KALRO Kiboko | −0.07 / −0.15 / −0.18 | −0.07 / 0.44 / 0.39 | 0.23 / 0.27 / 0.29 | −0.12 / −0.36 / −0.36 | −0.12 / 0.44 / 0.42 | 0.19 / 0.28 / 0.32 |
| Livemo Memerush | — / 0.35 / 0.35 | — / 0.31 / 0.31 | — / 0.39 / 0.36 | — / 0.37 / 0.37 | — / 0.33 / 0.33 | — / 0.44 / 0.42 |
| Kapiti | — / −0.19 / −0.24 | — / 0.49 / 0.34 | — / 0.24 / 0.19 | 0.20 / 0.13 / 0.10 | 0.20 / 0.40 / 0.43 | −0.06 / 0.12 / 0.06 |

The 46-day rain improves the crop outlook where the season is decided in its window: the rank correlation is higher
than with the observations alone in 15 of the 27 comparable cells (equal in 4, lower in 8) and the failure ROC area in
20 of 36, most of all from the 17 Oct start (0.28 → 0.56) and at Genco Tana River, where the observations alone carry
no signal (−0.15 → 0.66 on 1 Oct) and the 1 Oct and 17 Oct forecasts' failure ROC areas rise from 0.52–0.56 to
0.78–0.85. It does worse where the outcome is mostly set by the soil water and the onset already observed: El Karama
on 17 Oct, Genco Maralal and Kiboko on 1 Oct, and Kapiti, whose failure ROC area mostly falls, from 0.81–0.91
with the observations alone to 0.47–0.83. By 1 Nov the observations alone catch up (0.41 against 0.54; ROC area
equal). **Temperature adds almost nothing**: with the forecast's temperature as well as its rain, the rank
correlation changes by 0.03 on average (at most 0.15, at Kapiti and Genco Maralal on 17 Oct, both lower) and the
failure ROC area is the same (within 0.02) in 31 of 36 cells; 46 days of temperature anomaly move the season's heat
units too little to change the yield ranking. These are AquaCrop's crops; 20 years and 10 members, so a cell's
correlation is uncertain by about ±0.2.

With 90% bootstrap intervals over the years (`scripts/validate_s2s.py`, S2S_VALIDATION.md), the forecast's rain adds
skill over the observations alone (the difference's lower bound above 0) in 8 of the 36 cells: Genco Tana River
(5 of 6), Kapiti early maize on 17 Oct and Livemo Memerush on 1 Nov. Those verdicts are shown in the Crop outlook
tab beside the scores (`skill.json` "s2s" "verdicts"). The hindcast maps all 46 days with the reforecasts by lead; since
Dec 2026 the live s2s-ecmwf run corrects its ENS days 1–15 the same way (before, with the SEAS5 mapping), so the
hindcast and the run's correction now match on every forecast day.

### SEAS5 temperature (November 2026)

With SEAS5 temperature the scores barely move: over the 14 years with SEAS5 files (rule 1) the rank correlation
changes by +0.007 on average (3 cells better, 2 worse of 23, the rest unchanged) and the failure ROC area by
+0.004; over 16 years (FAO onset) by +0.006 (9 better, 8 worse) and −0.002. Most cells are unchanged because yield
ranks follow the rain (failures and sowing dates), not the temperature; the few that move go both ways by 0.05–0.2
(El Karama sorghum and Genco Maralal early maize up, Livemo early maize down), within the noise of 14–16 seasons.
SEAS5 temperature is kept in the outlook for its physical effect on development (it moves maturity by days in a
warm season), not for skill it has shown here.

## Gridded regional outlook (`crop_engine/grid.py`, pilot)

The same AquaCrop crop on every 0.25° cell of the analysis grid that grows rainfed maize in Kenya (all 47
counties, since November 2026; the first pilot took the eight eastern Short Rains maize counties, Machakos, Makueni,
Kitui, Kajiado, Embu, Tharaka Nithi, Meru and Taita Taveta, still available as `--counties eastern`).
Early-maturing maize, sown at the FAO agricultural onset of each cell's forecast, in the members of the seasonal
forecast (SEAS5 1 Oct + the latest observations). Run by the daily update right after the site outlook's
seasonal run, before the weather-model runs (`crop_engine.run_all`; run last, it was crowded out by them, 13–18 Nov
2026), within the crop outlook's time limit; published as
`tracker/data/crop/grid.json` and shown in the Crop outlook tab (*Maize across Kenya's counties*).

- **Which season the map is.** The Short Rains is the main maize season of the eastern counties only. HarvestStat's
  Long and Short Rains maize production, over the years with both reported, gives the Short Rains share: 70–83 % in
  Machakos, Makueni and Kitui, about half in Meru, Tharaka Nithi and Taita Taveta, 16–25 % on the coast and around
  the lake (Kilifi, Kwale, Siaya, Homa Bay), under 10 % in the western and Rift Valley maize counties (Trans Nzoia 0,
  Bungoma 4, Kakamega 6, Nakuru 6, Nandi 3 %), where late-maturing maize is sown in March–April. Each county row
  carries its share (`season.sr_share`; missing where HarvestStat reports annual totals only, as for Uasin Gishu), and
  a county below 25 % is marked a Long Rains county (`season.long_rains_county`): there the map is the smaller Short
  Rains crop of early maize, not the county's main harvest, which belongs to a Long Rains outlook.

- **Cells**: MapSPAM 2020 rainfed maize harvested area (5 arc-min pixels) summed to the 0.25° cells, each pixel
  given to its HarvestStat county by point in polygon; a cell is kept with at least 300 ha in the counties (276
  cells, 2.17 million ha, every one on the forecast's land grid with SoilGrids soil and ERA5-Land temperature; the
  eight eastern counties alone: 97 cells, 99 % of their rainfed maize area). Four coastal cells (Kwale, Kilifi,
  Lamu; 8,200 ha) are left out: the ERA5-Land 0.1° cell at their centre is off its land mask, without radiation,
  humidity or wind for DSSAT, and both models keep the same 272 cells (marked `.nodata` in the cache, not fetched
  again). A cell on a county border carries a weight for each county.
- **Weather, soil, sowing**: as at a site (*Inputs*), at the cell: CHIRPS and the forecast's rain members, the
  platform's ERA5-Land ET0 grid, the SoilGrids profile and the 1 Aug ERA5-Land root-zone water of the cell, the
  cell's own FAO onset (forecast members; the FAO water balance's historical onset in past seasons). Temperature:
  ERA5-Land averaged over the cell (`crop_engine/data/grid_temperature.py`: Earth Engine, the 0.05° samples of
  the cell averaged 5 × 5, as the platform's ET0; `data/crop_engine/grid/era5land_t2m_<year>.nc`, the current
  year topped up daily), then SEAS5 member k bias-corrected to it. A site takes its temperature at the point
  (Open-Meteo): on the cells holding Kapiti, Kiboko and Livemo the cell mean differs from the site's by 0.4–0.7 °C
  (warmer at Kapiti, cooler at the other two), with the same day-to-day variation (r 1.00). No WOFOST on the grid.
- **DSSAT** (CERES-Maize, the early maize cultivar) grows the same cells and members beside AquaCrop, with the
  cells' ERA5-Land solar radiation, humidity and wind (`era5land.site_met` at the cell centres, fetched once from
  Earth Engine and cached per cell), against its own normal (`grid/benchmark_dssat.json`, rebuilt when DSSAT's
  configuration or the cells change); published as `cells_dssat` and `counties_dssat` with its own county check
  against HarvestStat. `--no-dssat` leaves it out; without the cells' radiation it is left out with the reason
  in the log.
- **Normal**: the same crop in the observed weather of 1993–2025 per cell (`outputs/crop_engine/grid/
  benchmark.json`, rebuilt when the varieties, the cells or the temperature files change).
- **Counties**: the mean of the cells' yields weighted by the county's maize area in each, member by member for
  the forecast and year by year for the normal, so a county's members keep the spatial pattern of their rain.
- **Published**: per cell and county the expected (mean) yield as a percent of its 1993–2025 average, the chances
  of a below- or above-normal yield (the normal's terciles of 1993–2016; none when a third or more of the normal
  seasons failed, as at a site), the chance of crop failure (cells) and the share of the maize area that fails
  (counties, the members' median). Yields are water-limited: the anomalies are meant, not the tonnes per hectare.

Cost: the normal (97 cells × 33 seasons) takes 16 min with 2 worker processes and is made once per configuration;
a forecast (97 cells × 25 members) 8–9 min; the temperature top-up about a minute of Earth Engine.

### First results (November 2026, early maize, FAO onset)

**County normals against HarvestStat** (rank correlation over the seasons with a reported Short Rains maize yield;
detrended: Pearson after a linear trend is taken off both; about 0.5 is needed for 5 % significance over 11–16
seasons):

| County (seasons) | Grid | Detrended | The site's cell alone |
|---|---|---|---|
| Taita Taveta (14) | **+0.49** | **+0.52** | — |
| Meru (11) | +0.52 | +0.15 | — |
| Machakos (15) | +0.45 | +0.42 | +0.43 (Kapiti) |
| Kajiado (13) | +0.21 | +0.25 | +0.03 (Livemo) |
| Kitui (16) | +0.17 | +0.24 | — |
| Embu (16) | +0.12 | +0.13 | — |
| Tharaka Nithi (11) | +0.08 | +0.22 | — |
| Makueni (16) | +0.06 | +0.05 | +0.10 (Kiboko) |

(With the 1.5 m maize rooting depth, rebuilt 11 Nov 2026; with 1.0 m the values differed by up to 0.1.) The county
average tracks the reported seasons better than a single site's cell in Kajiado, on a par in Machakos and
Makueni, but only Taita Taveta is clearly above the noise (Meru's rank correlation is mostly a shared
trend). Reported county yields carry what the model leaves out (fertiliser, varieties, area planted late, pests)
and their own reporting noise; the grid is not yet evidence of county-scale skill, and the forecasts themselves
are not verified (a hindcast of the grid, as `crop_engine/hindcast.py` does for the sites, is the next check:
about 58 000 member seasons for 1993–2016, a night's run).

**The 1 Oct 2026 forecast** (observations to 5 Nov, rebuilt 11 Nov): well above normal in the south-east, where most
of the maize is (Makueni 188 %, Kitui 162 %, Machakos 162 %, Kajiado 160 % of the area-mean normal; below-normal
chances 4–12 %), above in Taita Taveta (130 %) and Embu (116 %), close to normal in Tharaka Nithi (104 %), below in
Meru (76 %, 44 % below normal). Where a cell holds a monitored site the two agreed in the first run (Kiboko's cell
204 % of normal against the site's 202 %, Kapiti's 219 % against 246 %, the cell's temperature 0.4–0.7 °C from the
site's).

**Sowing into a long dry spell** (found here; the site outlook had it too; fixed, *Delayed germination*, below).
Meru's low numbers came from cells sown at a September FAO onset (from the observed rain) followed by four to six
dry weeks: the seed waited in dry soil and germinated with the November rains, but AquaCrop-OSPy ended the season
at the maturity counted from sowing, so the crop "matured" in February with a harvest index of about 0.06 (1.6
t/ha; sown five days later, 7.8). In the first forecast 10 % of the grid's matured members (46 cells) and 14 % of
the sites' had a harvest index below 0.15.

### Regional projects (`crop_engine/regional/`, CRAFT-style, December 2026)

The grid as a configurable project, run on the job queue (*Job queue*), CRAFT's way (the CCAFS Regional Agricultural
Forecasting Toolbox): a project file names the region, the crop mask, the crops, the engines, the season and sowing
rule, the weather (observed years, the hindcast, the outlook), the aggregation and the outputs; a planner turns it
into jobs; an aggregator writes county tables, hindcast scores and a `grid.json` in the tab's format. **Opt-in: the
daily update still runs `crop_engine.grid` as before** (its output and the published `grid.json` are unchanged).

The cells, their weather, soil and sowing and the county sums are `grid.py`'s, the past forecasts
`crop_engine/hindcast.py`'s: `grid.crop_cells`, `grid.inputs`, `hindcast.season` and `hindcast.ONSETS`,
`grid.county_series`, `grid.area_mean`, `grid.verify` (now with the crop as a parameter, maize by default),
`grid.publish`, `hindcast.scores`. The package only splits the work and gathers it. Checked member by member against
those code paths run on the same cells (`python -m crop_engine.regional.check`; Taita Taveta's 13 cells, 5 Dec 2026):
the AquaCrop normal of 2005–2016 156/156 seasons identical to `run_outlook.benchmark` (as `grid.benchmark` calls it),
DSSAT's 156/156 to `grid.dssat_benchmark`'s tasks, the 2015 hindcast 325/325 member seasons to
`hindcast.simulate`, and the outlook of 30 Nov (observations to that day) 325/325 to `grid.seasonal_run` (status,
sowing and harvest dates, yield, sowings). Its `grid.json` has the published file's keys at every level (`meta` adds
`project`).

**Pilot, 5 Dec 2026: the eight eastern counties' Short Rains maize, hindcast 2015–2020.** 97 cells (0.52 million
ha of rainfed maize), early maize, the FAO onset, the 1 Oct SEAS5 runs (25 members), the normal of 1993–2025
simulated; AquaCrop for all six years, DSSAT for 2015–2016 only (its 2017–2020 jobs were cancelled to finish
before the daily update). Commands: `run kenya_sr_maize --mode hindcast --units eastern --years 2011 2016 --n 3
--out outputs/regional/pilot_eastern`, then 2011–2014 cancelled, `submit ... --years 2015 2020` and a second
worker (`python -m crop_engine.jobs --db outputs/regional/queue.db worker --queue kenya_sr_maize --n 2`), then
`aggregate ... --years 2015 2020`. The AquaCrop hindcast per county, against the same cells' crop in the observed weather
(`vs_normal`) and against HarvestStat's county yields (6 years: 2015–2020):

| County | Cells | Rank corr. with observed-weather crop | RPSS (terciles) | Rank corr. with reported yield: forecast | the normal |
|---|---|---|---|---|---|
| Embu | 7 | +0.60 | +0.37 | +0.27 | +0.64 |
| Kajiado | 21 | +1.00 | +0.80 | +0.58 | +0.58 |
| Kitui | 39 | +0.66 | +0.68 | +0.89 | +0.54 |
| Machakos | 16 | +0.89 | +0.77 | +0.75 | +0.64 |
| Makueni | 18 | +0.71 | +0.59 | +0.43 | +0.26 |
| Meru | 12 | +0.83 | +0.79 | +0.03 | −0.03 |
| Taita Taveta | 14 | +0.94 | +0.66 | +0.58 | +0.29 |
| Tharaka Nithi | 8 | +0.49 | +0.51 | +0.31 | −0.37 |

Six years is a test of the machinery, not a skill estimate: a rank correlation over 6 years needs +0.83 (one-sided) to
+0.89 (two-sided) to be significant at 5 %, and the detrended correlations in `counties_hindcast.csv` (4 degrees of freedom) are not
interpretable. The normal's correlation with the reported yields over all shared years (`counties_normal.csv`,
11–16 years) is AquaCrop +0.38 Taita Taveta, +0.34 Embu, +0.27 Machakos, between −0.18 and +0.12 elsewhere; DSSAT
similar or lower (Meru −0.60, Tharaka Nithi −0.46).

Timings on this machine (12 cores, shared with other runs that day): preparing the weather 394 s (normal 1993–2025
and six forecast years; adding four more years later took 248 s and did not redo the normal); the normal 6,402
seasons in 8 jobs, AquaCrop 0.80–0.86 s and DSSAT 0.47–0.69 s per season with 5 jobs at a time; the hindcast
625 member seasons per job, AquaCrop 0.68–1.06 s and DSSAT 0.27–0.47 s per member season with 5 at a time,
AquaCrop 0.25–0.41 s with 2 at a time. For an hour five AquaCrop jobs ran at 5.4–5.5 s per member season: the
machine had less than 0.5 GB of memory free (CPU at 15 %); with fewer jobs at a time the speed came back. Plan on
about 6 AquaCrop and 12 DSSAT member seasons per second on this machine, whatever the number of workers, and keep
1 GB free per job. In all: about 26,000 member seasons, 16:34–18:41 with interruptions.

**Sorghum outlook, eastern counties** (`run kenya_sr_sorghum --mode outlook --units eastern`, AquaCrop; DSSAT
cancelled for time): 52 cells, the 1 Oct SEAS5 run with observations to 30 Nov 2026; weather 296 s, the normal (52
cells x 33 years) 1,504 s, the outlook 573 s. Per county, the area-weighted mean yield as % of the normal's (as the maize tab):
Kitui 165 % (above normal 0.96), Makueni 168 % (0.80), Taita Taveta 156 % (0.72), Machakos 136 % (0.56), Tharaka
Nithi 110 %, Embu 97 %, Meru 76 % (below normal 1.00); Kajiado has one cell with almost no sorghum area in it and
no terciles. The sorghum variety is not calibrated for these counties (its yields reach 5–6 t/ha in Embu) and
HarvestStat has Short Rains sorghum for 2015–2016 only, so there is no county check; it shows that another crop
mask and variety run through the same path to a `grid.json`.

**The full grid hindcast** (276 maize cells, 2.17 million ha, 1993–2025, both engines): 227,700 member seasons per
engine plus 18,216 seasons of the normal; at the rates above about 10.5 h of AquaCrop, 5.3 h of DSSAT and 1 h
for the weather and the normal, so about 17 h on this machine, outside the daily update:

```
CROP_ENGINE_BASE=<main checkout> python -m crop_engine.regional run kenya_sr_maize --mode hindcast --n 3
```
A run stopped by `python -m crop_engine.jobs --db outputs/regional/queue.db stop` (or Ctrl+C) resumes where it
was when the same command is run again. 1993–2016 alone takes about 12 h; the eastern counties alone (97 cells,
1993–2025) about 6 h. Workers on other machines need the queue on a database they can all reach (Postgres; the
SQLite file must not be shared over a network drive) and the data at the same paths.

- **Projects**: `crop_engine/regional/projects/kenya_sr_maize.yaml` (the grid's maize: early maize, the FAO onset,
  every county's cells with at least 300 ha of MapSPAM 2020 rainfed maize) and `kenya_sr_sorghum.yaml` (the
  existing sorghum variety on the MapSPAM 2020 rainfed sorghum cells: 71 cells with at least 300 ha, 0.20 million
  ha; 52 cells and 0.12 million ha in the eight eastern counties). Validated on load: Kenya only (HarvestStat's
  counties, the Kenya analysis grid), 0.25° cells, MapSPAM rainfed maize, sorghum or bean, a variety of
  `varieties.yaml`, a registered engine, a sowing rule of `config.PLANTING_RULES`, counties weighted by crop area.
  `--units`, `--years`, `--engines`, `--out` override them for a run.
- **Engines** (`regional/engines.py`): `aquacrop` and `dssat` (the water-limited crop, `potential=False`, as the
  grid); another engine by name once registered (`register("apsim", Engine("apsim", "package.module:simulate",
  needs_met=True, varieties=...))`) or by its dotted path in the project file.
- **Jobs** (`regional/planner.py`): one `regional.prepare` job makes the cells' weather once for every mode asked
  (`prepare.py`: `grid.inputs` takes 1.3 GB and 1.5 min for 97 cells; each year's arrays are stored, ~1 MB per
  observed year, ~10 MB per forecast year for 97 cells), then `regional.simulate` jobs run one engine on a chunk of
  25 cells (`runner.py`): the normal one job per chunk (all years), the hindcast one per chunk and year, the
  outlook one per chunk. Every job has a dedupe key from the project's digest (what the simulations depend on), so
  a run that stopped is resumed by running the same command again, and extending the years runs only the new
  ones. A simulation job submitted before its weather exists fails and is retried after its backoff (`submit`
  for workers elsewhere); `run` runs the prepare job first.
- **The normal** is simulated by default (`normal_<engine>.json`, in the benchmark's format). With
  `weather.normal_from: operational` (or `--normal-from operational`) `grid.py`'s own normal
  (`outputs/crop_engine/grid/benchmark.json`, `benchmark_dssat.json`, made by the daily update; read only) is used
  where it is the same configuration: the same variety and rule, every project cell in it, the years 1993–2025 and
  its configuration hash the one `grid.py` would compute for its cells now. On 5 Dec 2026 it was not
  (`7cc10ab55ff3`, 24 Nov, against today's `ab827f1bb45c`; DSSAT's likewise): 1,491 of the eight eastern counties'
  3,201 cell seasons are sown on another day today, every one in 1998–2025 (the observed record changed under it;
  the next `grid.py` run rebuilds it). The hash does not cover the observed rain or the FAO onsets themselves, so
  the default is to simulate.
- **Outputs** (`outputs/regional/<project>/`, or `--out`): `normal_<engine>.json`, `hindcast_<engine>.json` (per
  cell and county: `hindcast.scores` of the forecasts against the same cells' observed-weather crop — rank
  correlation of the median, RPSS of the terciles, failure Brier skill and ROC area — and per county the rank and
  detrended correlations of the forecast's median and of the normal with the reported yields, HarvestStat, over
  at least 6 shared years), `counties_hindcast.csv`, `counties_normal.csv` (`grid.verify` of the normal),
  `grid.json` (outlook; `grid.publish`), the parts (`parts/<mode>/<engine>/<year>/<chunk>.json`), the stored
  weather and the queue (`outputs/regional/queue.db`). DSSAT's run folders go to `<out>/dssat_runs`
  (`CROP_ENGINE_DSSAT_RUNS`), not the daily update's.

```
python -m crop_engine.regional run kenya_sr_maize --mode hindcast --n 2      # normal + hindcast 1993–2025, scored
python -m crop_engine.regional run kenya_sr_maize --mode hindcast --units eastern --years 2015 2020 --n 3
python -m crop_engine.regional run kenya_sr_sorghum --mode outlook --n 2     # sorghum normal + outlook → grid.json
python -m crop_engine.regional plan kenya_sr_maize --mode hindcast           # the jobs, without queueing them
python -m crop_engine.regional submit kenya_sr_maize --mode hindcast         # queue them; workers anywhere:
python -m crop_engine.jobs --db outputs/regional/queue.db worker --queue kenya_sr_maize --n 2
python -m crop_engine.regional aggregate kenya_sr_maize --mode hindcast      # the outputs from the parts so far
```
(With the code in a worktree and the data in the main checkout: `CROP_ENGINE_BASE=<main checkout>`; everything is
still written under the worktree's `outputs/regional/`.)

## Inputs

| Input | Source | Notes |
| :--- | :--- | :--- |
| Rain 1–31 Aug | CHIRPS v3 observed (final, then preliminary; CHIRPS v2 before 26 Nov 2026, [CHIRPS_V3_SWITCH.md](CHIRPS_V3_SWITCH.md)) | |
| Rain 1 Sep – 31 Dec | the run's joined members (`scripts/forecast_runs.py`) | observed → gap days → weather forecast → SEAS5. The weather forecasts bias-corrected to CHIRPS as `scripts/blend_subseasonal.py` does: ECMWF ENS days 1–15 (s2s-ecmwf, mr-ecmwf_ens_median; since Dec 2026) and the extended range by lead with ECMWF's extended-range reforecasts, ENS first taken at their 1.5° grid points; GEFS and the deterministic models provisionally (the SEAS5 mapping for the same day); any of them provisionally when no reforecast date is within 7 days of the run. A crop run made with another correction (`forecast_runs.BC_SCHEME`, the run's `meta.bc_scheme`) is rebuilt even from the same observations |
| Rain 1 Jan – 28 Feb | SEAS5 member, quantile-mapped to CHIRPS (`onset_rules.EXT_CACHE`) | as the Agri rules |
| Rain 1–31 Mar | SEAS5 member k (1 Oct run, lead days 152–182), quantile-mapped to CHIRPS per site and day (`data/seas5.py`) | without the 182-day SEAS5 files: a declared climatological ensemble, member k the observed CHIRPS March of 1994 + (k mod 24); observed seasons use their own March |
| Tmax, Tmin | ERA5-Land at the site (Open-Meteo archive); for the s2s-ecmwf and s2s-gefs runs, the sub-seasonal model's member paired with the rain, delta-corrected to ERA5-Land by lead day, to its last day (`data/s2s_temperature.py`); then SEAS5 member k bias-corrected to ERA5-Land (`data/seas5.py`) | per member (`tmax_c (member, site, time)`); the 1993–2016 day-of-year climatology where neither is available; the source of each day in `tmax_source` (`forecast` for the sub-seasonal days) |
| ET0 | the platform's ERA5-Land FAO-56 ET0, then its climatology scaled by member k's FAO-56 Penman-Monteith ET0 over that of the climatological weather (0.5–1.5) when the SEAS5 radiation, humidity and wind files are on disk, else by its Hargreaves ET0 over the climatological temperatures' (0.7–1.3) | the same as the FAO water balance to its last day |
| Solar radiation, vapour pressure, 2 m wind | ERA5-Land at the site's 0.1° cell (Google Earth Engine), then SEAS5 member k ratio-corrected to ERA5-Land (`data/seas5.py`) when its files are on disk, else the 1993–2016 day-of-year climatology | per member (`(member, site, time)`); WOFOST's weather, and AquaCrop's through the ET0 ratio. The same fields as the platform's ET0 (`scripts/fao_era5land_gee.py`): vapour pressure at the daily mean dewpoint, wind the mean of 00/06/12/18 UTC at 10 m taken to 2 m (FAO-56 Eq. 47). Left out of a run, with the reason in its `radiation` attribute, when Earth Engine has never been reached |
| Soil | SoilGrids 2.0, six layers to 200 cm, at the site's 0.25° cell (sand, clay, organic matter) | AquaCrop's pedotransfer |
| Soil water on 1 Aug | ERA5-Land root-zone soil moisture, as the FAO water balance starts | |
| Sowing date | Agri rule 1 onset; FAO agricultural onset | unchanged outputs of the platform's methods |

**SEAS5 for the crop weather** (`crop_engine/data/seas5.py`): the 1 Oct runs of the calibration years 1993–2016
and of the season year, with daily maximum and minimum temperature and rain for 182 lead days (to 31 Mar), in
`data/seasonal_downloads_ke/ecmwf_oct_182d/` (not committed; about 3 MB a year). The corrections use the
calibration years on disk, at least 10 (`MIN_CAL_YEARS`), and say how many; CDS serves these hindcasts slowly
(hours per year) and rejects many requests at once, so download one year per request, a few at a time:

    python scripts/download_seasonal_forecasts_daily_c3s.py --models ecmwf --system ecmwf=51 --months 10 \
        --year-start 1993 --year-end 2016 --leadtime-days 182 --north 5.5 --west 33 --south -5.5 --east 42.5 \
        --variables maximum_2m_temperature_in_the_last_24_hours minimum_2m_temperature_in_the_last_24_hours \
                    total_precipitation --outdir data/seasonal_downloads_ke/ecmwf_oct_182d

and the season year's file the same way (`--years 2026`). Temperature is corrected for its mean bias by lead day:
the calibration years' member mean minus the site's ERA5-Land series on the same days, ±15-day smoothed, is
subtracted from every member, so the forecast's anomaly and member spread are kept. Member k of the temperature is member k of the rain from 1 Jan, so a dry member is also
its own temperature's member. Each run's `meta.weather` says which March rain and temperature it used; when a file
is missing the engine falls back to climatology and says so.

First check (8 Nov 2026, 13 of the 24 calibration years on disk): the SEAS5 bias against the sites' ERA5-Land is
large but steady through the season (Kiboko Tmax −1.0 to −1.2 °C, Tmin −2.3 to −2.5 °C; Kapiti Tmax +2.8 to
+3.5 °C, Tmin +1.5 to +1.9 °C, October to March), which is what a lead-day mean correction removes. The 1 Oct 2026
run is warmer than the 1993–2016 normal after correction (member median Tmax +0.2 to +1.1 °C, Tmin +1.1 to +2.0 °C,
November to March). Maize sown on 5 Nov in every member matures 4–9 days sooner than with climatological
temperature; the early maize median moves from 2.20 to 2.59 t/ha at Kiboko and from 4.88 to 4.68 t/ha at Kapiti.
In the hindcast verification SEAS5 temperature changes the skill very little (*Hindcast verification*).

**Sub-seasonal temperature** (`crop_engine/data/s2s_temperature.py`): the s2s-ecmwf and s2s-gefs runs take their
own model's daily maximum and minimum temperature for the days it forecasts, before SEAS5. Both archives the rain
comes from (dynamical.org: ECMWF IFS extended range, 101 members to day 46 at 1.5°; NOAA GEFS, 31 members to day 35
at 0.25°) carry them; the daily fetches (`scripts/fetch_ecmwf_extended.py`, `scripts/fetch_gefs_35day.py`) now also
save each run's values at the crop sites' nearest cells (`data/ecmwf_ext/ext_t2m_<run>_sites.nc`,
`data/gefs/gefs_t2m_<run>_sites.nc`; a step's maximum or minimum goes to the UTC day its period starts). The member
of each rain member is the one the rain join paired with it (ECMWF: the extended-range member picked by rank; GEFS:
the same), so a wet member keeps its own temperature; ECMWF's ENS days 1–15 have no temperature on disk and take the
extended-range run's. Correction: as SEAS5's, the mean bias by lead day (the member mean of past runs minus the
site's ERA5-Land on the same valid days, ±3-day smoothed along the lead) is subtracted from every member, keeping the
anomaly and the spread. Training runs (`python -m crop_engine.data.s2s_temperature --build ecmwf gefs`, about 45
minutes over the network, not CDS): ECMWF every second run since the archive's start (155 runs, Jan–Nov 2026), GEFS
every fifth run of 1 Aug – 31 Dec 2020–2025 (171 runs); at least 20 are needed, else the run keeps SEAS5 and says
why. ET0 on those days is the climatology scaled by the member's Hargreaves ratio. The run's `meta.weather.temperature`
names the model, its run and days.

First check (9 Nov 2026): the biases are steady along the lead, which a lead-day correction removes. GEFS (0.25°) is
within 4 °C everywhere (Genco Maralal +3.3 to +3.7 °C, the high site in a lower cell; Kiboko Tmax −0.2 to +0.5,
Tmin −1.1 to −1.8). ECMWF's 1.5° cells are far from the sites' altitude: Genco Maralal +11 °C in Tmax, Livemo −5,
El Karama −3.3, Kiboko −2.9. After correction the runs of 6–8 Nov forecast 10 Nov – 10 Dec Tmax 0.4 °C below to
2.3 °C above the 1993–2016 normal at the sites (GEFS 0.0 to +1.2, ECMWF −0.4 to +2.3, SEAS5 +0.4 to +0.9), with a
member spread of about 1.5 °C on the first forecast day.

**Sub-seasonal radiation, humidity and wind** (`crop_engine/data/s2s_met.py`): the same runs' daily solar radiation,
vapour pressure and 2 m wind, beside their temperature, for the evaporative demand (ET0) and WOFOST. ECMWF extended
range: the 24-hour mean downward short-wave flux, the 24-hour mean 2 m dewpoint (FAO-56 Eq. 14) and the mean of the
day's two 00 UTC 10 m winds; GEFS: the four 6-hour mean fluxes of the day, RH × e°(T) and the wind speed averaged over
the day's 3- or 6-hourly instants; the wind taken to 2 m (× 0.748, Eq. 47). Each is corrected as SEAS5's are: a ratio
per site and lead day, the training runs' ERA5-Land mean over their member mean on the same days, ±3-day smoothed,
clipped to 0.5–2 (the same training runs as the temperature: 156 ECMWF, 172 GEFS; `python -m crop_engine.data.s2s_met
--build ecmwf gefs`, about 75 minutes, not CDS). On the model's days ET0 is then the climatology scaled by the
member's FAO-56 Penman-Monteith ratio (as SEAS5's), in place of the Hargreaves ratio of temperature alone; the daily
fetches save the values at the sites (`*_met_<run>_sites.nc`). First check (Kiboko, days 1–10): ECMWF radiation 21.5
against ERA5-Land's 23.6 MJ m-2, vapour pressure 16.9 against 16.8 hPa, wind 1.9 against 2.2 m/s; GEFS 20.8, 15.7
hPa and 2.8 m/s against 21.0, 16.3 and 1.9.

**SEAS5 radiation, humidity and wind** (`data/seas5.py`, `MET_DIR` = `data/seasonal_downloads_ke/ecmwf_oct_182d_met/`,
not committed): the same 1 Oct runs with surface solar radiation, 2 m dewpoint and the 10 m wind components at
24-hour lead steps, downloaded one year per CDS request after the temperature files, the season year first:

    python -m crop_engine.data.seas5_download --kind met            # --after-pid N: wait for a running download

Daily radiation comes from the accumulation, vapour pressure from the dewpoint (FAO-56 Eq. 14) and the 2 m wind
from the 10 m speed (Eq. 47). The dewpoint and wind are the 00 UTC values, not daily means: the correction, a ratio
per site and lead day (the smoothed ERA5-Land site mean of the calibration years over the smoothed member mean,
0.5–2), absorbs that offset with the model's own, keeps every value positive and the forecast's anomaly and spread
as fractions. With them each member's ET0 on SEAS5 days is the ET0 climatology times the ratio of FAO-56
Penman-Monteith ET0 of the member's weather (its temperature, radiation, humidity and wind) to that of the
climatological weather; the hindcast (`--temperature seas5`) does the same. Until at least 10 calibration years and
the season year are on disk, the run says why not and keeps the Hargreaves ratio.

Every day carries its source (`precip_source`: obs_final, obs_prelim, gap, forecast, seasonal, climatology;
`tmax_source`, `et0_source`, `rad_source`: era5land, climatology, seasonal), so a
result can always be traced to what drove it.
`crop_engine.data.weather.validate` checks each run's inputs (structure, no gaps, value ranges, Tmin ≤ Tmax,
provenance codes) before any simulation.

`python -m crop_engine.data.met_check` checks the radiation, humidity and wind: FAO-56 ET0 computed from them
and the site temperature against the platform's ET0 at the site's 0.25° cell. On 8,027 days of 1993–2025 (the
platform's ET0 months) the correlation is 0.99–1.00 at every site and the mean difference 0.08–0.22 mm/day (a
0.1° point against a 0.25° cell mean), so a second engine computing its own evaporation from them sees the same
evaporative demand as AquaCrop and the FAO water balance.

## Varieties (`crop_engine/varieties.yaml`)

Maturity classes built from AquaCrop's own growing-degree-day crop files, every phenological stage scaled to the
class's maturity at a daily mean of 21 °C (mid-altitude dryland Kenya, where these maturity days are quoted) (canopy growth and decline scaled inversely):

| Variety | AquaCrop crop | Days to maturity at 21 °C | Stands for |
| :--- | :--- | ---: | :--- |
| Early-maturing maize | MaizeGDD | 115 (calibrated, kiboko_v2: about 100 at Kiboko) | Katumani / DH-series type dryland maize |
| Medium-maturing maize | MaizeGDD | 142 (calibrated, kiboko_v2: about 122 at Kiboko) | Duma 43 / mid-altitude hybrid type |
| Sorghum | SorghumGDD | 100 | Gadam type |
| Dry bean | DryBeanGDD | 75 | KAT-series type |

They are maturity classes, not cultivars. Maize and sorghum carry Kenyan practice and the trials at the sites
(`parameters` in `varieties.yaml`, used as given after the phenology scaling):

| Variety | Plants /ha | Max. canopy (CCx) | Reference harvest index (HI0) | Basis |
| :--- | ---: | ---: | ---: | :--- |
| Maize (both classes) | 44,444 (75 x 30 cm) | 0.75 | 0.324 (kiboko_v3) | Duma 43 well watered at Kiboko, 7.76 t/ha |
| Sorghum | 66,667 (75 x 20 cm) | 0.75 | 0.30 | Kiboko 2020 sorghum: median 1.75, best 3.15 dry t/ha, measured HI 0.28 |
| Dry bean | 131,579 (AquaCrop) | 0.99 (AquaCrop) | 0.40 (AquaCrop) | no bean trials near the sites |

AquaCrop's own densities (maize 75,000, sorghum 200,000 /ha) are high-input ones, and its density sets only the
initial canopy, so the maximum canopy is set with it.

## Outcomes of a member

`ok` (sown, matured), `failed_establishment` (died before its canopy reached 5 %: a false start, the seedlings
dried out), `died` (an established crop that died before maturity: canopy collapse under water stress), `too_late`
(sown too late to mature by 31 Mar), `not_sown` (no onset by the rule's search end, 15 Jan), `error` (AquaCrop
failed for the member).

**Outcome figures, each with its own denominator** (`run_outlook.outcome_rates`, the same for the forecast members
and the benchmark seasons; model errors are in none of them and are counted apart, `n_error`):

| Figure | Of | Meaning |
| :--- | :--- | :--- |
| `p_sowing_opportunity` | valid members | an onset by the rule's search end (sown, or sowable but too late): the rule's outcome, not a farmer's |
| `yield_if_sown_t_ha` | sown crops | median, 10th and 90th percentile of the yield |
| `p_establishment_failure` | sown crops | failed to establish |
| `p_failure_if_sown` | sown crops | yield below the variety's failure threshold |
| `p_failure`, `yield_t_ha` | valid members | no crop (no sowing opportunity, too late) or a failed one: the overall figures, no crop counted as no yield |

**Re-sowing.** After a failed establishment the member is sown again at the next day that meets Agri rule 1's onset
criteria after the seedlings died (`config.RESOW_RULE`, at most `RESOW_MAX` = 2 more sowings, by 15 Jan; 1 before
November 2026), as a farmer
re-sows after the next good rain, provided the variety can still mature by 31 Mar. The outcome is then the re-sown
crop's; `sowings` and `first_planting` record it, and the summary's `resown` gives the share of members re-sown.
A `died` crop can still yield: AquaCrop ends the season when the canopy collapses, often late in grain filling. A crop failure is a yield below the variety's threshold (0.5 t/ha
grain; 0.2 t/ha bean). A water-stress day is a day with transpiration below half its potential.

**Delayed germination** (November 2026, `aquacrop_adapter.patch_delayed_maturity`). A seed sown into dry soil waits
for rain: AquaCrop-OSPy 3.1.0 counts the growing degree days of the wait (`delayed_gdds`) and takes them off every
stage, the canopy and the harvest index, as FAO AquaCrop does, but its end of season (`run_single_timestep`, step
19) compared the raw sum from sowing with the crop's maturity. A crop that germinated weeks late was ended at its
sowing date's maturity, before its grain had filled. The adapter now makes that one check count from germination
(the installed library is not edited). The Meru cell sown on 20 Sep 2026, germinating on 9 Nov, yields 6.2 t/ha in
place of 1.6, harvested on 2 Mar in place of February. Over the sites, the matured members of the 1 Oct forecast
with a harvest index below 0.15 fall from 71 of 499 to 16 of 502; 70 of the benchmark's 1,584 observed seasons
change, every one to a higher yield (Genco Tana River's early maize, FAO onset: median 0.45 → 0.65 t/ha, failure
52 → 45 %); this forecast's early maize moves little at most sites (Genco Tana River 1.6 → 4.0 t/ha, Kiboko 2.9 →
2.7: a later germination fills its grain later and drier). A crop that germinates and then stalls in the dry
spell is unchanged: it counts as a failure by its yield. A rule that killed every crop not established three weeks
after its no-stress date was tried first and not adopted: it re-sowed seed that would have done well after waiting.

Below / above normal compare a run's yields with the benchmark's terciles. They are left out (null) where a third or
more of the benchmark years are crop failures, since the terciles then do not separate yields; the run's chance of
crop failure is compared with the benchmark's instead (`benchmark_p_failure`).

## Limitations

- Yields are **water-limited**: no nutrient stress, pests, diseases, weeds or management losses. They are an upper
  bound for smallholder fields; the plant densities are the recommended ones, not farmers' (often lower). The
  scenarios show what soil fertility stress, weeds and salinity would take off, at assumed levels (AquaCrop only).
- Forecast temperature is SEAS5's daily maximum and minimum with a mean-bias correction only (no variance or
  quantile correction); radiation, humidity and wind are not forecast: ET0 scales its climatology by temperature.
- Temperature members come from SEAS5 also on the days the rain comes from a sub-seasonal or deterministic model.
- Deterministic weather models are the same forecast in every member, so their near-term spread is zero.
- The season ends on 31 Mar: a crop sown so late that it cannot mature by then counts as too late (to 30 Mar when
  the next year is a leap year). March rain is SEAS5 at five to six months' lead, where its skill is small: treat
  the March spread as near-climatological. The onset and cessation forecasts keep their 28 Feb end.
- Establishment is very sensitive to the soil water on 1 Aug. ERA5-Land puts it at 4–20 % of the available water at
  most sites (the dry season), so a sowing rain followed by a dry spell often kills the seedlings (re-sown up to twice).
  At Kiboko a fixed 50 % would roughly halve the failures; without soil moisture measurements it is left as is.
- Agri rule 1 finds no onset by 15 Jan in many seasons at the drier sites (Kiboko 15 of 33, Kapiti and El Karama
  12): its "no 7-day dry spell in 21 days" criterion is rarely met there. Farmers sow anyway, so the rule-1 figures
  overstate failure there; the FAO agricultural onset sows every year.
- Sowing dates in cool sites (Kapiti, Maralal): the maturity classes are defined at 21 °C, so a medium maize or
  sorghum sown in November there needs more heat than the season gives before 31 Mar and is counted as too late.
- Soil is a 0.25° average of SoilGrids estimates, not measured (AquaCrop takes the coarse fragments' share out of each
  layer's water; DSSAT receives them as SLCF; WOFOST does not use them).
- The crop forecasts are verified against the crop grown in the observed weather (*Hindcast verification*), and
  against county yields only for their year-to-year ranking; no measured farm yields check their level.

## Yield data for calibration and validation (`crop_engine/yields/`)

Two databases, kept apart so a field-scale model is never calibrated against a county average or a modelled yield:

| Database | Sources (downloads in `data/Yield/`, not committed) | Use |
|---|---|---|
| **observations** (plots, trials) | IITA international maize trials (Kiboko 2013: early, extra-early, late entries, days to silking); Kenya soil health data (Alliance Bioversity–CIAT 2026: N-rate and management trials, incl. Kiboko); N2Africa bean trials (western Kenya 2011: sowing, flowering and maturity dates); published tables transcribed in `yields/published/` (Koima et al. 2023, sorghum at Kiboko and Ithookwe) | calibration, site checks |
| **statistics** (areas) | HarvestStat Africa v1.2 (county yields by Long / Short Rains); FAOSTAT (Kenya national, 1961–2024); MapSPAM 2020 (gridded, over each site's 0.25° cell) | regional validation and plausibility only |

```
python -m crop_engine.yields.build        # writes outputs/crop_engine/yields/ (CSV tables + report.md)
```

Each observation keeps what its source states (cultivar, sowing date and its precision, N and P, irrigation,
treatment, replicate) and is linked to its nearest monitored site (within 25 km). Yields are compared as dry matter,
the basis AquaCrop reports: the source's grain moisture where stated (12.5 % in the sorghum paper), otherwise an
assumed one (maize 15 %, sorghum 12.5 %, bean 13 %), flagged. Each site's county comes from the HarvestStat
boundaries. Each run of the build compares the engine's observed-weather benchmark with the county Short Rains
yields, year by year, and with the trials at the sites.

**Two corrections to the sources** (November 2026, `yields/observations.py`):

- **Day and month order.** The soil-health compilation writes most dates day first, but some studies month first,
  sometimes within one row: Bungoma "3/12/2010" with a Long Rains harvest on "14/06/2010" is 12 Mar, not 3 Dec.
  Day first is kept unless it contradicts the row's own harvest date (a season of 45–250 days) or its stated season
  (LR sown Feb–Jul, SR Aug–Jan); then the first reading that agrees is taken, both dates in one order first
  (Machakos "4/08/2015" to "7/12/2015", Long Rains: 8 Apr to 12 Jul). 672 sowing dates change (396 bean, 276
  maize: Machakos and Murang'a 2015, Bungoma, Butere, Kakamega and Bondo 2010, Bungoma and Migori 2012), noted in
  the row; 33 rows that no reading explains (a harvest before the sowing either way) lose their dates. Before, 618
  of the 3,346 rows with both dates had a season shorter than 45 or longer than 250 days; now none of 2,774 has.
  The Machakos 2015 nitrogen trial, read as sown on 4 Aug into dry soil, is a Long Rains trial sown on 8 Apr.
- **N2Africa twice.** The compilation carries the N2Africa trials again (doi 10.25502/VMVB-SN23/D: the same 624
  plots and yields, some dates with day and month swapped); its copies are dropped (matched on crop, year and
  yield), and the trials are kept once, from N2Africa's own files.

First comparison (November 2026):

- **Too many failed seasons.** 40–100 % of the sown benchmark seasons do not mature: sorghum at Kiboko, for
  example, fails 76–83 % of them, while the county averages about 1 t/ha in the Short Rains and the 2020–21 trial
  averaged 1.8 t/ha (dry). The two failure modes are failed establishment after a false start, which happens even
  in wet seasons (Kiboko, Short Rains 2019, sown 1 Oct), and death before maturity. Re-sowing after a failed
  establishment and a wetter starting soil are the first things to calibrate. (Not matured is not failed: a crop
  AquaCrop ends early under drought often still yields; the dashboard's failure is a yield below the threshold.)
- **Matured seasons yield too much.** Their median is 5–15 times the county average for maize and sorghum (2–4.5
  times for bean). Part of that is the missing nutrient stress: nitrogen trials at Kiboko (2013) range from 1.8 t/ha
  with no N to 7.2 t/ha at 160 kg N/ha. But matured maize medians of 5.4–12.4 t/ha exceed even the best fertilized
  plots there (7.2–7.4 t/ha), so AquaCrop's default maize and sorghum (biomass, harvest index, plant density) also
  need calibrating against the trials.
- **Year-to-year agreement with the county is weak** (detrended r from −0.7 to 0.5); only Kapiti early maize and
  Tana River medium maize (Agri rule 1) reach about 0.5. County averages are not point yields, so this is a
  plausibility check, not a score.
- What is still missing for calibration: sowing dates at the sites (the Kiboko trials give years only), Long Rains
  simulations (several trials are Long Rains), and the underlying plot data of the Kiboko sorghum and maize studies.

### First calibration (November 2026)

Re-sowing after a failed establishment, Kenyan plant densities with their maximum canopy, and a sorghum harvest
index from the Kiboko trial (see *Varieties*). Observed-weather benchmark, Short Rains 1993–2025, before → after
(failure: share of all seasons below the failure yield, as on the dashboard; matured: median of the seasons that
reached maturity, dry t/ha), FAO agricultural onset:

| Site | Early maize failure | Early maize matured | Sorghum failure | Sorghum matured | Trials at the site |
| :--- | ---: | ---: | ---: | ---: | :--- |
| Kiboko | 48 → 42 % | 5.5 → 4.8 | 61 → 52 % | 5.4 → 3.9 | maize median 4.5, high-input 6.1; sorghum 2020 median 1.75, best 3.15 |
| Kapiti | 48 → 42 % | 6.7 → 5.8 | 61 → 64 % | 7.4 → 4.6 | maize 2015 median 0.8 (low-input on-farm trial) |
| El Karama | 39 → 27 % | 8.3 → 7.2 | 46 → 36 % | 9.4 → 5.8 | none |
| Tana River | 76 → 48 % | 2.9 → 4.6 | 76 → 52 % | 2.9 → 2.4 | none |
| Maralal | 33 → 33 % | 10.7 → 9.5 | 39 → 39 % | 8.7 → 5.6 | none |
| Memerush | 55 → 52 % | 4.7 → 4.3 | 64 → 58 % | 3.7 → 2.0 | none |

In the Kiboko trial year (2020) the benchmark sorghum now yields 2.6 t/ha (FAO onset; 2.8 with rule 1, against 4.2
and 4.7 before), between the trial's median and its best entry, as a model without nutrient or disease stress
should. Still open:

- **Medium maize and the cool, wet sites yield too much when they mature**: Kiboko medium maize about 8 t/ha
  against the best trial plot's 7.4; El Karama and Maralal maize 7–13 t/ha, where there are no trials to calibrate
  against. A lower maize harvest index (0.42 takes about an eighth off) needs trials from those sites to justify.
- **Starting soil water** remains ERA5-Land's (4–20 % of the available water on 1 Aug); it is the strongest
  remaining lever on failure (see *Limitations*), and needs soil moisture observations.
- **Agri rule 1 sows no crop in 12–15 of the 33 seasons** at Kiboko, Kapiti and El Karama (see *Limitations*).
- Re-sowing rescues few seasons (1–4 of 33 per site and variety): most failures are crops that die later, under
  mid-season drought, not failed establishments.

## Calibration sets (`crop_engine/calibration/`)

A **calibration set** (`calibration/sets/<version>.yaml`) names the observations of the yield database
(`outputs/crop_engine/yields/observations.csv`, by site and obs_id prefix) that **train** a variety's parameters,
those **held out** to test them, those only **checked** against the model, and those **excluded**, each with the
reason, and the sowing windows assumed where a trial gives no date. A set is not edited once reported: a change is
a new version, so a fitted parameter can always be traced to its observations. An observation's value of a target
is in one group only (`run.validate` refuses a set that breaks this). A group can also carry **published values**
not in the database (`observed`, with their source; obs_id `lit:<set>:<group>:<n>`) and a **location** of its own
(a trial away from the site: its ERA5-Land temperatures are fetched once and cached in
`outputs/crop_engine/calibration/temps/`). Yield checks run AquaCrop in the observed weather of a season
(`model: yield` or `potential`, as the benchmark) or **under full irrigation** (`model: potential_irrigated`,
`calibration/potential.py`: net irrigation, no rain, Hargreaves ET0, a loam soil), for well-watered trials.
`fit.parameter` is `maturity_days` (phenology) or an AquaCrop crop parameter such as `HI0`, fitted by bisection to
the training groups' yields under full irrigation (`fit.share` gives another variety the same value). A set can
start from an earlier set's proposals (`base`): "before" is then `varieties.yaml`, "after" the base and the fit.

`python -m crop_engine.calibration.run --set <version> [--benchmark]` fits each variety's `maturity_days` (every
phenological stage scaled together) to the training trials' median days to silking or maturity, in the site's
ERA5-Land temperatures over every sowing date of the windows; scores the training and held-out groups before and
after (bias, MAE, range); runs the yield checks with AquaCrop in the observed weather of their seasons; and, with
`--benchmark`, the site's 1993–2025 benchmark before and after. It writes `outputs/crop_engine/calibration/
<version>/` (`report.md`, `results.json`, `fitted_varieties.yaml`). **`varieties.yaml` is never changed by it**: a
fitted value is adopted by hand, citing the set.

### kiboko_v1 (November 2026): result and decision

Training: IITA RUVT Early (25 entries, maize_early) and Evt-Lsr-W (20, maize_medium) 2013, days to silking;
Koima et al. 2023 sorghum, maturity (a weak target: one scoring date, 105 days, for every genotype). Held out: IITA
RUVT Extra-early (22) and the Striga-resistant hybrids (21). No sowing dates: Long Rains, dry season (irrigated)
and Short Rains 2013 windows.

| Variety | Days to silking / maturity at Kiboko: observed | model now | fitted | held out: bias now → fitted |
| :--- | ---: | ---: | ---: | ---: |
| maize_early (silking) | 61 (train), 59 (held out) | 41 | 61 (`maturity_days` 90 → 134) | −18 → **+2** days |
| maize_medium (silking) | 70.9 (train), 70.3 (held out) | 54 | 71 (120 → 157) | −16 → **+0.7** days |
| sorghum (maturity) | 105 | 84 | 105 (100 → 124) | none held out |

The current classes develop **16–21 days too fast** for every Kiboko trial: Kiboko (ERA5-Land, 23.3 °C) is warmer
than the classes' 21 °C reference. The fit removes the bias, and holds on the held-out trials. **It was not
adopted**, because in the Short Rains at Kiboko the fitted crops cannot be grown (benchmark 1993–2025, FAO
agricultural onset): medium maize is too late in 32 of 33 seasons, early maize fails in 61 % of seasons
(42 % now) with 8 too late, and sorghum fails in 70 % (52 %). The IITA lines are later germplasm than the
early dryland maize (Katumani, KDV, DH types) and Gadam-type sorghum that the classes stand for, and that farmers
grow in the Short Rains for exactly this reason. Next set (kiboko_v2): days to silking and maturity of the Kenyan
dryland varieties (KALRO National Performance Trials, release data) for maize_early and sorghum, keeping the IITA
trials as a held-out check of maize_medium.

The yield checks were not informative: the Short Rains 2013 killed both maize classes in the model, and
AquaCrop's yield potential stops when the crop dies, so it is not a no-stress yield there. kiboko_v2 checks yield
potential with full irrigation instead.

### kiboko_v2 (November 2026): the Kenyan varieties train the classes

Training: the **local Katumani composite** (maize_early) and **Duma 43** (maize_medium), checks of the KARI Kiboko
2012 dry-season trial under full irrigation (Ngugi, Collins & Muchira 2013, *Aust. J. Crop Sci.* 7(13), Table 5:
days to anthesis plus the anthesis–silking interval); **Gadam** at the University of Embu farm, 2020 (Shinda et al.
2021, *J. Exp. Biol. Agric. Sci.* 9(4), Table 2: flowering and maturity). Held out: the IITA 2013 trials (kiboko_v1)
and the Koima sorghum trial.

| Variety | Training: observed → model now → fitted | `maturity_days` | Held out: bias now → fitted |
| :--- | :--- | ---: | ---: |
| maize_early | Katumani silking 53 → 41 → 53 days | 90 → 115 (100 days at Kiboko) | IITA early: −19 → **−8** days |
| maize_medium | Duma 43 silking 64.7 → 55 → 65 | 120 → 142 (122 at Kiboko) | IITA late: −16.6 → **−6.6** |
| sorghum | Gadam flowering 65.3 → 65 → 56; maturity 97.7 → 117 → 100 | 100 → 87 | Koima: −21 → −32 (weak) |

- **Maize**: the fit matches the Kenyan checks at Kiboko and brings the independent IITA trials from 17–19 to
  7–8 days, the remaining gap in the direction expected (IITA lines are later germplasm).
- **Sorghum: the evidence conflicts, not fitted.** Gadam's flowering at Embu matches the current class, its
  maturity needs a shorter one; with one parameter (AquaCrop's flowering-to-maturity ratio) both cannot be met,
  and the Koima trial's single scoring date (105 days at the warmer Kiboko) contradicts both.
- **Yield level**: the classes' yield under full irrigation (fitted: early 9.4, medium 11.3 t/ha) is three times
  the Katumani check's well-watered yield (3.0) and above Duma 43's (7.8) and the IITA trials' (median 4.5, best
  7.4): every upper-bound check passes, by far too much. The harvest index and water productivity need their own
  calibration step.
- **Benchmark at Kiboko** (1993–2025, FAO agricultural onset, before → after): early maize fails in 42 → 48 % of
  seasons, none too late, matured crops 4.8 → 7.8 t/ha; **medium maize is too late in 21 of 33 seasons**: a crop
  of 122 days sown in November matures in March, after the season's end on 28 Feb. Medium maize needs the season
  past 28 Feb (P1 weather forcing) before its phenology can be adopted.

Status: proposed, not adopted (`outputs/crop_engine/calibration/kiboko_v2/`). Adopting maize_early 115 changes
the published outlook (and rebuilds every crop result on the next daily update).

### kiboko_v3 (November 2026): the maize yield level

Starts from kiboko_v2's maize phenology and fits the reference harvest index **HI0** (water productivity stays
AquaCrop's: FAO treats it as conservative for a crop) so that medium maize under full irrigation, at the trial's
density, yields what **Duma 43** yielded well watered at Kiboko in 2012 (7.76 t/ha, Ngugi et al. 2013). Early
maize takes the same value.

| | HI0 | Full irrigation, Kiboko dry season: medium / early (t/ha) | Trials: Duma 43 / Katumani / IITA median, best |
| :--- | ---: | ---: | ---: |
| varieties.yaml | 0.48 | 9.9 / 7.7 | 7.76 / 3.02 / 4.5, 7.4 |
| kiboko_v2 phenology | 0.48 | 11.5 / 9.4 | |
| **kiboko_v3** | **0.324** | **7.75 / 6.5** | |

- The fit leaves early maize at twice the Katumani check's well-watered yield (6.5 against 3.0) and above the IITA
  early trials' median (4.5): a local composite in a breeding trial is not a high-input reference, so it is checked,
  not fitted. An improved early variety's well-watered yield (KDV, DH series) would train the early class.
- A harvest index of 0.32 is low for a hybrid under full irrigation; it also carries what the model cannot see in
  the trial (fertilizer, grain moisture, plant stand). Yield alone cannot separate biomass from harvest index.
- **Benchmark at Kiboko** (1993–2025, FAO agricultural onset; varieties.yaml → kiboko_v2 phenology and v3 HI0):
  early maize fails in 42 → 52 % of seasons (yield below 0.5 t/ha), matured crops 4.8 → 5.3 t/ha; medium maize as in
  kiboko_v2 (too late in 21 of 33 seasons with the 28 Feb season end).

Status: **adopted** (November 2026, `varieties.yaml`): early maize `maturity_days` 115 and `HI0` 0.324; medium
maize `maturity_days` 142 and `HI0` 0.324 once the crop season ran to 31 Mar. Kiboko benchmark of medium maize
(1993–2025, FAO agricultural onset), 120 days and HI0 0.48 → 142 and 0.324 with the 31 Mar season: matured in 6 → 5
seasons, died of water stress 21 → 22, too late 0 → 0 (21 with a 28 Feb end), failure 46 → 61 %, median yield
1.05 → 0.4 t/ha: at Kiboko the longer crop is still growing after the Short Rains end.

## Second engine: WOFOST (`crop_engine/adapters/wofost_adapter.py`)

WOFOST 7.2 (PCSE 6.0.13, water-limited production with the classic water balance, `Wofost72_WLP_CWB`) runs on the
same tasks as AquaCrop: the same weather members, soil profile, 1 Aug soil water, sowing dates and re-sowing, and
it returns the same outcomes (ok, died, failed_establishment, too_late, not_sown, error), so either engine can run
a forecast (`run_outlook.run_tasks(..., engine="wofost")`). Since November 2026 it grows every forecast run's
members beside AquaCrop, for the varieties with a WOFOST calibration (maize and sorghum), and the Crop outlook tab
shows both (*WOFOST in the published outlook*, below); AquaCrop stays the outlook's headline.

- **Weather**: rain, Tmax, Tmin, and the solar radiation, vapour pressure and 2 m wind of the weather file
  (ERA5-Land, then SEAS5 or climatology). Its transpiration is driven by ET0, which is the task's ET0 (the
  platform's FAO-56 ET0, as AquaCrop's); PCSE's open-water and bare-soil evaporation (E0, ES0) are scaled by the
  same day's ratio of that ET0 to PCSE's own, so both engines see the same evaporative demand.
- **Crops**: the WOFOST library's tropical sets (Van Heemst 1988), `Maize_VanHeemst_1988` and
  `Sorghum_VanHeemst_1988`. There is no dry-bean set, so the bean stays AquaCrop-only.
- **Phenology**: TSUM1 and TSUM2 (their ratio kept) are scaled so the crop matures in the variety's
  `maturity_days` at 21 °C, through the crop's own development-rate table. These are the targets AquaCrop's
  phenology is scaled to, so the maize classes carry the Kiboko phenology calibration (kiboko_v2). The growth and
  partitioning parameters are WOFOST's own: the yield level is **not calibrated** to the Kenyan trials.
- **Soil**: one root zone, as the classic water balance has. Wilting point and field capacity are the SoilGrids
  layers' values averaged over the crop's maximum rooting depth (maize 150 cm, as AquaCrop's: *Maize rooting
  depth*, below); saturation and the percolation limits come from Saxton & Rawls (2006); the rootable depth is
  the 200 cm profile; the initial water is the task's fraction of the available water.
- **Outcomes**: WOFOST's crop survives drought (its leaves die back, its stems and pods keep an area), so it has no
  establishment failure of its own. A crop that never reaches 5 % canopy cover (LAI 0.085) counts as a failed
  establishment, and one whose leaves all die before development stage 1.9, or that matures with no grain, counts
  as died.

`python -m crop_engine.compare_engines` grows the benchmark's observed seasons (1993–2025, every site, both rules,
sown and re-sown exactly as the benchmark) with WOFOST and compares the two engines season by season
(`outputs/crop_engine/verification/engines.json`). First comparison (November 2026, 1,188 seasons, about two
minutes):

| Site | Early maize, FAO onset: median t/ha AquaCrop / WOFOST | failure rate | r (sown seasons) | Sorghum, FAO onset: median | failure rate |
|---|---|---|---|---|---|
| El Karama | 3.19 / 4.90 | 30 % / 3 % | 0.45 | 1.90 / 5.11 | 36 % / 3 % |
| Genco Maralal | 3.15 / 2.24 | 30 % / 15 % | 0.31 | 1.62 / 2.92 | 36 % / 9 % |
| Genco Tana River | 0.45 / 0.38 | 52 % / 52 % | 0.45 | 0.15 / 0.84 | 52 % / 46 % |
| KALRO Kiboko | 0.80 / 1.68 | 48 % / 21 % | 0.70 | 0.92 / 1.65 | 48 % / 15 % |
| Kapiti | 0.86 / 2.35 | 36 % / 24 % | 0.69 | 0.74 / 1.92 | 42 % / 24 % |
| Livemo Memerush | 0.07 / 0.82 | 55 % / 42 % | 0.81 | 0.07 / 0.86 | 58 % / 33 % |

- The engines agree on which seasons are good: the rank correlation of the sown seasons' yields is 0.40–0.87 in
  most cells (0.04–0.38 in five: medium maize at El Karama and Genco Maralal, early maize at Genco Maralal, Genco
  Tana River sorghum with the FAO onset), and they agree on failure or not in 61–100 % of seasons.
- WOFOST fails less and yields more at most sites, because it has no seedling death: a dry spell after sowing,
  which kills AquaCrop's seedlings, only slows WOFOST's crop. The difference is largest where false starts are
  common (Kiboko, Kapiti, Livemo: failure rates 12–34 points lower with the FAO onset).
- WOFOST's crops take longer (median 9–51 days more to harvest; part of that is AquaCrop's dead crops ending
  early) and yield less at cool Genco Maralal (1,780 m), where its slower development pushes grain filling into
  the dry season.
- Neither engine is checked against measured yields here: the Kiboko trials (maize 4.5 t/ha median, well managed)
  are not farmers' rain-fed seasons.

### WOFOST's maize yield level (November 2026, `crop_engine/calibration/wofost.py`)

As kiboko_v3 did for AquaCrop: medium maize under full irrigation (WOFOST's potential production, `Wofost72_PP`)
at KARI Kiboko in the 2012 dry season, sown every 14 days from 1 Jun to 31 Jul, should yield Duma 43's 7.76 t/ha
(Ngugi et al. 2013). WOFOST has no harvest index, so the fitted parameter is **AMAXTB_scale**, one factor on the
light-saturated leaf photosynthesis table (a standard WOFOST calibration parameter); phenology stays on AquaCrop's
calibrated targets.

| | AMAXTB_scale | Full irrigation, Kiboko: medium / early maize (t/ha) | Trials: Duma 43 / Katumani / IITA median |
| :--- | ---: | ---: | ---: |
| WOFOST's table (Maize_VanHeemst_1988) | 1.0 | 11.2 / 10.0 | 7.76 / 3.02 / 4.5 |
| **calibrated** | **0.511** | **7.78 / 6.2** (2013 sowings 6.1) | |

Status: **adopted** (`varieties.yaml`, both maize classes: `wofost: {AMAXTB_scale: 0.511}`). Halving the leaf
photosynthesis is not a physiological value: as AquaCrop's low HI0 (0.324), it carries everything the trial had and
the model does not see (fertilizer, the trial's density, grain moisture). The early class shares it, as in
kiboko_v3, and lands where AquaCrop's does (6.2 against 6.5 t/ha), both above the Katumani check. Sorghum keeps
WOFOST's own table: no well-watered sorghum trial near the sites.

The engine comparison with the calibrated maize (FAO onset, every season counted):

| Site | Early maize: median t/ha AquaCrop / WOFOST | failure rate | r (sown seasons) | Sorghum: median t/ha (uncalibrated) | failure rate |
|---|---|---|---|---|---|
| El Karama | 3.19 / 2.94 | 30 % / 9 % | 0.70 | 1.90 / 5.11 | 36 % / 3 % |
| Genco Maralal | 3.15 / 1.02 | 30 % / 36 % | 0.47 | 1.62 / 2.92 | 36 % / 9 % |
| Genco Tana River | 0.45 / 0.21 | 52 % / 64 % | 0.32 | 0.15 / 0.84 | 52 % / 46 % |
| KALRO Kiboko | 0.80 / 0.86 | 48 % / 39 % | 0.78 | 0.92 / 1.65 | 48 % / 15 % |
| Kapiti | 0.86 / 0.96 | 36 % / 36 % | 0.80 | 0.74 / 1.92 | 42 % / 24 % |
| Livemo Memerush | 0.07 / 0.40 | 55 % / 55 % | 0.87 | 0.07 / 0.86 | 58 % / 33 % |

Maize now agrees between the engines at most sites (rank correlation of the sown seasons 0.27–0.89 over all maize
cells, agreement on failure or not 64–94 %). The remaining differences are structural: AquaCrop's seedlings die in
a dry spell after sowing and WOFOST's do not, and WOFOST develops more slowly at cool Genco Maralal (1,780 m), so
its grain fills in the dry season.

### Maize rooting depth (November 2026)

The two engines' maize had different maximum rooting depths: AquaCrop's MaizeGDD file 2.3 m, WOFOST's
Maize_VanHeemst_1988 0.75 m. Where both crops matured, WOFOST's early maize yielded much less (Kapiti 2.9 against
4.8 t/ha, El Karama 5.1 against 7.3). FAO-56 (Table 22) gives maize 1.0–1.7 m; both engines now use **1.5 m**
(`varieties.yaml`, both maize classes: AquaCrop `Zmax: 1.5`, WOFOST `RDMCR: 150`), and WOFOST's soil is averaged
over that depth. WOFOST's sorghum keeps its crop file's 1.5 m (AquaCrop's SorghumGDD 1.8 m: no change made).

The depth was chosen on the observed seasons 1993–2025, all six sites, both maize classes, FAO onset sowing
(396 seasons, each depth in each engine):

| Early maize, median t/ha where both matured, AquaCrop / WOFOST | 2.3 / 0.75 m (before) | 1.5 / 1.5 m (adopted) | 1.2 / 1.2 m | 1.0 / 1.0 m |
|---|---|---|---|---|
| El Karama | 7.33 / 5.13 | 6.16 / 5.65 | 5.15 / 5.67 | 4.22 / 5.74 |
| Genco Maralal | 6.89 / 2.41 | 4.82 / 3.24 | 3.81 / 3.25 | 3.20 / 3.05 |
| Kapiti | 4.82 / 2.89 | 4.47 / 3.84 | 4.22 / 3.91 | 4.25 / 3.99 |
| KALRO Kiboko | 5.25 / 1.86 | 5.32 / 1.86 | 5.34 / 1.86 | 5.00 / 1.86 |
| Rank correlation with the county Short Rains maize yields (HarvestStat, 12–16 years a site, mean of 5 sites) | 0.11 / 0.06 | 0.13 / 0.06 | 0.12 / 0.06 | 0.11 / 0.05 |

- A common 1.5 m cuts the engines' gap by two thirds or more at Kapiti, El Karama and Genco Maralal; medium
  maize's gap halves (El Karama 8.67 / 2.77 → 6.68 / 3.77 t/ha). The county correlation does not tell the depths
  apart.
- Shallower roots cut AquaCrop's yields steeply at the cool, deep-soil sites (Genco Maralal early maize, every
  season: 3.15 t/ha at 2.3 m, 1.17 at 1.5 m, 0.29 at 1.0 m) and change WOFOST's little: its roots grow 1.2 cm a
  day from 10 cm, so they are under 1 m deep at flowering whatever the maximum.
- Over every season, AquaCrop's early maize falls at El Karama (3.19 → 2.38 t/ha) and Genco Maralal (3.15 → 1.17;
  failure rate 30 → 42 %); the other sites change by 0.03 t/ha or less. WOFOST's early maize rises at Genco Maralal
  (1.02 → 1.64; failures 36 → 18 %) and Kapiti (0.96 → 1.08). The calibrations stand: under full irrigation the
  rooting depth does not limit the crop (AquaCrop's medium maize at Kiboko, kiboko_v3's sowings: 7.75 t/ha at 2.3
  and at 1.5 m; WOFOST's potential production has no water balance).

**Kiboko's gap is WOFOST's soil evaporation, and it is left as it is.** Deeper roots do not move WOFOST's Kiboko
maize (1.86 t/ha where both mature); halving its bare-soil evaporation (ES0) does (4.92, against AquaCrop's 5.32).
The gap is how much water WOFOST's bare soil loses before the canopy closes, but the evidence does not support
cutting it:
- Halving ES0 lowers WOFOST's correlation with the county yields from 0.06 to −0.03 (Genco Maralal −0.19 →
  −0.59, El Karama 0.06 → −0.15); a quarter less, to 0.00.
- The Kiboko trials cannot decide it. Against the 2013 trials (season not recorded; compared with the Short
  Rains), both engines' crops are far below them (IITA median 4.5 t/ha, the 0 N plots 1.76): AquaCrop's early
  maize 1.50 t/ha (died), WOFOST's 0.84, and halving ES0 does not raise it (0.78). Kiboko is KALRO's
  managed-drought station, and the trials' irrigation is not recorded, so they are not a rain-fed season to
  calibrate the water balance on.
The remaining Kiboko difference is structural, like AquaCrop's seedling death; WOFOST's multi-layer balance does
not close it either (it makes Kiboko's maize drier still: *Water balance*, below).

### Sorghum (November 2026, `crop_engine/calibration/sorghum.py`)

No irrigated or fully watered Gadam trial was found in East Africa (a literature search: KALRO and ICRISAT reports,
journals). Two things were done with what exists.

**Phenology, flowering set apart from maturity.** A variety may now carry `flowering_days`, its days to flowering
at 21 °C, apart from `maturity_days`: AquaCrop's HIstart (yield formation then runs to maturity) and WOFOST's TSUM1
(TSUM2 the rest). Fitted to Gadam at the University of Embu farm (LR 2020, Shinda et al. 2021: flowering 65.3,
maturity 97.7 days), the class becomes `maturity_days` 85 with `flowering_days` 59, and matches both (65 and 98
days). It was **not adopted**: at Kiboko that crop matures in 71 days for Short Rains sowings, below the catalogues'
75–90 days (KALRO "2.5–3 months"; seed trade 85–90) and far from the Koima trial's 105 (a single scoring date), and
its no-water-stress yield there falls from 4.97 to 4.14 t/ha, below the fertilised Gadam yields measured that
season 40 km away (next paragraph). The class keeps 100 days (84 at Kiboko) and the crop file's flowering, which
already matches Embu's (65 days). The script applies this rule itself: a fit is adopted only if it passes the
Kiboko checks.

**WOFOST's yield level matched to AquaCrop's.** AquaCrop's sorghum keeps HI0 0.30 (the Kiboko trials' harvest index
0.28). Its no-water-stress yield at Kiboko, sown every 14 days from 20 Oct 2012, is 4.97 t/ha; the best fertilised
Gadam at KARI Kampi ya Mawe that season yielded 4.86 (N75-P50) and 5.39 t/ha (NP50 + 10 t manure), rainfed, over
540 mm (Mwadalu et al. 2022, *IJAEB* 15(1), Tables 2–3): AquaCrop's level is at the floor of that check, not above
it. WOFOST's `AMAXTB_scale` is fitted so its potential production over the same sowings equals AquaCrop's: **0.75**
(WOFOST's own table gives 5.73 t/ha). Adopted (`varieties.yaml`): the two engines now share the sorghum yield level
and differ only in how they respond to water, so sorghum joins maize in the published outlook's second model.
Open: a Gadam yield under full irrigation would test both; the one harvest index above 0.5 found (0.60 at Rongai,
Karanja et al. 2014) against Koima's 0.26–0.31 leaves HI0 0.30 uncertain.

### WOFOST in the published outlook (November 2026)

`run_outlook` grows every run's members with WOFOST too, for every variety with a `wofost:` calibration (both maize
classes and sorghum; the bean has no WOFOST crop set), on the AquaCrop tasks themselves: the same weather members,
soil, 1 Aug water, sowing dates and re-sowing. Each result keeps WOFOST's summary and members beside AquaCrop's
(`results[variety][rule]["wofost"]`); the tab's data carries them (`<source>.json` and `index.json` "wofost"), and
the Crop outlook tab shows the two models side by side for the chosen forecast (yield if sown, 8 in 10 sown crops,
failure if sown, matured, harvest; how far the medians differ and the share of members on which the two agree about
failure) and a WOFOST column in the table of every forecast. It costs about a minute a run (900 member seasons in
60–78 s with 3 workers). WOFOST has no observed-weather benchmark in the tab: the engine comparison above
sets the two against each other over 1993–2025. `--no-wofost` leaves it out.

First result (seasonal run of 1 Oct 2026, observations to 5 Nov; yield if sown, median t/ha, AquaCrop / WOFOST;
FAO agricultural onset):

| Site | Early maize: yield if sown, AquaCrop / WOFOST | Failure if sown | Sorghum: yield if sown | Failure if sown |
|---|---|---|---|---|
| El Karama | 1.1 / 1.1 | 36 % / 28 % | 0.7 / 3.1 | 48 % / 8 % |
| Genco Maralal | 0.0 / 0.4 | 65 % / 59 % | 0.0 / 1.0 | 62 % / 38 % |
| Genco Tana River | 1.6 / 0.1 | 0 % / 100 % | 0.7 / 0.2 | 0 % / 100 % |
| KALRO Kiboko | 3.2 / 2.3 | 24 % / 12 % | 3.3 / 3.2 | 24 % / 8 % |
| Kapiti | 5.7 / 3.1 | 12 % / 20 % | 4.1 / 4.4 | 20 % / 8 % |
| Livemo Memerush | 1.4 / 1.1 | 44 % / 28 % | 1.2 / 2.1 | 44 % / 24 % |

The two models agree within 0.3 t/ha on early maize at El Karama and Livemo and on sorghum at Kiboko and Kapiti;
WOFOST fails less almost everywhere, as over 1993–2025, because its seedlings slow in a dry spell where AquaCrop's
die. Two differences stand out. At Kapiti WOFOST's early maize yields 3.1 against 5.7 t/ha. At Genco Tana River
WOFOST's crops sown on 3 Sep hardly grow (biomass 0.3 t/ha, peak leaf area 0.12) where AquaCrop's reach 10 t/ha:
the soil starts the season almost dry (5 % of its available water on 1 Aug), the crop is sown on 3 Sep and gets
4 mm in the next 16 days, then 146 mm, then 20 dry days. WOFOST's seedlings, stunted in those first two weeks, never
rebuild their leaf area; AquaCrop's canopy stops and grows again with the rain. With rain every day the same WOFOST
crop yields 3.8 t/ha (5.6 when also 4 °C cooler). It is not WOFOST's one-zone water balance: its multi-layer balance
does no better there (*Water balance*, below). It is a difference of model structure, which is what showing both is
for: at Tana River this season the outlook depends on the model.

**WOFOST's own benchmark** (`climatology_wofost.json`, `run_outlook.wofost_benchmark`): WOFOST grown in the observed
weather of 1993–2025, sown and re-sown as AquaCrop's benchmark (1,188 seasons, about two minutes with 3 workers),
rebuilt only when WOFOST's own configuration changes (`wofost_hash`: varieties, rules, sites, season, PCSE and the
WOFOST adapter), not AquaCrop's. WOFOST's summaries carry their own normal range (`vs_benchmark`) and the tab shows
"AquaCrop, simulated past seasons" and "WOFOST, simulated past seasons" in the two-model panel, so each model's
forecast is read against its own model's normal.

### Water balance: WOFOST's multi-layer balance tested (November 2026)

`water_balance: "mlwb"` in a task (or `compare_engines --water-balance mlwb`) runs WOFOST 7.3's multi-layer water
balance (`Wofost73_WLP_MLWB`) on the SoilGrids layers themselves (each layer's retention anchored at its own field
capacity, 33 kPa, and wilting point, 1500 kPa; Campbell-type between and beyond them, Saxton & Rawls 2006; the layer
holding the crop's maximum rooting depth split there, as PCSE needs; initial water the task's fraction of every
layer's available water, as AquaCrop's). WOFOST 7.3 with the classic balance gives exactly 7.2's results, so the
version is not what differs. Over the 1993–2025 observed seasons (FAO onset):

| Site | Early maize median t/ha: AquaCrop / WOFOST one-zone / multi-layer | Failure rate | Sorghum median | Failure rate |
|---|---|---|---|---|
| El Karama | 3.19 / 2.94 / 1.29 | 30 / 9 / 18 % | 1.90 / 4.15 / 2.24 | 36 / 3 / 12 % |
| Genco Maralal | 3.15 / 1.02 / 0.79 | 30 / 36 / 42 % | 1.62 / 2.52 / 1.78 | 36 / 12 / 18 % |
| Genco Tana River | 0.45 / 0.21 / 0.08 | 52 / 64 / 79 % | 0.15 / 0.52 / 0.19 | 52 / 48 / 67 % |
| KALRO Kiboko | 0.80 / 0.86 / 0.21 | 48 / 39 / 73 % | 0.92 / 1.34 / 0.57 | 48 / 18 / 48 % |
| Kapiti | 0.86 / 0.96 / 0.21 | 36 / 36 / 70 % | 0.74 / 1.69 / 0.35 | 42 / 24 / 52 % |
| Livemo Memerush | 0.07 / 0.40 / 0.06 | 55 / 55 / 85 % | 0.07 / 0.69 / 0.31 | 58 / 42 / 70 % |

The multi-layer balance makes WOFOST's maize drier, failing in 70–85 % of the seasons at Kiboko, Kapiti and Livemo
(AquaCrop 36–55 %), and does not change Tana River's result; its sorghum lands closer to AquaCrop's level, and its
rank agreement with AquaCrop is about the same (0.22–0.84 against 0.28–0.87). **Not adopted**: the outlook keeps
WOFOST 7.2's one-zone balance, which agrees better with AquaCrop on maize; the option stays for tests.

## Third engine: DSSAT (`crop_engine/adapters/dssat_adapter.py`)

DSSAT CSM 4.8 runs on the same tasks as AquaCrop and WOFOST: the same weather members, soil profile, 1 Aug soil
water, sowing dates and re-sowing, and it returns the same outcomes (`run_outlook.run_tasks(..., engine="dssat")`).
It uses CERES-Maize, CERES-Sorghum and CROPGRO-Dry bean, so unlike WOFOST it grows the bean too. Since November 2026
it grows every forecast run's members beside AquaCrop and WOFOST, with its own observed-weather benchmark and
hindcast, and the Crop outlook tab shows it (*DSSAT in the published outlook*, below). Its outlook is water-limited,
as the other engines'; its nitrogen balance runs apart, weekly, at assumed fertiliser rates (*Nitrogen*, below).

- **The program**: DSSAT's own model (`dscsm048.exe`, the open-source DSSAT CSM 4.8 build), not a
  re-implementation. `python -m crop_engine.adapters.dssat_adapter --install` puts it and DSSAT's standard data
  (cultivar, ecotype and species files, the CO2 series) into `data/crop_engine/dssat/` (not committed), from the
  DSSATTools 3.0.2 wheel on PyPI, its SHA-256 checked; none of DSSATTools' Python code is used.
- **A run**: each task gets a folder under `data/crop_engine/dssat/run/` holding the experiment file (one treatment
  per member, each with its own weather file and sowing date), the members' weather files, the site's soil
  profile and DSSAT's run profile; `dscsm048.exe A` runs every treatment at once, and the folder is removed after
  `Summary.OUT` and `PlantGro.OUT` are read. DSSAT reads at most about 80 characters of a path in its run profile,
  so the paths are given as Windows short names (`D:\OPERAT~1\...`). A member DSSAT could not run is retried alone,
  then reported as an error.
- **Weather**: rain, Tmax, Tmin, solar radiation, vapour pressure and 2 m wind, as WOFOST's. DSSAT cannot be given
  an ET0 series: it computes its own FAO-56 Penman-Monteith reference ET from the same radiation, humidity and
  wind as the platform's ET0.
- **Soil**: the SoilGrids layers, as AquaCrop's: wilting point and field capacity as DSSAT's lower and drained
  upper limits, saturation and conductivity from Saxton & Rawls (2006) as WOFOST's, organic carbon from organic
  matter. The roots grow to the variety's rooting depth (maize 1.5 m, as the others: the root growth factor is 0
  below it, and the layer holding that depth is split there).
- **Varieties**: `crop_engine/dssat_cultivars.yaml`, apart from `varieties.yaml` so the outlook's configuration
  does not change with them. Each variety starts from a cultivar of DSSAT's own files: Katumani Composite B-II
  (early maize), H512 (medium maize), CSH-1 (sorghum) and Canadian Wonder (dry bean, grown in Kenya).
- **Outcomes**: as the other engines'. No emergence, or a canopy that never reaches 5 % cover (LAI 0.085), is a
  failed establishment; physiological maturity with grain is ok; a crop alive but not mature at the season's end
  is too late; any other crop that stops is died.

### DSSAT's calibration (November 2026, `crop_engine/calibration/dssat.py`)

The same targets as AquaCrop's and WOFOST's, with every coefficient kept within the range of DSSAT's own cultivar
file (its MINIMA and MAXIMA lines). A target out of reach there is reported, not forced
(`outputs/crop_engine/calibration/dssat/result.json`):

| Variety | DSSAT cultivar | Days to maturity at 21 °C, DSSAT's → fitted (target) | Yield level |
|---|---|---|---|
| Early maize | KY0018 Katumani Composite B-II, P1 125 → 96 | 120 → 115 (115) | G2, G3 × 1.48, as medium maize |
| Medium maize | KY0010 H512, P1 333 → 299 | 146 → 142 (142) | G2, G3 × 1.48: 3.78 → 7.76 t/ha (Duma 43, 7.76) |
| Sorghum | IB0026 CSH-1, P1 and P5 at DSSAT's minimum | 151 → 109 (100: not reached) | G2 × 0.86: 6.12 → 4.95 t/ha (AquaCrop's 4.97) |
| Dry bean | IB0014 Canadian Wonder, phases × 1.04 | 73 → 75 (75) | DSSAT's own; checked against 14 bush-bean trial-seasons (*DSSAT's bean against Kenyan bean trials*) |

- **Phenology**: the maturity_days at 21 °C with no water stress, as the other engines'. Maize: only the juvenile
  phase P1 is fitted. DSSAT's early and late Kenyan cultivars differ mostly there, and scaling P5 as well would put
  it below DSSAT's minimum (580 °C d). Sorghum cannot be a 100-day crop in DSSAT: three of its phases (PANTH, P3,
  P4) are fixed in DSSAT's file, and with P1 and P5 at their minimum it still takes 109 days at 21 °C, 9 days
  longer than the class's 100 (about 22 days more to harvest than AquaCrop's at Kiboko, part of that AquaCrop's
  dead crops ending early).
- **Maize yield**: no water stress at KARI Kiboko, sown every 14 days from 1 Jun to 31 Jul 2012, against Duma 43
  well watered there (7.76 t/ha, Ngugi et al. 2013), WOFOST's calibration trial. G2 (kernels per plant) alone
  reaches only 6.9 t/ha at its maximum (990), so G2 and G3 (the kernel filling rate) take one factor together.
  Early maize, with the same factor, yields 4.96 and 4.81 t/ha in the checks, against 3.02 for the Local Katumani
  composite and 4.5 for the IITA 2013 median (upper bounds, as for WOFOST).
- **Sorghum yield**: matched to AquaCrop's no-water-stress yield at Kiboko for the Short Rains 2012 sowings, as
  WOFOST's was (*Sorghum*).

### DSSAT's bean against Kenyan bean trials (November 2026, `crop_engine/calibration/bean.py`)

`python -m crop_engine.calibration.bean` grows DSSAT's bean, as the outlook grows it, at the bean trials of the
yields database: sown on each trial's date, in that season's weather at the trial (CHIRPS rain of its cell, ERA5-Land
temperature, radiation, humidity and wind at the point, fetched for the trials' window only and cached in
`data/crop_engine/bean_trials/`), on its cell's SoilGrids profile, from 60 days before sowing with half the soil's
available water. Plots with a sowing day, coordinates and a season within 1993–2025, three or more per trial-season,
grouped by study, place and sowing date: **14 bush-bean trial-seasons (732 plots, 9 places, Long and Short Rains
2010–2011)** in Busia, Siaya, Kakamega, Bungoma and Migori. Climbing beans (N2Africa's CB experiments; Kenya Tamu
MAC 34, Kenya Mavuno MAC 64 and the Rwandan climbers) and plots with no cultivar are grown as context only: DSSAT's
Canadian Wonder is a bush bean. Kenya Umoja (AFR 708) is a bush bean, as N2Africa's BB experiments class it.

**The test, set before the runs.** These are farmers' fields and on-farm trials, limited by phosphorus, diseases
and pests as well as water, so they bound the model from below only: a model without those limits should yield at
least what each trial-season's best plots yielded (their 90th percentile). The yield level is kept if it does so in
at least 75 % of the trial-seasons. (`outputs/crop_engine/calibration/dssat/bean.json`, `bean_trials.csv`.)

| Bush bean, 14 trial-seasons | Plots | DSSAT |
|---|---|---|
| Yield, median of the trial-seasons | 0.49 t/ha (best plots 0.84; the highest plot 2.2) | 4.03 t/ha water-limited; 4.11 without water stress; 3.38 nitrogen-limited (fixing, no fertiliser) |
| At or above the best plots | | **14 of 14: kept** |
| Seasons ranked (Spearman, plots' median) | | 0.06 |
| Days to 50 % flowering (N2Africa, 4 trials) | 30–40 | 2.5 days earlier on average |
| Days to maturity (N2Africa, 4 trials) | 79–93 | 17 days earlier on average (67–74) |

- **The level passes the only test these plots allow, and it is a weak one.** DSSAT is 4–5 times the plots, and
  near its own potential in most seasons (western Kenya was seldom short of water: 1 of 14 seasons, Bondo SR 2010,
  lost half its yield to drought), so the test cannot show the level is too high; the gap is phosphorus, disease
  and management, which no model of the engine represents. The highest bush-bean plot (2.2 t/ha) is about half of
  DSSAT's 4.1 t/ha without water stress. **Still open: a well-managed, well-watered bush-bean trial** would test
  the level from above.
- **No ranking.** DSSAT does not rank the trial-seasons (0.06): the plots' year-to-year differences are not water.
- **Phenology.** Flowering matches. Maturity is 17 days earlier than Kenya Umoja's and the KK lines' in western Kenya
  (N2Africa's trials at about 1,500 m): the class is the 75-day KAT type of the eastern drylands (KAT B1, B9, X56), not these mid-altitude western
  varieties, so it is not refitted.
- **Starting water.** A quarter or three quarters of the available water instead of half changes a trial-season's
  yield by at most 0.36 t/ha (the bush median 4.06 and 4.04 against 4.03).
- **On CHIRPS v3** (5 Dec 2026; the rain of each trial's cell from the record in use): unchanged. 14 of 14 bush-bean
  trial-seasons at or above the best plots (kept), median 4.05 t/ha (4.03 on v2), ranking 0.09 (0.06), flowering
  and maturity as before (the bean's phenology does not depend on the rain).

### DSSAT against AquaCrop and WOFOST (November 2026, `compare_engines --engine dssat`)

`python -m crop_engine.compare_engines --engine dssat` grows the benchmark's observed seasons (1993–2025, every
site, every crop and rule: 1,584 seasons, about four minutes with two workers) with DSSAT, sown and re-sown exactly
as the benchmark, into `outputs/crop_engine/verification/engines_dssat.json`. The WOFOST columns are its own
benchmark's (`climatology_wofost.json`, rebuilt 11 Nov with the 1.5 m maize roots), over the same seasons. The
FAO agricultural onset; a failure or no sowing counts as no yield:

| Site | Early maize: median t/ha AquaCrop / WOFOST / DSSAT | failure rate | r, AquaCrop–DSSAT | Sorghum: median | failure rate | Bean: median AquaCrop / DSSAT | failure rate |
|---|---|---|---|---|---|---|---|
| El Karama | 2.38 / 2.67 / 4.96 | 33 / 9 / 6 % | 0.81 | 1.90 / 4.13 / 3.10 | 36 / 3 / 6 % | 0.84 / 1.06 | 33 / 6 % |
| Genco Maralal | 1.17 / 1.64 / 4.21 | 42 / 18 / 12 % | 0.65 | 1.62 / 2.50 / 2.03 | 36 / 12 / 15 % | 1.46 / 1.07 | 24 / 12 % |
| Genco Tana River | 0.45 / 0.20 / 1.85 | 52 / 64 / 24 % | 0.55 | 0.15 / 0.53 / 0.68 | 52 / 48 / 42 % | 0.47 / 0.31 | 39 / 46 % |
| KALRO Kiboko | 0.83 / 0.84 / 3.52 | 48 / 39 / 15 % | 0.79 | 0.92 / 1.34 / 1.51 | 48 / 18 / 18 % | 0.68 / 1.14 | 27 / 12 % |
| Kapiti | 0.86 / 1.08 / 2.82 | 42 / 33 / 15 % | 0.80 | 0.74 / 1.63 / 1.44 | 42 / 24 / 21 % | 0.56 / 0.80 | 27 / 18 % |
| Livemo Memerush | 0.07 / 0.42 / 1.40 | 58 / 52 / 30 % | 0.84 | 0.07 / 0.69 / 0.65 | 58 / 42 / 39 % | 0.21 / 0.28 | 48 / 39 % |

- **The same good and bad seasons**: the rank correlation of the sown seasons' yields, AquaCrop against DSSAT, is
  0.73 at the median (0.21–0.90 over 45 site, crop and rule cells; only the bean at Genco Tana River with the FAO
  onset is below 0.4), above AquaCrop against WOFOST (0.67) and close to DSSAT against WOFOST (0.76). The two
  agree on failure or not in 82 % of seasons at the median (55–97 %).
- **DSSAT fails less** (12 points less than AquaCrop at the median, up to 33), as WOFOST does: its seedlings die
  only when the seed does not germinate within 15 days of sowing, so a dry spell after emergence slows the crop
  but does not kill it. That is AquaCrop's most common failure at Kiboko, Kapiti and Livemo.
- **Early maize yields most in DSSAT**, three to four times AquaCrop's at Kiboko, Kapiti and Genco Maralal, and the
  yield level is not why: with no water stress at Kiboko DSSAT's early maize yields 5.0 t/ha, below AquaCrop's 6.5
  and WOFOST's 6.2 (kiboko_v3, *WOFOST's maize yield level*; all three take medium maize's factor and are checked,
  not fitted, against the Local Katumani composite's 3.02, which kiboko_v3 judged no high-input reference), so it
  is not refitted. The difference is how the crop dies (early maize, both rules, every site): in the 76 seasons
  both engines mature, they yield alike (median 4.93 and 4.85 t/ha); in 169 seasons AquaCrop's crop dies before
  maturity (its canopy lost to a long dry spell: median 0.56 t/ha) where DSSAT's survives with a smaller yield
  (2.45 t/ha), and in 29 more AquaCrop's seedlings die where DSSAT's crop goes on (1.41 t/ha). Medium maize is
  close to the others (Kiboko 0.71 against AquaCrop's 0.39 and WOFOST's 0.65 t/ha).
- **DSSAT's crops take longer**: 18 days more to harvest at the median, partly because AquaCrop's dead crops end
  early, and for sorghum partly its slower phenology (above).
- **Bean**: DSSAT's CROPGRO bean (yield level not calibrated) and AquaCrop's default bean give medians within about 0.5 t/ha of each other;
  DSSAT fails less, for the same reason as maize.
- **Run failures**: in some runs, while the machine was loaded, a few DSSAT runs crashed (a floating-point
  exception inside DSSAT, 0 to 17 of the 1,584 seasons across four runs, mostly the bean), each time on different
  seasons, and none of them repeats when run again. A crashed member is retried alone twice; one that still fails
  is an error, left out of every figure as AquaCrop's are. The last comparison had none.

### DSSAT in the published outlook (November 2026)

`run_outlook` grows every forecast run's members with DSSAT beside AquaCrop and WOFOST, for the varieties with a
DSSAT cultivar (all four), when DSSAT is installed and the weather has radiation, humidity and wind: each result's
`dssat` (summary and members), with DSSAT's own observed-weather benchmark (`climatology_dssat.json`: the same
seasons and sowings as AquaCrop's, rebuilt when DSSAT's configuration changes, `run_outlook.dssat_hash`: the
varieties, `dssat_cultivars.yaml`, the rules, sites, season end, DSSAT's build and the adapter). A run made without
DSSAT, or with another DSSAT configuration, is made again once (`meta.third_engine.config_hash`); AquaCrop's and
WOFOST's benchmarks are not rebuilt (DSSAT's cultivars are kept out of `varieties.yaml` for that). `--no-dssat`
leaves it out; on a machine without DSSAT it is left out with the reason in the run's meta. Cost, the 1 Oct
seasonal run (1,200 member seasons, two workers): AquaCrop 164 s, WOFOST 71 s, DSSAT 113 s; the benchmark 232 s.
DSSAT's run folders go to `data/crop_engine/dssat/run` (or `CROP_ENGINE_DSSAT_RUNS`, a short path) and are removed
after each task.

The tab: *Three crop models, the same forecast* gives each model's yield if sown, spread, failure, maturity and
harvest, and each in the observed weather of the past seasons; the model-agreement line compares AquaCrop with
each other model of the crop and reports the weakest agreement (for the bean, AquaCrop and DSSAT only); the season
strip, the table of every forecast, the skill line and the hindcast section carry DSSAT beside WOFOST. DSSAT's
colour is a green (`--crop-dssat`, `#2fa87c` dark, `#14855c` light), checked against AquaCrop's blue and WOFOST's
orange for colour-vision deficiency and contrast in both themes. The crop bulletin (`backend/bulletin_crop.py`)
carries DSSAT too: a DSSAT yield column, the failure if sown of all three models, the agreement over all of them,
DSSAT's column in the management table and its hindcast in the skill line.

### DSSAT's hindcast (November 2026, `crop_engine.hindcast --engine dssat`)

The 1 Oct SEAS5 forecasts of 1993–2016 grown by DSSAT and scored against DSSAT's own crop in the observed weather
(`hindcast_scores_dssat.json`; 28,800 member seasons in 31 minutes with three workers). Medians over every site,
crop and rule:

| | Rank correlation | Failure ROC area | Failure Brier skill |
|---|---|---|---|
| AquaCrop (47 cells) | 0.51 | 0.82 | 0.30 |
| WOFOST (35 cells: maize and sorghum) | 0.58 | 0.79 | 0.27 |
| DSSAT (48 cells: with the bean) | 0.58 | 0.84 | 0.26 |

On maize and sorghum alone DSSAT's are 0.58 and 0.86 (AquaCrop 0.56, 0.83), and its bean's rank correlation is
0.59: DSSAT's forecast skill is on a par with the other two, with the best failure ROC area. Against the county
Short Rains maize yields it does no better than they do: +0.35 to +0.45 at Genco Tana River, negative at Kiboko
(−0.27 to −0.49) and Livemo (−0.34 to −0.52), about 0 at Kapiti for early maize (+0.42 for medium maize, FAO onset).

### Nitrogen (DSSAT, November 2026, `crop_engine/run_nitrogen.py`)

With a task's `nitrogen` the adapter turns DSSAT's nitrogen balance on (NITRO Y; the bean's fixation too): urea at
days after sowing (FERTI D; maize and sorghum 40 % at sowing and 60 % at 30 days, the bean all at sowing), the
soil's organic nitrogen from its organic carbon (C : N 10) times `organic_n_factor`, and 3 ppm nitrate and 1 ppm
ammonium at the start (1 Aug) in the top 30 cm, half that below. `run_nitrogen` grows the latest seasonal run's
members again at **no fertiliser, 25 and 50 kg N/ha** (assumed rates until the sites' managers report theirs),
beside DSSAT's water-limited outlook, weekly from `run_all` (the tab's *Nitrogen (DSSAT)*; `nitrogen.json`; about
8 minutes with two workers).

**The soil's nitrogen** (`calibration/dssat.py --nitrogen`). With the SoilGrids organic carbon as it is, DSSAT
mineralises so much nitrogen that maize without fertiliser yields as much as with 60 kg N/ha (the ratio 1.00 over
the observed Short Rains 1993–2016 at Kiboko and Kapiti; 162 kg/ha of mineral nitrogen left at harvest in a Kapiti
season), which cropped dryland fields do not. The trials of the yields database give about 0.6 (the yield without
nitrogen over the yield with 45–75 kg N/ha: the median of 24 Kenyan trial-seasons 0.63, the 8 in the east 0.64, the
dryland Short Rains seasons of Machang'a 2005 and 2006 and Machakos 2015 0.57–0.59). The factor on the organic
nitrogen gives 1.00 at 1, 0.89 at 0.25, 0.74 at 0.12 and 0.67 at 0.06, the fit's lower bound, first adopted:
below it the starting mineral nitrogen (3 ppm nitrate, 1 ppm ammonium in the top 30 cm, half below) set the floor.

**Refitted with the starting mineral nitrogen halved** (November 2026). The Kiboko trial (*The sites' own fields*
below) is fitted only with half the default starting nitrogen or less, so the regional start is halved (1.5 ppm
nitrate, 0.5 ppm ammonium; `dssat_cultivars.yaml` `soil`) and the organic factor fitted again
(`--nitrogen --initial-scale 0.5`, 48 observed seasons at Kiboko and Kapiti): the ratio is 0.95 at 0.5, 0.71 at
0.25, 0.42 at 0.12, 0.26 at 0.06 and 0.19 at 0.03, and **0.20** gives 0.628 against 0.62, inside the range. The
first fit's floor was almost all the starting nitrogen: in these dry soils little organic nitrogen mineralises in
a season, so the pool at sowing decides the unfertilised yield, and it is the least known of the soil's inputs
(no site measures it). The organic factor (0.20 of SoilGrids' carbon / 10) still says a cropped dryland field's
organic matter is far less active than DSSAT's default. The Machakos 2015 trial, read as sown on 4 Aug before, is
a Long Rains trial sown on 8 Apr (*Yield data*), now grown below.

**Refit on CHIRPS v3** (5 Dec 2026, the same command on the record in use, with the engine of that day): the ratio is
0.93 at 0.5, 0.77 at 0.25, 0.64 at 0.20, 0.44 at 0.12 and 0.28 at 0.06 (38 seasons whose crop matures with 60 kg N/ha;
41 on v2), and **0.19** gives 0.617. The factor stays **0.20** (0.635): the difference is inside the trials' own range
(0.57–0.64) and smaller than the fit can tell apart, and a change would rebuild DSSAT's nitrogen-limited normal for
nothing. The sites' own fields (`--nitrogen-sites`) give the same as before: Kiboko 0.1 at the regional starting
nitrogen (its trial is irrigated, so the record does not enter), Kapiti's field 0.2, the regional value.

First result (the 1 Oct 2026 forecast, FAO onset, with the first fit): early maize at Kiboko yields if sown 2.5 t/ha without
fertiliser, 3.5 with 25 and 4.3 with 50 kg N/ha, against 4.7 with no nitrogen limit; sorghum 1.2, 1.8, 2.5 against
2.7; the bean, which fixes its nitrogen, 1.42 to 1.51 against 1.54. Kapiti is alike (maize 2.7, 3.8, 4.6 against
5.3). The chance of failure does not change with nitrogen: in these models a failure is a water failure.

**Rates and soil per site.** The levels grown and the soil nitrogen (organic factor, starting mineral nitrogen)
are in `dssat_cultivars.yaml` (`nitrogen` and `soil`), each with a `sites` table: the rates a site's managers report
(none yet) and a site's own soil nitrogen (Kiboko, from its trial; the others take the regional values);
`nitrogen.json`'s meta lists which sites have their own. **The nitrogen-limited normal** (`climatology_dssat_n.json`): the benchmark's observed seasons grown at
each level, rebuilt when DSSAT's configuration or the levels change; each level's outlook is compared with the
same level in the observed weather (its chance of below / above normal), not with the water-limited normal.
**Its hindcast**: `python -m crop_engine.hindcast --engine dssat --nitrogen n0` (or `n25`, `n50`) scores the
1993–2016 forecasts at that level against that normal (`hindcast_scores_dssat_n0.json`).

**The sites' own fields** (November 2026, `python -m crop_engine.calibration.dssat --nitrogen-sites`,
`outputs/crop_engine/calibration/dssat/nitrogen_sites.json`). Two nitrogen trials of the yields database lie on or
beside a monitored site, and each is grown in its own season to fit that site's soil nitrogen to its measured
response (the yield at each rate relative to the trial's, so the trial's own yield level does not enter):

- **KALRO Kiboko, 2013, irrigated**: 0, 40, 80 and 160 kg N/ha with 20 kg P/ha (Kenya soil health compilation:
  doi 10.7910/DVN/SOAWL6 and its Dryad copy 10.5061/dryad.j3tx95xhc, whose yields differ but whose response
  agrees). Relative to 160 kg N/ha: **0.22, 0.51 and 0.80** (1.8, 3.5, 6.2 and 7.2 t/ha in one copy). Water does
  not limit it, so the response is the field's own nitrogen. Grown as medium maize, sown every 14 days in Jun–Jul
  2013 (the dry season; the date is not reported), automatic irrigation, the outlook's urea split. Over a grid of
  the organic factor (0.01–0.5) and the starting mineral nitrogen (0–1 × 3 ppm nitrate and 1 ppm ammonium): a
  **ridge**, not a point: organic × 0.3 with no starting mineral N, 0.2 with a quarter, 0.1 with half fit about
  equally (squared error 0.016–0.021), the default starting nitrogen three times worse or more (≥ 0.05). One trial
  fixes how much nitrogen the field supplies, not how it splits. What it does fix: **the starting mineral nitrogen
  is half the default or less**; the regional default had set the floor that kept the regional fit at its lower
  bound. DSSAT's response is also more curved than the field's (unfertilised 0.10–0.13 against 0.22 at every point
  of the ridge). At 160 kg N/ha DSSAT yields 7.4 t/ha, the Dataverse copy 7.2. **Adopted for Kiboko**
  (`dssat_cultivars.yaml` `soil.sites`): the best organic factor at the regional starting nitrogen (half the
  default), **0.1** (0.13, 0.62 and 0.78 against 0.22, 0.51 and 0.80), half the regional 0.20: the station's field
  supplies less nitrogen than the region's. It may be more depleted than farmers' fields near the station (a
  research field cropped for trials); a soil test or a farmers' trial near Kiboko would say.
- **Machakos 2015, Long Rains, rainfed**: 0–120 kg N/ha × 0–22 kg P/ha, sown 8 Apr 2015 (*Yield data*: read as 4
  Aug before), about 15 km from Kapiti. A poor season (0.5–0.8 t/ha), the yield peaking at 30 kg N/ha: unfertilised
  over the mean of the fertilised rates **0.69**. Grown as early maize in its own weather (CHIRPS, ERA5-Land) at the
  regional starting nitrogen, it is fitted best by **0.20, the regional factor itself** (0.673; 0.65 at 0.1, 0.78 at
  0.3; squared error 0.0001 against 0.0012 and 0.0092): an independent check of the regional fit, which used other
  data (the sites' observed seasons 1993–2016 against the trials' median 0.62). Kapiti keeps the regional values.
  (With the default starting nitrogen the ratio had barely moved with the factor: 0.67–0.73 over 0.01–0.06.) DSSAT
  yields 2.2–3.5 t/ha there, four to five times the plots: their yield level is set by more than water and nitrogen.

**Phosphorus and potassium: checked, not added** (November 2026). DSSAT 4.8's phosphorus model runs for maize in
this build (PHOSP Y, with a soil P tier: extractable, total and organic P, and an extraction method it knows: Olsen,
Bray 1 or Mehlich 1, not Mehlich 3). At Kiboko, irrigated, 60 kg N/ha, 2013: 4.79 t/ha with phosphorus off, 2.51
with 2 mg/kg Olsen P, 4.44 with 8 and 4.39 with 30. But the trials of the yields database show little to model in
the east. **Phosphorus**: maize without P over maize with P, at the same N (40 kg N/ha or more), 12 eastern
trial-seasons: median **0.97** (Machakos 2015 0.94–1.06, Murang'a 2014 0.99–1.05, Embu 2015 0.80–0.88); the strong
responses are western (Sidindi 2008–2012 0.35–0.64, on acid, P-fixing soils). **Potassium**: NP over NPK, eastern
trials **1.00** (Embu, Machakos) and 0.95 (Murang'a); the responses are in the western highlands (Uasin Gishu
0.79). So a phosphorus or potassium limit would barely move the eastern sites' outlook, while it would need a soil P
map (SoilGrids has none; iSDAsoil's extractable P is Mehlich 3, which this build does not read) and a calibration
the eastern trials cannot constrain. Not added; to be revisited if the outlook extends to western Kenya.
**Pests and diseases**: DSSAT's pest module applies damage that has been observed; it cannot forecast it, so it
has no place in an outlook.

**Fertiliser rates: still assumed.** The yields database's "farmer practice" rows are all in Nandi (western
highlands), not the eastern drylands. The household surveys that report rates by zone (Tegemeo's panel: Eastern
Lowlands, Coastal Lowlands, Marginal Rain Shadow; Sheahan, Black & Jayne 2013, *Food Policy* 41) could not be read
here (the publishers' pages refuse automated access), so no zone's rate is taken from them yet. The levels stay
0, 25 and 50 kg N/ha until the sites' managers answer or a zone's surveyed rate is added by hand.

### DSSAT in the rest of the engine (November 2026)

- **Management scenarios** (`run_scenarios`): DSSAT grows every scenario except the ones capped by a seasonal
  irrigation amount, which DSSAT's automatic irrigation does not have. Sowing date, density and starting water as
  AquaCrop's; irrigation by DSSAT's automatic irrigation (IRRIG A) of the top `IRR_DEPTH_CM` (30 cm), refilled
  when it falls below the scenario's threshold; mulch as 3,000 kg/ha of surface residue at the start (about half
  the soil covered); ridges and pits as a runoff curve number of 35. The scenarios table has a DSSAT column beside
  WOFOST's.
- **Yield without water stress and water-stress days** per member: each sown member is grown again with the water
  balance off (`potential_t_ha`), and the days with DSSAT's water-stress factor on transpiration (PlantGro WSPD)
  above 0.5, i.e. transpiration below half its potential (`stress_days`), AquaCrop's definition. Off in the
  benchmarks and hindcasts (`potential=False`), which do not show them.
- **How this outlook has changed**: the chart's history has DSSAT's yield if sown and failure beside AquaCrop's and
  WOFOST's (`history.json` entries carry 9 values; older entries are padded).
- **Sub-seasonal hindcast**: `python -m crop_engine.hindcast_s2s --engine dssat` grows the ECMWF extended-range
  reforecasts with DSSAT against its own normal (`hindcast_s2s_dssat.json`); the hindcast panel shows both models.
- **The regional maize map** (`grid.py`): DSSAT grows the cells beside AquaCrop (*Gridded regional outlook*); a
  toggle in the panel switches the map, the county table and the cell table between the two.
- **Run failures**: a member DSSAT could not run is retried alone up to three times with a short pause (0.5, 1,
  1.5 s), which cleared every crash seen under load.

**Checked, not changed.** The bean: DSSAT's CROPGRO Canadian Wonder yields 3.84 t/ha with no water stress at
Kiboko, inside the range of the Kenyan bean trials, so its level is kept (no trial near the sites to fit it to).
Sorghum: a 100-day class cannot be reached inside DSSAT's coefficient ranges (109 days, *DSSAT's calibration*):
a limit of DSSAT's sorghum file, documented, not worked around. **Not modelled**: phosphorus and potassium (DSSAT
4.8's phosphorus module exists for maize but needs the soil's P pools, which SoilGrids does not give; iSDAsoil's
extractable phosphorus at 30 m is a candidate source), and pests and diseases (DSSAT's pest module needs observed
damage per date). Yields remain water- (and, at the levels, nitrogen-) limited.

## Fourth engine: APSIM (`crop_engine/adapters/apsim_adapter.py`, opt-in)

APSIM Next Generation (2026.12.8147.0: its Maize and Sorghum models, and its Mungbean standing in for the dry bean)
runs on the same tasks as the other three engines: the same weather members, soil profile, 1 Aug soil water, sowing
dates and re-sowing, and it returns the same outcomes. **It is opt-in**: `compare_engines --engine apsim` and
`run_outlook.run_tasks(..., engine="apsim")` grow it; the published outlook, the benchmarks, the hindcasts and the
daily update do not, and no other engine's configuration hash reads its settings (`crop_engine/apsim_cultivars.yaml`),
so adding or changing it rebuilds nothing. Its cultivars are calibrated as the other engines' were
(`python -m crop_engine.calibration.apsim`, *APSIM's calibration* below).

Results (6 December 2026, the observed Short Rains 1993–2025 at the six sites):

- **Without water stress at Kiboko** the calibrated cultivars hit the other engines' targets: medium maize 7.77 t/ha
  against Duma 43's 7.76, flowering 64.8 days against Duma 43's 64.7 days to silking; early maize 5.04 t/ha (2012) and
  4.35 (2013) against the checks 3.02 and 4.5 (upper bounds), flowering 52.8 days against 53; sorghum (APSIM's own)
  5.24 t/ha against AquaCrop's 4.97; the bean 2.17 t/ha against AquaCrop's 2.17.
- **Rain-fed medium maize came down**: APSIM NG's maize kept its full photosynthesis until its water supply fell below
  30 % of its demand. With a linear response (as APSIM's own legumes and the other three engines) its median at Kiboko
  is 2.68 t/ha (was 4.80; AquaCrop, WOFOST and DSSAT 0.30–0.79), 3.34 at El Karama (was 5.07; 0.82–1.32). It is still
  the highest of the four: clearly at El Karama, Genco Maralal and Kiboko, by 0.03–0.16 t/ha at Tana River and
  Livemo Memerush (*APSIM against the other engines*).
- **The dry bean** is APSIM's Mungbean (APSIM NG has no *Phaseolus*), labelled as a stand-in, fitted to the bean
  class's phenology and AquaCrop's bean level; rain-fed its median is 0.04–0.8 t/ha above AquaCrop's and DSSAT's
  (most at Genco Maralal and Kapiti) and it ranks the seasons as DSSAT does (rank correlation 0.82–0.94).
- **The same good and bad seasons**: the rank correlation of APSIM's sown maize and sorghum seasons with AquaCrop is
  0.75 at the median of 33 site, crop and rule cells, with WOFOST 0.75, with DSSAT 0.63 (before the calibration: 0.71,
  0.69, 0.55).
- **Cost**: 1,408 simulations in 234 s with two CPUs in Docker, **0.17 s a member season** (5–10 s of start-up per
  APSIM run, paid once per batch).

### How it runs

- **The program**: APSIM's own `Models`, no re-implementation. `apsim_adapter.runner()` uses a native install when
  `APSIM_EXE` points to `Models.exe` / `Models` (or `Models` is on the PATH), else the APSIM Initiative's Docker image
  when it is on the machine (`APSIM_DOCKER_IMAGE`, default `apsim_cultivars.yaml`'s; it is never pulled by the
  engine): `apsiminitiative/apsimng:8147`, manifest digest
  `sha256:d9e365c1bd91fbba1d9897df6e8346a7978b5ad3412c1b4225ffdfb5445adb9e`, 169 MB to download, 576 MB on disk.
  `python -m crop_engine.adapters.apsim_adapter --check` says which. **APSIM is under the APSIM General Use Licence**
  (free for non-commercial research); whether that covers ILRI's use of it in an operational service is for the user
  to confirm with the APSIM Initiative: nothing beyond pulling the public image has been accepted here.
- **Batches**: Docker start-up is slow, so `simulate_many(tasks, workers)` puts every member, season and site into
  one `.apsimx` (one APSIM simulation each, at most 500 a file) and runs APSIM once with `--cpu-count workers` (the
  container also gets `--cpus workers` and `--memory 2g`, `CROP_ENGINE_APSIM_MEMORY`). Re-sowing after a failed
  establishment is one more run per round (at most `RESOW_MAX`); `run_outlook.run_tasks(..., engine="apsim")` calls
  it. `simulate(task)` (one task) exists for the other adapters' interface and pays the start-up each time. The run
  folder (`CROP_ENGINE_APSIM_RUNS`, default `data/crop_engine/apsim/run`) is mounted at `/work` and removed after
  the output is read (`CROP_ENGINE_APSIM_KEEP` keeps it); in Docker Desktop it must be on a shared drive.
- **Templates**: `crop_engine/apsim/Maize.apsimx` and `Sorghum.apsimx` are APSIM's own example simulations (ApsimX
  repository, `Examples/Maize.apsimx` and `Examples/Sorghum.apsimx`, master, fetched 5 Dec 2026), trimmed to one
  simulation and upgraded to file version 224 with the pinned image (`Models --upgrade`). The adapter replaces their
  weather, clock, soil values, report and management; the management script is `crop_engine/apsim/crop_engine_manager.cs`.
  The bean (APSIM's Mungbean, which has no example in the image) runs on the maize example with its crop swapped.
- **Output**: APSIM's SQLite `.db`, the daily `Report` table (stage, LAI, above-ground and grain dry weight, the
  leaf's water demand and allocation, irrigation) and `_Messages` (an APSIM error makes that member an error).

### Inputs

- **Weather** (one `.met` file per distinct member weather): radiation, Tmax, Tmin, rain, vapour pressure (hPa) and
  2 m wind (m/s) of the crop weather (ERA5-Land, then SEAS5 or climatology: as DSSAT's and WOFOST's; a run without
  radiation, humidity and wind cannot grow APSIM), the latitude, and `tav` / `amp` from the member's own temperatures
  (as DSSAT's). APSIM computes its own evaporative demand (Priestley-Taylor soil evaporation, the MicroClimate's
  canopy demand); it is not given the platform's ET0.
- **Soil**: the SoilGrids layers (the one holding the rooting depth split there): LL15 and DUL the layer's wilting
  point and field capacity, SAT and KS from Saxton & Rawls (2006) as WOFOST's and DSSAT's, BD from SAT, AirDry half
  of LL15 above 15 cm and 0.9 × LL15 to 30 cm; the coarse fragments' share taken out of each layer's water, as
  AquaCrop's. The crop's LL is LL15, KL 0.06 to 30 cm and declining below (a fit to APSIM's example maize profile),
  XF 1 down to the variety's rooting depth (maize 1.5 m, as the other engines) and 0 below. Runoff curve number,
  stage-1 evaporation and drainage by the top layer's texture, DSSAT's values; organic carbon from organic matter.
- **Initial water**: the task's fraction of each layer's available water on 1 Aug, as the other engines'.
- **Sowing and management**: the task's date, the variety's plant population (maize 4.44, sorghum 6.67, bean 13.2
  plants/m²), 50 mm deep, 750 mm rows (the bean 500 mm); sorghum with fixed tillering and no fertile tillers (APSIM's rule of thumb is not defined
  near the equator). APSIM's nitrogen balance cannot be switched off: 200 kg N/ha of nitrate at sowing and 100 at 35
  days keep it non-limiting (APSIM's nitrogen stress factor stayed at 1 on every day of the irrigated Kiboko checks
  and of Kiboko's two wettest seasons, 1997 and 2019, 945 and 1,174 mm with 180–258 mm of drainage), so the yields are
  water-limited as the other engines'. Harvest when APSIM says the crop is ripe.
- **Outcomes**: no emergence by the season's end, or a maximum LAI below 5 % canopy cover (0.085), is a failed
  establishment (dated by the canopy's end, or 15 days after sowing when nothing emerged, DSSAT's limit); maturity
  (stage 10) with grain is ok; alive and green but not mature on 31 Mar is too late; any other crop whose canopy is
  gone is died. Yield is the grain's dry weight (t/ha, dry matter, the engine's basis); a water-stress day is a day
  whose water allocated to the leaves is below half their demand. The yield without water stress (`potential`,
  off by default: one more APSIM run) grows the final sowing again with the top 60 cm refilled to field capacity
  whenever it, or the top 15 cm, falls below 60 % of its available water.

### Cultivars (`crop_engine/apsim_cultivars.yaml`)

The cultivars that ship with APSIM 2026.12 were listed from its Maize, Sorghum and Mungbean resources:

| Variety | APSIM crop and cultivar | Why |
|---|---|---|
| Early maize | Maize `Katumani`, calibrated (`Katumani_ce`) | Katumani Composite B (KARI Katumani, 1968): the class's own example; APSIM also has `Makueni` (same phenology, larger cob) |
| Medium maize | Maize `sc501`, calibrated (`sc501_ce`) | a Seed Co early-medium hybrid (Zimbabwe), the nearest to Duma 43 (a Seed Co hybrid); APSIM has no H-series or Duma cultivar |
| Sorghum | Sorghum `early` (APSIM's own) | APSIM's generic early sorghum, the nearest to a 100-day Gadam type (its other cultivars are Australian, American and Indian hybrids) |
| Dry bean | **Mungbean** `Crystal`, calibrated (`Crystal_ce`): a stand-in | APSIM NG has no *Phaseolus* bean (its grain legumes are chickpea, mungbean, soybean and peanut; no faba bean either). Mungbean (*Vigna radiata*) is the nearest documented crop: the same tribe (Phaseoleae), a warm-season, determinate, short-duration grain legume of the same drylands. Soybean is a longer, photoperiod-bound crop; chickpea a cool-season one |

A calibrated variety carries `commands`: the complete command list of a cultivar of the engine's own,
"<cultivar>_ce", sown in place of APSIM's (APSIM's own commands with the fitted values; checked: a copy of Katumani's
commands reproduces APSIM's Katumani exactly). The bean is sown in 500 mm rows (`row_spacing_mm`, DSSAT's 50 cm) at
AquaCrop's DryBeanGDD population (13.2 plants/m²), on the maize example simulation (the Mungbean has no example of its
own in the image; the adapter swaps the crop and gives the soil a `MungbeanSoil` crop with the same LL, KL and XF).

### APSIM's calibration (`python -m crop_engine.calibration.apsim [--fit] [--water]`)

`calibration/apsim.py` starts from APSIM's own cultivars and changes three things, each copied into
`apsim_cultivars.yaml` (`--fit` writes `fit.json`; the default run checks the cultivars in the yaml and writes
`result.json`; `--water` adds the water-response check):

1. **Maize's water response** (the root cause of the high rain-fed medium maize). APSIM NG's maize keeps its full
   radiation use efficiency until the water it gets falls below 30 % of its demand (`Leaf.Photosynthesis.FW`: 0 at a
   supply / demand of 0, 1 at 0.3). A crop short of water then grows on as if it were not, from the little water it
   gets: rain-fed at Kiboko it made 8–12 g of dry matter per kg of water transpired in six of seven dry Short Rains, against
   5.9–6.0 g/kg in the wet ones (1997, 2019), about twice what maize's transpiration efficiency allows at those vapour
   pressure deficits (9 Pa / VPD: APSIM's own sorghum and APSIM Classic's maize coefficient). The response is made
   linear (`[Leaf].Photosynthesis.FW.Deficient.XYPairs.X = 0, 1`), as APSIM's Mungbean and Soybean, APSIM Classic's
   maize and the other three engines (AquaCrop's biomass from transpiration, WOFOST's TRA / TRAMX, DSSAT's SWFAC)
   have it. A crop with no water stress is unchanged. Medium maize at Kiboko, FAO-onset sowings, APSIM's response →
   linear (`--water`):

   | Season | 1999 | 2002 | 2008 | 2012 | 2013 | 2016 | 2018 | 1997 (wet) | 2019 (wet) |
   |---|---|---|---|---|---|---|---|---|---|
   | Grain, t/ha | 6.26 → 3.35 | 6.34 → 4.11 | 4.38 → 3.36 | 4.47 → 1.97 | 5.37 → 2.68 | 4.63 → 1.19 | 3.88 → 3.88 | 6.33 | 6.65 |
   | g dry matter / kg transpired | 9.9 → 6.6 | 9.1 → 7.0 | 8.1 → 6.6 | 12.0 → 6.7 | 10.2 → 6.5 | 11.5 → 5.7 | 6.0 → 5.8 | 5.9 | 6.0 |

2. **Phenology to the classes** (varieties.yaml maturity_days at 21 °C, constant daily mean, no stress, as the other
   engines'): maize's post-flowering thermal time (`FloweringToGrainFilling`, `GrainFilling`) times 1.1 (early: 110 →
   115 days) and 1.233 (medium: 129 → 142 days); flowering is kept, as it matched the Kenyan checks at Kiboko. The
   bean's vegetative phase times 0.725 (35 days to flowering) and its reproductive phases times 1.267 (75 days to
   maturity). The Mungbean germinates and emerges on a thermal time based at 20 °C (145 days to maturity at 21 °C); a
   common bean germinates from about 8–10 °C, so the bean's emergence runs on the vegetative phase's thermal time
   (base 7.5 °C).
3. **The yield level without water stress**: medium maize's grains per cob 468 → 500 (as DSSAT's G2), to Duma 43 well
   watered at Kiboko (7.76 t/ha, the other engines' target); the bean's largest leaf 60 → 175 cm² (the Mungbean's
   trifoliate is a mungbean's; a common bean's is larger), to AquaCrop's bean without water stress over the Kiboko
   Short Rains (automatic irrigation, the benchmark's FAO-onset sowings 1993–2025, median 2.17 t/ha; about the best
   Kenyan bush-bean plots of the yields database). DSSAT's bean (3.95 t/ha there) is out of the Mungbean's reach: its
   harvest index stays about 0.31 (raising the potential harvest index barely moved it). Early maize and sorghum are
   checked, not fitted.

The checks at KARI Kiboko (no water or nitrogen stress, a generic loam, the site's ERA5-Land weather; 80 simulations
in 40 s, then AquaCrop's bean, 2 min):

| Variety | Days to flowering / maturity at 21 °C: APSIM (class) | Kiboko 2012, irrigated: days to flowering (check) / maturity (AquaCrop's class) | Yield without water stress, t/ha: before → after (target or check) | Harvest index |
|---|---|---|---|---|
| Early maize (Katumani) | 59 / 115 (115; was 110) | 52.8 (53) / 99.4 (100) | 4.98 → 5.04 in 2012 (Katumani 3.02, upper bound); 4.33 → 4.35 in 2013 (IITA median 4.5) | 0.58 |
| Medium maize (sc501) | 73 / 142 (142; was 129) | 64.8 (64.7) / 121.4 (122) | 7.31 → 7.77 (Duma 43, 7.76; AquaCrop 7.75, WOFOST 7.78, DSSAT 7.76) | 0.53 |
| Sorghum (early, unchanged) | 69 / 119 (100) | 59.4 / 103 | 5.24, SR 2012 sowings (AquaCrop's 4.97) | 0.60 |
| Bean (Mungbean Crystal) | 35 / 75 (75; the Mungbean's own 145 to maturity) | 30.4 / 67 | 2.17, SR 1993–2025 median (AquaCrop's 2.17; DSSAT's 3.95) | 0.31 |

The irrigation rule refills the top 60 cm whenever it, or the top 15 cm, falls below 60 % of its available water
(watching only the top 60 cm let seedlings die in a dry seedbed under "full irrigation").

### APSIM against the other engines (`compare_engines --engine apsim`)

`python -m crop_engine.compare_engines --engine apsim --workers 2` grows the benchmark's observed seasons (1993–2025,
six sites, maize, sorghum and bean, both rules: 1,584 seasons, 176 with no sowing) with APSIM, sown and re-sown
exactly as the benchmark, into `verification/engines_apsim.json` (`--out` another folder). The run: 1,408
simulations in three files, 234 s with two CPUs (Docker), then 15 re-sowings in 16 s. The AquaCrop, WOFOST and DSSAT
columns are their benchmarks on disk (`climatology.json`, `climatology_wofost.json`, `climatology_dssat.json`, as
of 6 Dec 2026; WOFOST has no bean) over the same seasons. FAO agricultural onset; a failure or no sowing counts as no
yield; APSIM before → after the calibration:

| Site | Medium maize: median t/ha AquaCrop / WOFOST / DSSAT | APSIM | failure rate AQ / WO / DS | APSIM | Early maize: median AQ / WO / DS | APSIM | Bean: median AQ / DS | APSIM |
|---|---|---|---|---|---|---|---|---|
| El Karama | 0.82 / 1.32 / 0.90 | 5.07 → 3.34 | 45 / 27 / 27 % | 6 → 15 % | 1.80 / 1.93 / 3.82 | 1.70 → 0.68 | 0.98 / 1.03 | 1.49 |
| Genco Maralal | 0.00 / 0.27 / 0.00 | 4.62 → 2.46 | 73 / 61 / 70 % | 24 → 30 % | 0.18 / 0.47 / 2.33 | 1.95 → 0.86 | 0.87 / 0.62 | 1.41 |
| Genco Tana River | 0.01 / 0.01 / 0.71 | 1.80 → 0.74 | 64 / 73 / 45 % | 30 → 39 % | 0.57 / 0.10 / 1.13 | 0.37 → 0.36 | 0.47 / 0.28 | 0.51 |
| KALRO Kiboko | 0.30 / 0.79 / 0.78 | 4.80 → 2.68 | 55 / 42 / 39 % | 6 → 18 % | 0.28 / 0.54 / 3.46 | 2.89 → 2.15 | 0.94 / 0.91 | 1.01 |
| Kapiti | 0.00 / 0.00 / 0.00 | 0.91 → 0.00 | 97 / 97 / 85 % | 45 → 73 % | 0.00 / 0.34 / 2.14 | 3.30 → 1.52 | 0.45 / 0.51 | 1.03 |
| Livemo Memerush | 0.00 / 0.04 / 0.43 | 2.14 → 0.59 | 76 / 58 / 58 % | 27 → 48 % | 0.00 / 0.12 / 0.95 | 1.00 → 0.57 | 0.24 / 0.26 | 0.44 |

Sorghum is unchanged (El Karama 3.86, Genco Maralal 3.99, Kiboko 3.29 t/ha against 0.13–3.28 in the others).

Against HarvestStat's county Short Rains maize yields (`grid.harveststat_sr()`, the years each county reports,
1993–2025; mean t/ha over those years; the site's medium maize, FAO onset):

| County (site) | Years | HarvestStat | AquaCrop | WOFOST | DSSAT | APSIM before → after |
|---|---|---|---|---|---|---|
| Laikipia (El Karama) | 12 | 1.33 | 2.18 | 2.23 | 1.86 | 4.28 → 2.82 |
| Samburu (Genco Maralal) | 6 | 1.02 | 1.77 | 1.32 | 1.81 | 4.09 → 2.62 |
| Tana River (Genco) | 13 | 0.75 | 1.36 | 0.29 | 1.60 | 1.40 → 0.82 |
| Makueni (Kiboko) | 16 | 0.58 | 2.20 | 2.04 | 2.49 | 5.02 → 3.50 |
| Machakos (Kapiti) | 15 | 0.62 | 0.59 | 0.64 | 0.96 | 2.26 → 1.06 |
| Kajiado (Livemo Memerush) | 13 | 0.76 | 1.91 | 1.56 | 1.77 | 4.14 → 2.93 |

The engines' yields are water-limited (non-limiting nitrogen, a recommended population), so the county yields are a
lower bound: farmers' maize is well below it. All four engines are above them; APSIM was 2–9 times the county mean
and is now 1.1–6 times: within the others' range at Tana River, and above the highest of them by 0.1 t/ha at
Machakos, 0.6 at Laikipia, 0.8 at Samburu and 1.0 at Makueni and Kajiado. None of the four ranks the counties' years
well (rank correlations −0.33 to +0.77).

- **What is left of APSIM's medium maize excess** is not the water response any more (dry matter per kg transpired
  is now 5.7–7.0 g, as in the wet seasons): APSIM's crop gets through the dry spells that kill AquaCrop's canopy and
  end WOFOST's and DSSAT's crop (it fails in 18 % of the Kiboko seasons, the others in 39–55 %), and it fills its
  grain from the leaves and stem as they senesce (APSIM's maize retranslocates half of a senescing leaf's dry
  matter), so a stressed crop keeps a harvest index of 0.3–0.66 at Kiboko. A kernel-set threshold of 1 g/plant/d of
  growth around flowering in place of APSIM's 0.55 (Andrade et al. 1999, Crop Science 39: 453–459) was tried and moved
  the medians at Kiboko and El Karama by 0.2–0.25 t/ha only, so it was not adopted; the retranslocation is APSIM's
  design and was not changed.
- **Early maize** is now within the others' range at five sites (it had been above it at Kapiti) and below it at
  El Karama (0.68 against 1.80–3.82): the linear water response, and a grain fill 5 days longer.
- Outcomes over the 1,584 seasons: 1,096 ok, 163 died, 88 too late, 61 failed establishments, 176 not sown, 15
  re-sown. The median days to harvest over the maize and sorghum cells is 125 (DSSAT 117, WOFOST 120; AquaCrop's 80
  is shorter because its dead crops end early).

### Limitations and what is next

- **Opt-in, not in the outlook.** Medium maize is calibrated to the same no-stress target as the others and its
  water response is fixed, but rain-fed it still yields more than the other engines at El Karama, Genco Maralal and
  Kiboko (above), as DSSAT's early maize does.
- **The bean is a mungbean**: a documented stand-in, fitted to the bean class's phenology and AquaCrop's level
  without water stress, not a *Phaseolus* model. Its harvest index (0.31) and DSSAT's higher level (3.95 t/ha) are
  out of reach with its own structure.
- Sorghum is APSIM's own early cultivar: its maturity at 21 °C is 19 days longer than the class's, and rain-fed it
  is the highest of the four at most sites; it was not calibrated.
- The management scenarios (irrigation amounts, mulch, ridges) and the nitrogen levels are not represented: the
  nitrogen is always non-limiting. A task's plant density (`kw` PlantPop) is used.
- No APSIM benchmark (`climatology_apsim.json`), so no hindcast (`hindcast --engine` does not offer it) and no
  vs-normal figures; the yield without water stress is off unless a task asks for it.
- In Docker each APSIM run pays 5–10 s of start-up; a native install (`APSIM_EXE`) would avoid it and the Docker
  dependency. That, and the licence for operational use, are the user's decisions.
- Next: sorghum's phenology and level (as the maize's); then an APSIM benchmark and hindcast, as DSSAT had, before
  any outlook use.

## Job queue (`crop_engine/jobs/`, December 2026)

A persistent queue for the engine's long runs: hindcasts and regional runs that take a night, should survive a
stopped worker or a sleeping laptop, or be shared between machines (the PostgreSQL store). **Not used by the daily update**:
`crop_engine.run_all` still runs its steps itself, one child process at a time under `proc.run_until`; nothing in the
nightly path imports `crop_engine.jobs`.

- **Store**: behind a small interface (`jobs/backend.py`, `Backend`), two implementations with the same rules:
  - **SQLite** (the default): one file in WAL mode (`outputs/jobs/queue.db` of the checkout whose code runs, even with
    `CROP_ENGINE_BASE` set; `--db PATH` or `CROP_JOBS_DB`). For workers on one machine: not safe over a network share.
  - **PostgreSQL** (`jobs/pg.py`, December 2026): one database shared by workers on several machines. Chosen by a URL:
    `--db postgresql://user@host:5432/dbname` (or `--dsn` with any libpq connection string, or `CROP_JOBS_DSN`, or
    `CROP_JOBS_DB` set to the URL). Needs psycopg 3 (`pip install "psycopg[binary]"`, optional in
    `crop_engine/requirements.txt`). Its tables (`crop_jobs`, `crop_job_workers`, `crop_job_control`) are created on
    first use. A claim recovers expired leases and takes the next job with `SELECT ... FOR UPDATE SKIP LOCKED` in one
    transaction; every time stored (leases, backoffs, a stop request) is the **server's** clock, so the machines'
    clocks need not agree. A dropped connection is reopened and the call tried again (about 30 s).
  - Choosing: `--dsn`, else `--db` (a `postgresql://` URL or a path), else `CROP_JOBS_DSN`, else `CROP_JOBS_DB`, else
    the default file. `crop_engine.regional --db postgresql://...` works too (its `Path(--db)` is undone).
- **A job**: kind, JSON args, priority (higher first, then oldest), dedupe key (unique: a key already queued, running
  or done is not queued again; one that failed or was cancelled is queued again with its attempts reset), state
  (`queued`, `running`, `done`, `failed`, `cancelled`), attempts / max attempts (3), backoff (30 s, doubled at each
  failed attempt, at most an hour), a wall-clock time limit per attempt, lease and heartbeat, the worker and host,
  created / started / finished / heartbeat times, the result (what the function returned: a path, a few numbers) and
  the last error (its traceback), and the path of the last attempt's log.
- **Kinds** (`jobs/registry.py`): a name → `package.module:function`; the job's args are its keyword arguments. A kind
  may also be given as the dotted path itself. `demo.*` are synthetic jobs for the tests.
- **Workers** (`jobs/worker.py`): `--n` jobs at a time, each attempt in its own child process
  (`python -m crop_engine.jobs.child`), started by `crop_engine/proc.py`: on Windows in a kill-on-close job object,
  so an attempt stopped at its time limit leaves nothing running (its own pool workers included), and a worker that
  dies takes its children with it (on Linux the child asks for SIGKILL when its parent dies). A claim is one
  `BEGIN IMMEDIATE` transaction: two workers never take the same job. Every lease / 4 the worker renews its jobs'
  leases (default lease 120 s); a job no longer its own (cancelled, or recovered by another worker) is stopped.
  A worker that dies stops heartbeating: at the next claim, by any worker, its jobs go back to the queue after the
  backoff (or fail when their attempts are used up). The attempts' specs, results and logs are in `<queue>_runs/<job id>/`
  beside the queue file (PostgreSQL: `outputs/jobs/pg_<db>@<host>_<port>_runs/` of the worker's checkout, on the
  worker's own machine; `--run-dir` or `CROP_JOBS_RUN_DIR` to choose). One BLAS thread per child (as `run_all`).
- **Stopping**: `python -m crop_engine.jobs stop` (or a first Ctrl+C / SIGTERM): the running workers finish their jobs
  and exit; workers started later are not affected. A second Ctrl+C stops the children and gives their jobs back to
  the queue without counting the attempt.

```
python -m crop_engine.jobs --db outputs/jobs/queue.db worker --n 2            # run jobs (Ctrl+C: drain, twice: stop)
python -m crop_engine.jobs submit demo.sleep --args '{"seconds": 2}' --dedupe s2 --timeout 600 --priority 5
python -m crop_engine.jobs submit --file jobs.jsonl      # one job per line: {"kind": ..., "args": {...}, "dedupe_key": ...}
python -m crop_engine.jobs status                        # counts per queue and kind, mean and max times, running jobs, workers
python -m crop_engine.jobs list --state failed           # newest first; show ID [--log] for one job in full
python -m crop_engine.jobs retry --failed                # or retry ID ...; cancel ID ... | --queued [--running]
python -m crop_engine.jobs purge --days 7                # finished jobs and their attempt folders
python -m crop_engine.jobs run --file jobs.jsonl --n 2   # submit a batch, work it off, print the outcome (exit 1 if any failed)
```

From Python: `crop_engine.jobs.job(kind, args, dedupe_key=..., timeout_s=...)`, `submit(jobs, db)`, `wait(ids, db)` and
`run_batch(jobs, n, db)` (submit, run a worker until the queue is empty, return the jobs).

**Scaling out.** On one machine: more slots (`--n`) or more worker processes on the same file (each claims
atomically). On several machines: the PostgreSQL store.

1. **A server** every machine can reach (PostgreSQL 13 or later; tested with 16): a database and a role for the queue,
   e.g. `CREATE ROLE jobs LOGIN PASSWORD '...'; CREATE DATABASE jobs OWNER jobs;`, port 5432 open to the workers'
   machines only (`pg_hba.conf`; TLS with `?sslmode=require` across an untrusted network). The queue is small (a few
   thousand rows): the smallest server or container will do.
2. **The password stays out of the URL**: put it in `PGPASSWORD`, or in a pgpass file
   (`%APPDATA%\postgresql\pgpass.conf` on Windows, `~/.pgpass` elsewhere: `host:5432:jobs:jobs:password`), and use
   `postgresql://jobs@host:5432/jobs`. The queue's own messages mask a password (`status` prints
   `postgresql://jobs:***@...`), but a URL on a command line is visible to the machine's other users and in shell
   history, and other tools may print it (`crop_engine.regional` logs its `--db`).
3. **On each machine**: the same code (a checkout of the same commit: a job's kind is a function the worker's
   checkout imports), the venv with psycopg, then
   ```
   set CROP_JOBS_DSN=postgresql://jobs@dbhost:5432/jobs          (export ... on Linux; PGPASSWORD or pgpass as above)
   python -m crop_engine.jobs worker --n 2 --queue kenya_sr_maize
   ```
   and submit from any of them (`python -m crop_engine.jobs submit ...`, `crop_engine.regional submit PROJECT
   --db postgresql://...`). `status` shows every machine's workers; `stop` asks all of them to drain.
4. **What is not shared by the queue: the data and the outputs.** The queue holds only the jobs (their args, results,
   errors); a job's args name files by path, and its function reads its inputs and writes its outputs on the
   machine that runs it. So every worker's machine needs **the same data at the same paths**: the same
   `CROP_ENGINE_BASE` (the repository's data: weather, soils, the forecasts) and, for the regional runs, the project's
   prepared weather and output folder (`outputs/regional/...`) at the path in the job's args, i.e. one shared folder
   (a network drive mounted at the same letter or path on every machine) or a copy synced before and collected after.
   A job that returns a path returns a path on its worker's machine. Logs stay on the worker's machine
   (`log_path` in `show`); `purge` removes only the attempt folders it can see.
5. Jobs should write their outputs atomically (a temporary file, then `os.replace`), since an attempt stopped at its
   limit, or recovered from a dead worker (a machine that slept or lost the network for longer than the lease), is
   run again, possibly on another machine.

**Tests** (`tests/test_jobs.py`, synthetic jobs, about 20 s per store): 150 claims from four processes with no job
taken twice; two worker processes running eight jobs each exactly once, and three running eighteen; priority order;
dedupe and re-queue; retry with the backoff doubling; a job that always fails and one whose process dies; the time
limit (a 60 s job stopped at 1 s); cancelling a running job; recovery of a job whose worker died, by its expired
lease, both simulated and by killing a worker process mid-job; the CLI's `run`, `submit`, `status` and `purge`; the
choice of store from `--db` and the environment, and the password's masking. Every queue test runs on both stores;
the PostgreSQL ones only when `CROP_ENGINE_TEST_PG` gives a server (each test in its own schema, dropped after),
and then also: no password in any output, the schema created by six openers at once, reconnecting after the server
drops the connection, and the server's clock. A throwaway server for them:
```
docker run -d --rm --name jobs-pg -e POSTGRES_USER=jobs -e POSTGRES_DB=jobs -e POSTGRES_PASSWORD=throwaway \
    -p 127.0.0.1:54329:5432 postgres:16-alpine -c shared_buffers=32MB
set CROP_ENGINE_TEST_PG=postgresql://jobs:throwaway@127.0.0.1:54329/jobs
python -m pytest -q crop_engine/tests/test_jobs.py          # then: docker stop jobs-pg
```
First run (December 2026, Windows, PostgreSQL 16 in Docker): 32 passed (13 on each store, 2 without a server, 4 on
PostgreSQL only); by hand, 800 jobs claimed by eight processes with none taken twice (4 s).

## Testing

`python -m pytest crop_engine/tests` (also in CI: `.github/workflows/crop-engine-tests.yml`, on every pull request
and push that touches the engine): the weather contract and provenance, variety scaling and parameters, sites and
soil, the AquaCrop adapter (statuses, re-sowing, canopy, potential yield), the outcome rates, the dashboard export,
the yield databases, the calibration sets and the phenology fit, the DSSAT adapter's files and readers (and DSSAT
itself where it is installed: `tests/test_dssat.py`), the APSIM adapter's weather, soil and `.apsimx` writers, cultivar mapping, calibrated cultivars (maize, and the bean as APSIM's Mungbean) and report reader on a real APSIM report (`tests/test_apsim.py`, and APSIM itself growing maize, sorghum and the bean where it is available: skipped otherwise, as in CI), and a **regression** check of fixed synthetic seasons against stored outputs
(`tests/reference/aquacrop_synthetic.json`: regenerate it deliberately, and say why, when the adapter, AquaCrop or
`varieties.yaml` change them).

## Next phases

Priorities after the November 2026 review (software MVP in place; the next milestone is scientific credibility):

- **P1 Calibration and independent validation**, Kiboko first (early maize and sorghum): versioned calibration
  sets, phenology fit, held-out scores and full-irrigation yield checks are in place (*Calibration sets*):
  kiboko_v1 not adopted; kiboko_v2 fits the maize phenology to Kenyan checks and kiboko_v3 the maize harvest index
  to Duma 43; both maize classes adopted (medium once the season ran to 31 Mar). Next: an improved early
  variety's well-watered yield; then the other sites as trials are found. Sorghum (done, *Sorghum*): flowering
  set apart from maturity in both engines, fitted to Gadam at Embu and not adopted (it fails the Kiboko checks);
  WOFOST's sorghum yield level matched to AquaCrop's. Next: a Gadam yield under full irrigation.
- **P1 Hindcast verification**: crop forecasts from past forecast runs against the crops simulated in the observed
  weather of the same seasons (1993–2016) — in place for the 1 Oct SEAS5 runs and Agri rule 1 (*Hindcast
  verification*). First result: skilful, but on a par with the season-length forecast rather than better (better at
  El Karama and Genco Maralal, worse at Genco Tana River and Livemo). The FAO agricultural onset and SEAS5
  temperature (done): the same conclusion, and SEAS5 temperature changes the skill by less than its noise. County
  Short Rains maize yields as a reference (done, 1993–2025: *Hindcast verification*). WOFOST's hindcast against
  its own benchmark and the sub-seasonal reforecasts, with rain and temperature, are done (*Hindcast verification*):
  the 46-day rain helps most from mid-October and at Genco Tana River, the temperature hardly at all.
- **P1 Weather forcing**: the season runs to 31 Mar; SEAS5 temperature per member and SEAS5 March rain (done).
  SEAS5 radiation, humidity and wind for ET0 and WOFOST (in place; the downloads run after the temperature
  files'). Temperature from the sub-seasonal models in their range (done: ECMWF extended range and GEFS,
  *Sub-seasonal temperature*), and their radiation, humidity and wind (done, *Sub-seasonal radiation, humidity
  and wind*). Next: SEAS5 radiation once its download has 10 calibration years.
- **P1 Management scenarios**: sowing-date offsets and calendar dates, plant density, initial soil water, and
  supplementary and full irrigation, mulch and tied ridges (no surface runoff), for the seasonal run (done; *Management scenarios*). Next: the
  amounts and practices partners say are used (water available per season, mulch cover, ridge height): a questionnaire
  to the sites' managers was sent in November 2026 (*Questions for partners*, under Management scenarios).
- **P1 PCSE/WOFOST** as a second engine on the same weather, soil and observations: the adapter, the engine
  comparison, the maize yield level (calibrated to Duma 43, as kiboko_v3) and the sorghum level (matched to
  AquaCrop's) are in place, and both engines are in the published outlook (done, *WOFOST in the published outlook*).
  WOFOST's own observed-weather benchmark and its hindcast skill (done). The multi-layer water balance was tested and
  not adopted (*Water balance*).
- **P2**: DSSAT as a third engine is in place: the adapter, its calibration, its benchmark, hindcast and outlook,
  its nitrogen levels with their own normal and hindcast, the management scenarios, the bulletin, the sub-seasonal
  hindcast and the regional map (*Third engine: DSSAT*); next, the partners' fertiliser rates and the sites' soil
  tests in `dssat_cultivars.yaml` (the questionnaire asks for them), then phosphorus where soil data allow. SARRA-Py where partner data support
  it; the Long Rains (MAM) and Ethiopia; crop
  bulletins. APSIM as a fourth engine, opt-in, is in place for comparison, its maize and bean (a Mungbean stand-in)
  calibrated (*Fourth engine: APSIM*); next, its sorghum, then its own benchmark and hindcast. Gridded regional yield forecasts: a pilot on every Kenyan county's rainfed maize is in place
  (*Gridded regional outlook*; the eastern Short Rains counties first, all 47 since November 2026, the Long Rains
  counties marked); next, a hindcast of the grid against HarvestStat, then sorghum, and a Long Rains map.
