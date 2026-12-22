# DEMs compared against 3DEP lidar

Every gridded DEM in the platform catalog
([`dem_sources_by_platform.md`](dem_sources_by_platform.md)) was compared against
USGS 3DEP 1 m bare-earth lidar at eight sites chosen to span Puerto Rico's terrain:
karst, high cordillera, rainforest, dry coast, dense city, the west coast,
east-central mountains and the north-east lowlands. The 2018 lidar is the reference;
the D24 lidar (flown 2023-2025) is compared against it as well, and the 2016 lidar on
flat ground at each site's core (see
[2016 against 2018 on open ground](#2016-against-2018-on-open-ground)).

- Script: `scripts/run_dem_vs_3dep_lidar.py` (reproducible; `--force` re-runs finished sites).
- Sites and tiles: `data_sources/elevation/lidar_comparison_tiles.json`, including each
  part's stated geoid from `scripts/check_3dep_vertical_realization.py`.
- Receipts:
  - `evidence/dem_sources/lidar_comparison_2026-11-26/`: `comparison.json`,
    `tiles_provenance.json` (each lidar tile's sha256) and `datum_chain.json` (PROJ
    operations per survey, epochs, offsets at each site centre).
  - `evidence/dem_sources/3dep_vertical_realization_2026-12-15/`: `geoid_statements.json`
    (each survey's datum and geoid in its own metadata) and `checkpoints.json` (both
    surveys at USGS's D24 checkpoints).
  - `evidence/dem_sources/ngs_benchmarks_2026-12-15/benchmarks.json`: both surveys at
    NGS leveled PRVD02 bench marks (`scripts/check_3dep_ngs_benchmarks.py`, see
    [NGS benchmarks](#ngs-benchmarks)).
  - `evidence/dem_sources/lidar_2016_vs_2018_2026-12-15/`: `comparison.json` (2016,
    2018 and D24 on flat ground at each site's 3 x 3 km core, by land cover and by 2016
    tile, plus the 2016 DEM at the D24 checkpoints) and `tiles_provenance.json` (each
    2016 tile's sha256) (`scripts/compare_lidar_2016_2018.py`, see
    [2016 against 2018 on open ground](#2016-against-2018-on-open-ground)).
  - `evidence/dem_sources/lidar_2016_flight_lines_2026-12-13/`: the 2016 offsets by
    collection period, day and flight line (`scripts/attribute_lidar_2016_offsets.py`, see
    [2016 offsets: collection or place](#2016-offsets-collection-or-place)).
  - `evidence/dem_sources/lidar_2016_tile_lists_2026-12-22/tile_lists.json`: the two TNM
    tile lists of that section, checked against listings that do not come from the TNM
    API (`scripts/attribute_lidar_2016_offsets.py lists`, see
    [Tile lists of the flight-line section](#tile-lists-of-the-flight-line-section)).
  - `evidence/dem_sources/lidar_2016_place_pattern_2026-12-15/`: 2016 - 2018 against
    D24 - 2018 over 3,136 tiles, with GNSS and checkpoints
    (`scripts/trace_lidar_2016_place_pattern.py`, see
    [2016 place pattern: whose is it](#2016-place-pattern-whose-is-it)).
- Lidar streamed: 4.40 GB in 18 tiles, each downloaded to a temporary file, hashed,
  used and deleted. No raster is committed.
- Run on 2026-11-26. It replaces the 2026-11-24 run, which moved the 2018 lidar off
  PRVD02 with GEOID18 instead of the GEOID12B the survey used.
- The three receipts dated 2026-12-15 above (realization, NGS benchmarks, 2016 against
  2018) replace those of 2026-11-26 and 2026-12-03, whose point samples came from a
  sampler that did not interpolate (see
  [Sampler correction](#sampler-correction-2026-12-15)).

## Method

- **Same sample positions.** The lidar's 1 m pixels are averaged onto each DEM's own
  grid: 1 arc-second cells centred on whole arc-seconds for SRTMGL1, NASADEM and COP30;
  cells with edges on whole arc-seconds for AW3D30 (pixel-is-area); the CUDEM tile
  lattice; the NCEI grids. A cell counts only if at least 90% of its lidar pixels are valid.
- **Same vertical datum.** Both surveys are on PRVD02, each reached through its own
  geoid model (see [Geoid realizations](#geoid-realizations-of-the-two-surveys)). The lidar
  is moved to each DEM's datum with an explicit chain:
  - PRVD02 to NAD83(2011) ellipsoidal height through the survey's geoid:
    2018 `Inverse of NAD83(2011) to PRVD02 height (1) (with axis order normalized for visualization)` (GEOID12B, EPSG:7646; EPSG has
    superseded it, so it is requested explicitly), D24 `Inverse of NAD83(2011) to PRVD02 height (2) (with axis order normalized for visualization)` (GEOID18, EPSG:9230);
  - `Conversion from NAD83(2011) (geog3D) to NAD83(2011) (geocentric) + Inverse of ITRF2014 to NAD83(2011) (1) + Conversion from ITRF2014 (geocentric) to ITRF2014 (geog3D) (with axis order normalized for visualization)` at epoch 2018.79 (2018) or 2024.6 (D24);
  - ITRF2014 taken as WGS 84, then `WGS 84 to EGM96 height (1) (with axis order normalized for visualization)` or `WGS 84 to EGM2008 height (1) (with axis order normalized for visualization)`.

  PROJ's default NAD83(2011) to WGS 84 step is a null transform (stated accuracy 2 m);
  using it would have shifted every offset by about 1.9 m.
- **Differences** are DEM minus lidar. NMAD is 1.4826 times the median absolute
  deviation, a spread measure that ignores outliers.

## Results over all eight sites

| DEM | Samples | Median | Mean | NMAD | Std | RMSE | 95th pct abs | Within 5 m (%) |
|---|---|---|---|---|---|---|---|---|
| `nasa_srtmgl1_v003` SRTMGL1 (Shuttle C-band radar, 2000) | 542,832 | 3.61 | 4.51 | 4.48 | 5.87 | 7.40 | 15.33 | 59.0 |
| `nasa_nasadem_hgt_v001` NASADEM (Shuttle radar, reprocessed) | 542,832 | 1.86 | 2.78 | 4.36 | 5.96 | 6.58 | 13.91 | 66.8 |
| `copernicus_glo30_dem` COP30 (TanDEM-X X-band radar, 2011-15) | 542,832 | 4.38 | 6.44 | 5.57 | 6.30 | 9.01 | 18.56 | 53.3 |
| `jaxa_aw3d30` AW3D30 (ALOS optical stereo, 2006-11) | 539,334 | 4.14 | 5.90 | 5.26 | 6.61 | 8.86 | 18.77 | 54.7 |
| `ncei_puerto_rico_cudem_ninth_9525` CUDEM 1/9" (compiled, PRVD02) | 44,172,974 | -0.02 | 0.08 | 0.26 | 2.89 | 2.89 | 1.37 | 99.1 |
| `ncei_san_juan_19_prvd02_2015` NCEI San Juan 2015 1/9" (compiled, PRVD02) | 2,804,456 | -0.30 | -1.13 | 0.21 | 2.52 | 2.76 | 7.72 | 93.1 |
| `ncei_arecibo_2007` NCEI Arecibo 2007 1/3" (compiled, MHW) | 539,174 | 0.15 | 0.30 | 3.70 | 9.84 | 9.85 | 19.70 | 70.6 |
| `ncei_fajardo_2007` NCEI Fajardo 2007 1/3" (compiled, MHW) | 462,886 | 0.22 | 0.72 | 2.85 | 4.82 | 4.87 | 9.50 | 80.9 |
| `ncei_mayaguez_2006` NCEI Mayaguez 2006 1/3" (compiled, MHW) | 608,226 | 0.65 | 0.80 | 0.38 | 1.30 | 1.53 | 2.99 | 98.5 |
| `ncei_mayaguez_2007` NCEI Mayaguez 2007 1/3" (compiled, MHW) | 608,226 | -0.59 | -0.38 | 0.91 | 2.74 | 2.76 | 5.86 | 93.6 |
| `ncei_ponce_2007` NCEI Ponce 2007 1/3" (compiled, MHW) | 385,354 | 0.37 | 0.64 | 1.16 | 1.75 | 1.86 | 4.04 | 97.6 |
| `lidar_d24_minus_2018_1arcsec` 3DEP D24 minus 2018 at 1", as published (both PRVD02) | 537,099 | -0.14 | -0.16 | 0.17 | 0.53 | 0.55 | 0.58 | 100.0 |
| `lidar_d24_minus_2018_same_geoid_1arcsec` 3DEP D24 minus 2018 at 1", on one geoid | 537,099 | -0.15 | -0.18 | 0.16 | 0.53 | 0.56 | 0.60 | 100.0 |

Positive values mean the DEM stands above bare earth. SRTMGL1, NASADEM, COP30 and
AW3D30 are surface models (radar or optical), so they include canopy and buildings;
the lidar is bare ground.

- **NASADEM is the closest spaceborne surface** (median +1.86 m), about half SRTMGL1's
  +3.61 m from the same 2000 flight. Their spreads are alike (NMAD 4.36 and 4.48 m).
- **COP30 is closest on flat ground and farthest on steep slopes**: +1.29 m under
  5 degrees, +12.80 m over 30 degrees. Steep slopes here are mostly forested, and
  X-band radar (TanDEM-X) scatters nearer the canopy top than C-band (SRTM); this is
  an inference from the pattern (T4), not measured canopy height.
- **Every spaceborne difference grows with slope**, in median and in spread.
- **CUDEM 1/9" matches the lidar to centimetres** (median -0.02 m, NMAD 0.07 m on flat
  ground), which suggests it is built partly from this lidar (see the datum test).
- **NCEI San Juan 2015 sits 0.30 m below the lidar** although both are PRVD02.
- **The two NCEI Mayagüez DEMs disagree with each other by 1.24 m** (+0.65 and
  -0.59 m) although both state Mean High Water.

No overlapping land cells: `ncei_puerto_rico_cudem_third_9524`. CUDEM 1/3" tiles exist only around the island's margins and offshore, where the 1/9" product does not reach.

### By lidar slope (median / NMAD, metres)

| DEM | 0-5 deg | 5-15 deg | 15-30 deg | 30-90 deg |
|---|---|---|---|---|
| `nasa_srtmgl1_v003` | 2.45 / 2.60 | 3.67 / 4.50 | 5.20 / 6.12 | 7.24 / 7.83 |
| `nasa_nasadem_hgt_v001` | 0.99 / 2.33 | 1.84 / 4.51 | 3.36 / 6.25 | 4.95 / 7.99 |
| `copernicus_glo30_dem` | 1.29 / 1.60 | 3.90 / 4.25 | 9.13 / 6.92 | 12.80 / 6.48 |
| `jaxa_aw3d30` | 2.06 / 2.61 | 3.83 / 4.71 | 7.51 / 7.22 | 10.69 / 8.03 |
| `ncei_puerto_rico_cudem_ninth_9525` | -0.01 / 0.07 | -0.02 / 0.17 | -0.03 / 0.46 | -0.04 / 0.84 |
| `lidar_d24_minus_2018_1arcsec` | -0.07 / 0.12 | -0.13 / 0.15 | -0.21 / 0.17 | -0.23 / 0.19 |
| `lidar_d24_minus_2018_same_geoid_1arcsec` | -0.08 / 0.10 | -0.15 / 0.14 | -0.23 / 0.17 | -0.26 / 0.19 |

### By site (median / NMAD, metres)

| Site | Cover | `nasa_srtmgl1_v003` | `nasa_nasadem_hgt_v001` | `copernicus_glo30_dem` | `jaxa_aw3d30` | `ncei_puerto_rico_cudem_ninth_9525` |
|---|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) (x72y205) | karst forest and pasture | 3.32 / 2.65 | 0.95 / 2.51 | 1.54 / 1.90 | 1.05 / 2.21 | 0.00 / 0.09 |
| Central cordillera (Cerro de Punta) (x75y202) | steep montane forest | 6.24 / 6.57 | 3.28 / 6.67 | 9.30 / 8.02 | 8.42 / 7.99 | -0.01 / 0.67 |
| El Yunque (Sierra de Luquillo) (x84y203) | tropical rainforest | 5.97 / 6.94 | 5.71 / 6.77 | 11.90 / 7.23 | 6.89 / 7.77 | -0.00 / 0.38 |
| Dry south coast (Guánica) (x72y199) | dry forest and scrub | 4.12 / 2.75 | 1.12 / 2.46 | 2.70 / 2.28 | 4.08 / 3.14 | -0.03 / 0.11 |
| Urban San Juan (x17y205) | dense urban | 1.19 / 2.37 | 1.74 / 2.27 | 1.30 / 1.48 | 1.68 / 2.62 | -0.06 / 0.09 |
| West coast (Mayagüez) (x69y202) | urban edge, foothills | 3.44 / 3.51 | 2.11 / 3.50 | 2.88 / 3.61 | 4.80 / 3.82 | -0.02 / 0.15 |
| East-central (Cayey) (x80y201) | mountain agriculture and forest | 1.90 / 5.58 | 0.58 / 5.76 | 6.93 / 6.88 | 4.92 / 6.71 | -0.05 / 0.58 |
| North-east (Carolina), registered D24 tile (x81y203) | suburban and lowland | 3.10 / 3.90 | 1.72 / 4.24 | 3.94 / 5.24 | 3.14 / 4.29 | 0.00 / 0.21 |

## Geoid realizations of the two surveys

PRVD02 is a leveled datum. A lidar survey reaches it from GNSS ellipsoidal heights
through a hybrid geoid model, and the two surveys used different ones. Each survey's
own project-level metadata on USGS's prd-tnm bucket says so (T1, read 2026-11-26):

| Survey | Record | Datum statement | Geoid element | Geoid |
|---|---|---|---|---|
| 2018 | `PR_PRVI_A_2018` | vertical datum of PRVD02 (GEOID12B); altdatum "Puerto Rico Vertical Datum of 2002, Geoid 12B" | ldrgeoid "National Geodetic Survey (NGS) Geoid12B" | GEOID12B |
| 2018 | `PR_PRVI_D_2018` | vertical datum of PRVD02 (GEOID12B); altdatum "Puerto Rico Vertical Datum of 2002, Geoid 12B" | ldrgeoid "National Geodetic Survey (NGS) Geoid12B" | GEOID12B |
| 2018 | `PR_PRVI_E_2018` | vertical datum of PRVD02 (GEOID12B); altdatum "Puerto Rico Vertical Datum of 2002, Geoid 12B" | ldrgeoid "National Geodetic Survey (NGS) Geoid12B" | GEOID12B |
| 2018 | `PR_PRVI_F_2018` | vertical datum of PRVD02 (GEOID12B); altdatum "Puerto Rico Vertical Datum of 2002, Geoid 12B" | ldrgeoid "National Geodetic Survey (NGS) Geoid12B" | GEOID12B |
| 2018 | `PR_PRVI_H_2018` | vertical datum of PRVD02 (GEOID12B); altdatum "Puerto Rico Vertical Datum of 2002, Geoid 12B" | ldrgeoid "National Geodetic Survey (NGS) Geoid12B" | GEOID12B |
| D24 | `PR_PuertoRicoUSVI_1_D24` | VERT_CS "PRVD02 height - Geoid18 (Meters)" | | GEOID18 |
| D24 | `PR_PuertoRicoUSVI_2_D24` | VERT_CS "PRVD02 height - Geoid18 (Meters)" | | GEOID18 |
| D24 | `PR_PuertoRicoUSVI_3_D24` | VERT_CS "PRVD02 height - Geoid18 (Meters)" | | GEOID18 |
| D24 | `PR_PuertoRicoUSVI_4_D24` | VERT_CS "PRVD02 height - Geoid18 (Meters)" | | GEOID18 |
| D24 | `PR_PuertoRicoUSVI_5_D24` | VERT_CS "VIVD09 height - Geoid18 (Meters)" | | GEOID18 |
| D24 | `PR_PuertoRicoUSVI_6_D24` | VERT_CS "PRVD02 height - Geoid18 (Meters)" | | GEOID18 |

The D24 report of survey says the same: "The vertical datum was the Puerto Rico
Vertical Datum of 2002 (PRVD02), realized with the GEOID18 geoid model from the National
Geodetic Survey (NGS)." Part 5 covers the Virgin Islands (VIVD09); none of the eight
sites is there.

The NAVD88 wording comes from two places: USGS's ScienceBase abstract for every
tile ("referenced to the North American Vertical Datum of 1988"), and the 2018 ground
control report ("Final Vertical elevations are referenced to NAVD88 in meters using
Geoid model 2012B"). NAVD88 is not realized in Puerto Rico. The catalog records PRVD02
with the geoid, keeps the NAVD88 wording as stated, and holds the disagreement open
as registry conflict `3dep_vertical_datum_label`.

**Control.** Both surveys tie to published PRVD02 benchmarks at the centimetre level.
D24 held every CORS at its published NAD83(2011) epoch 2010.0 coordinates and closes
at NGS station COCO to -0.016 m in orthometric height. The 2018 VRS survey checked
23 NGS monuments, most within ±0.03 m. Control does not explain a uniform offset
between the surveys. That is the surveys' GNSS control; the DEMs themselves are tested
against leveled bench marks under [NGS benchmarks](#ngs-benchmarks).

## D24 lidar against the 2018 lidar

D24 minus 2018 is reported two ways. **As published**, both surveys are PRVD02 heights
and are differenced directly. **On one geoid**, each survey is first returned to
NAD83(2011) ellipsoidal heights through its own geoid, so the difference is the change
of the surveyed surface. The two differ by GEOID18 - GEOID12B at each cell.

At 1/9 arc-second (the CUDEM lattice, about 3.4 m), in metres:

| Site | GEOID12B - GEOID18 (mean, range) | As published | As published, slope under 5 deg | One geoid | One geoid, under 5 deg | One geoid, over 30 deg | Beyond 1 m, one geoid (%) |
|---|---|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | +0.013 (-0.009 to +0.039) | -0.02 | -0.006 | -0.02 | -0.009 | -0.14 | 1.6 |
| Central cordillera (Cerro de Punta) | +0.025 (+0.001 to +0.042) | -0.14 | -0.052 | -0.16 | -0.082 | -0.20 | 3.0 |
| El Yunque (Sierra de Luquillo) | +0.043 (-0.037 to +0.092) | -0.26 | -0.039 | -0.28 | -0.077 | -0.39 | 7.7 |
| Dry south coast (Guánica) | +0.009 (-0.009 to +0.042) | -0.13 | -0.106 | -0.13 | -0.107 | -0.17 | 0.4 |
| Urban San Juan | -0.002 (-0.013 to +0.009) | -0.07 | -0.067 | -0.07 | -0.064 | -0.09 | 1.3 |
| West coast (Mayagüez) | -0.012 (-0.035 to +0.019) | -0.15 | -0.121 | -0.14 | -0.108 | -0.29 | 2.4 |
| East-central (Cayey) | +0.018 (-0.016 to +0.063) | -0.19 | -0.067 | -0.20 | -0.088 | -0.29 | 5.1 |
| North-east (Carolina), registered D24 tile | +0.059 (+0.002 to +0.100) | -0.07 | +0.009 | -0.12 | -0.065 | -0.23 | 2.1 |

Over all eight sites at 1 arc-second, D24 minus 2018 is -0.14 m as published and
-0.15 m on one geoid (median; NMAD 0.17 and 0.16 m).

- **The geoid change explains the pattern between sites.** For an unchanged surface the
  published difference would equal GEOID12B - GEOID18. Across the eight sites the
  flat-ground medians track it (r = 0.76). On one geoid their spread between sites
  falls from 0.045 to 0.031 m.
- **It does not explain the level.** On one geoid, D24 still reads 0.075 m below
  2018 on flat ground (mean of the site medians), and more on steep slopes.
- **Checkpoint test.** USGS's 91 D24 non-vegetated (NVA) checkpoints were surveyed
  in 2024 on PRVD02 through GEOID18. Sampling both DEMs at them (2018 moved to a
  GEOID18 basis):
  - D24 minus checkpoint: median -0.011 m, RMSE 0.044 m. USGS's own DEM checkpoint
    report gives NVA RMSEz 4.50 cm at the same 91 points
    (`vertical_accuracy/USGS/USGS_PR_PuertoRicoUSVI_D24_PRVD02_dem_checkpoint_report.txt`
    in the D24 metadata on prd-tnm, T1);
  - 2018 minus checkpoint: median +0.022 m (+0.010 m as published);
  - D24 minus 2018 at the checkpoints: median -0.036 m.

  So about 2 cm of the offset is a 2018 bias in open terrain at the checkpoints. The
  checkpoints are D24's own QA points, so they test 2018 independently but D24 only
  against its own control. The 2018 spread there (std 0.36 m) includes ground that
  changed between 2018 and 2024.
- **Benchmark test.** NGS leveled bench marks test both surveys with heights neither
  produced (see [NGS benchmarks](#ngs-benchmarks)). At 39 ground-level marks D24 reads
  -0.019 m and 2018 +0.058 m on a GEOID18 basis (medians), so at these sites most of the
  flat-ground level of D24 - 2018 is a 2018 offset, not the 2 cm the checkpoints give.
- **The rest grows with slope and canopy.** It is largest in the forested interior and
  smallest in the karst. A horizontal shift would raise some slopes and lower others by
  aspect, so it cannot give one sign on every slope. Better ground detection under
  vegetation in D24, or debris and low regrowth that stayed in the 2018 ground class
  after Hurricane Maria, fits. The 2018 project documents the second mechanism (T2):
  its own comparison with the 2016 collection
  (`PR_PRVI_A_2018/reports/PuertoRico_LiDAR_Differences_2016and2018.pdf` on prd-tnm)
  shows "few to no" ground points under post-storm regrowth, says it is "difficult ...
  to differentiate the ground from potential vegetation", and in one example finds the
  2018 ground about 35 cm above 2016's on average, "the majority" of it higher. That
  report is qualitative. Its example tile, 19QFA23503900, is one of the 2016 tiles at
  the Mayagüez core. On that tile's flat open and built-up ground, 2018 reads 0.10 m
  above both 2016 and D24. On flat ground the mechanism shows only under Carolina's tree
  cover (see [2016 against 2018 on open ground](#2016-against-2018-on-open-ground)).

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| 2018 used GEOID12B and D24 used GEOID18 | Both surveys' own metadata, every sub-project (T1) | High |
| The geoid change sets the site-to-site pattern of D24 - 2018 | r = 0.76 over 8 sites; spread 0.045 to 0.031 m | Moderate (8 sites) |
| About 2 cm of the level is a 2018 bias in open terrain | 91 D24 checkpoints (T1 survey heights); the sampled D24 reproduces USGS's RMSEz (0.044 against 0.045 m) | Moderate (checkpoints are D24's own) |
| At the comparison sites the flat-ground level is mostly a 2018 offset of about 6 cm; D24 sits within 2 cm of the leveling | 39 NGS leveled bench marks (T1), independent of both surveys | Moderate (39 marks at six sites, mostly San Juan and Mayagüez; contradicts the checkpoint split, see below) |
| The slope-dependent rest is ground classification | Pattern, plus the 2018 project's own report of degraded ground detection under regrowth (T2) | Low-moderate (on flat ground seen only under Carolina's tree cover; slopes not measured) |

## NCEI regional DEMs at the sites they cover

| Site | DEM | Vertical datum | Samples | Median | NMAD |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | `ncei_arecibo_2007` | Mean High Water | 539,174 | 0.15 | 3.70 |
| El Yunque (Sierra de Luquillo) | `ncei_fajardo_2007` | Mean High Water | 462,886 | 0.22 | 2.85 |
| Dry south coast (Guánica) | `ncei_ponce_2007` | Mean High Water | 385,354 | 0.37 | 1.16 |
| Urban San Juan | `ncei_san_juan_19_prvd02_2015` | Puerto Rico Vertical Datum of 2002 | 2,804,456 | -0.30 | 0.21 |
| West coast (Mayagüez) | `ncei_mayaguez_2006` | Mean High Water | 608,226 | 0.65 | 0.38 |
| West coast (Mayagüez) | `ncei_mayaguez_2007` | Mean High Water | 608,226 | -0.59 | 0.91 |

The 2006-2007 regional DEMs are on Mean High Water. No MHW to PRVD02 conversion is
registered, so their medians include the MHW offset as well as any bias.

## Is the lidar PRVD02 or NAVD88?

The surveys' metadata settles it (PRVD02, see above). The heights also behave that
way: 2018 lidar minus CUDEM 1/9" over low-slope cells (under 5 degrees), with CUDEM on
PRVD02 (NOAA metadata; its 1/3" tiles declare `NAD83 + PRVD02 height` in the file itself).

| Site | Samples | Median (m) | NMAD (m) |
|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 2,654,677 | -0.004 | 0.058 |
| Central cordillera (Cerro de Punta) | 457,120 | 0.002 | 0.151 |
| El Yunque (Sierra de Luquillo) | 238,258 | -0.002 | 0.068 |
| Dry south coast (Guánica) | 1,374,335 | 0.024 | 0.056 |
| Urban San Juan | 2,462,323 | 0.062 | 0.079 |
| West coast (Mayagüez) | 2,649,247 | 0.021 | 0.071 |
| East-central (Cayey) | 685,421 | -0.015 | 0.149 |
| North-east (Carolina), registered D24 tile | 2,347,000 | -0.004 | 0.059 |

All eight medians are within 0.062 m of zero.

This test is not independent. CUDEM's metadata names no source surveys (its lineage
points only to NCEI's DEM development reports), and its centimetre agreement suggests
it includes the 2018 lidar. If it does, the result shows that NOAA treats these
heights as PRVD02. The D24 checkpoints above and the NGS benchmarks below are the
independent ties for 2018.

## NGS benchmarks

NGS publishes a leveled PRVD02 height for each bench mark. Neither lidar survey
produced those heights, so they test both surveys independently of the surveys'
own control and of USGS's D24 checkpoints.

`scripts/check_3dep_ngs_benchmarks.py` asks the NGS Data Explorer API
(`geodesy.noaa.gov/api/nde/bounds`) for every mark in the eight site boxes: 205
marks, 83 with a PRVD02 height. It keeps a mark when:

- its height comes from the leveling adjustment (`vertSource` ADJUSTED), not from GNSS
  through a geoid;
- its last condition is not MARK NOT FOUND, POOR or DESTROYED.

That leaves 72 marks at six sites; Cerro de Punta and El Yunque have none. Each mark is
classed by its NGS setting code:

- ground level (41): top of a concrete monument, pavement, slab, rod, rock outcrop;
- raised (27): bridge, wall, structure;
- unclassified (4).

Both 1 m DEMs are sampled bilinearly at each mark, and the 2018 DEM is also put on a
GEOID18 basis, as at the checkpoints. The receipt
(`evidence/dem_sources/ngs_benchmarks_2026-12-15/benchmarks.json`) holds each query's
URL and sha256, and every mark with its NGS fields, DEM values and differences. The
requests carried Python's default User-Agent: with a project-named one the API
returned an HTML page instead of JSON (2026-12-03), and the receipt records that.

Medians in metres, NMAD in brackets:

| Sample | Marks | D24 - benchmark | 2018 - benchmark, as published | 2018 - benchmark, GEOID18 basis | D24 - 2018, GEOID18 basis |
|---|---|---|---|---|---|
| Ground level | 39 | -0.019 (0.105) | +0.044 (0.154) | +0.058 (0.141) | -0.077 (0.046) |
| Ground level, slope under 5 deg | 21 | -0.019 (0.068) | +0.067 (0.117) | +0.064 (0.073) | -0.073 (0.036) |
| Every usable mark, raised included | 69 | -0.073 (0.237) | -0.009 (0.233) | -0.004 (0.240) | -0.083 (0.083) |

Ground-level marks by site (medians, metres):

| Site | Marks | D24 - benchmark | 2018 - benchmark, GEOID18 basis | D24 - 2018 | Flat-ground D24 - 2018, one geoid (table above) |
|---|---|---|---|---|---|
| Urban San Juan | 16 | -0.043 | +0.045 | -0.057 | -0.064 |
| West coast (Mayagüez) | 11 | -0.031 | +0.058 | -0.131 | -0.108 |
| North karst belt (Hatillo / Camuy) | 4 | -0.196 | -0.072 | -0.040 | -0.009 |
| East-central (Cayey) | 4 | +0.206 | +0.265 | -0.088 | -0.088 |
| North-east (Carolina) | 3 | +0.020 | +0.097 | -0.057 | -0.065 |
| Dry south coast (Guánica) | 1 | -0.063 | +0.041 | -0.104 | -0.107 |

Two marks in Cayey and one raised mark in Carolina have no 2018 value and are left
out of the paired rows.

- **D24 sits on the leveling, within 2 cm.** Its median is -0.019 m at 39 ground-level
  marks and also -0.019 m on flat ground, inside the sampling error of a median over so
  few marks (about ±0.02 m). That agrees with its own checkpoints (-0.011 m) using
  heights it did not produce.
- **2018 sits about 6 cm above the leveling:** +0.044 m as published and +0.058 m on a
  GEOID18 basis (+0.067 and +0.064 m on flat ground). The geoid change does not account
  for this. GEOID12B - GEOID18 at these marks has a median of 0.000 m (largest 0.092 m).
- **At the marks the surveys differ by what flat ground shows.** D24 - 2018 is
  -0.077 m (NMAD 0.046 m). The flat-ground site medians in the D24 section give
  -0.075 m. San Juan agrees site by site (-0.057 and -0.064 m); Mayagüez reads 0.023 m
  lower at its marks (-0.131 against -0.108 m).
- **This contradicts the checkpoint split.** At the checkpoints 2018 read +0.022 m and
  D24 - 2018 was -0.036 m; at the bench marks the figures are +0.058 m and -0.077 m. The
  0.041 m gap in D24 - 2018 is about 3.2 times the combined sampling error of the two
  medians (about ±0.013 m, from NMADs of 0.069 m over 91 checkpoints and 0.046 m over
  39 marks), so it is unlikely to be noise. It more likely reflects where each sample
  lies. Only 5 of the 91 checkpoints are inside a site box; they are spread
  across the island. The bench marks sit at six sites, two thirds of them in San Juan
  and Mayagüez, where the area comparison also gives the larger differences. Read
  together: the 2018 offset against PRVD02 varies across the island, about 2 cm on
  average at the checkpoints and about 6 cm at these sites.
- **Raised marks are reported but not used.** A bare-earth DEM does not model a disk on
  a bridge pier or a wall. With them included, D24 reads -0.073 m and the spread more
  than doubles.
- **Geoid models: both fit seven marks.** Seven usable marks also have an
  NAD 83(2011) epoch 2010.00 ellipsoidal height, so the observed geoid height h - H can
  be compared with the models. It exceeds GEOID12B by a median of +0.008 m (RMSE
  0.029 m, all seven within 0.052 m) and GEOID18 by +0.013 m (RMSE 0.027 m). The two
  models differ by under 0.016 m at these marks, so seven marks at two sites cannot rank
  them. GEOID12B also fits 9 leveled marks of the 2016 checkpoint survey to +0.016 m mean
  (sd 0.044) ("2016 vertical control: what is public"). Before the sampler fix this
  check read +0.122 and +0.135 m; that was the defect (see
  [Sampler correction](#sampler-correction-2026-12-15)).

Limits:

- The published heights come from the PRVD02 leveling adjustment. 38 of the 39
  ground-level marks were last recovered before Hurricane Maria, and a recovery reports
  the mark's condition, not a new height. Motion since the leveling shifts both
  surveys' difference from the mark; only motion between 2018 and 2024 shifts
  D24 - 2018.
- Guánica has one ground-level mark (DO1309, last recovered 2008). It reads -0.063 m
  in D24 and +0.041 m in 2018, within the spread elsewhere. One mark cannot test the
  2020 earthquakes there.
- A disk on a curb or on a monument top is sampled from a 1 m grid. A curb is a
  0.1-0.2 m step, and a monument may stand above the ground around it. This widens the
  spread (NMAD 0.10-0.15 m). It does not change D24 - 2018, because both surveys are
  sampled the same way.
- Mark positions are mostly NAD 83(1986), used as NAD 83(2011); the difference is under
  a metre.

## 2016 against 2018 on open ground

The 2016 Commonwealth lidar (TNM project `PR_PuertoRico_2015`, catalog
`usgs_3dep_opr_pr_puertorico_2015`) was flown, its vendor reports, in two campaigns,
2016-01-26 to 2016-05-15 and 2016-12-08 to 2017-03-16. Its point cloud also holds lines
flown in September and October 2015 (see
[2016 offsets: collection or place](#2016-offsets-collection-or-place)). Like the 2018
lidar it is PRVD02 through GEOID12B, so the two are differenced directly. Hurricane Maria
(2017-09-20) falls between them. On flat ground that the storm should not have changed, the difference is the
offset between the surveys.

- Script: `scripts/compare_lidar_2016_2018.py`. `select` records each core's 2016 tiles
  in the tile config; `run` writes the receipt.
- Receipt: `evidence/dem_sources/lidar_2016_vs_2018_2026-12-15/`. The 72 2016 tiles
  (619 MB) were downloaded, hashed, used and deleted. The 2018, D24 and WorldCover
  rasters were read as windows and are identified by ETag. First run on 2026-12-03; run
  again on 2026-12-15 with the corrected sampler. Every 2016 - 2018 figure and every
  tile hash came out the same; the D24 columns and the checkpoints moved (see
  [Sampler correction](#sampler-correction-2026-12-15)).
- **Cores.** A 3 x 3 km core at each site centre, on the 2018 tile's own 1 m grid
  (NAD83(2011) UTM). The 2016 DEM, published only as Original Product Resolution tiles
  (1.5 km, EPSG:6566), is warped onto it bilinearly. D24 is read on the same grid as a
  control.
- **Open flat ground.** Pixels count when:
  - Horn slope is under 2 degrees in both 2016 and 2018;
  - ESA WorldCover 2021 (v200, 10 m) is grassland, cropland or bare / sparse vegetation
    over the whole 21 x 21 m square around the pixel;
  - all three surveys have a value.

  Flat tree cover and flat built-up land, under the same rules, are contrast rows.
- **Datums.** D24 is compared on a GEOID18 basis, as in the D24 section:
  D24 - (2018 + GEOID12B - GEOID18) and (2016 + GEOID12B - GEOID18) - D24.
- **Checkpoints.** The 2016 DEM is also sampled at USGS's 91 D24 checkpoints (90 have a
  value). Each site also reports the checkpoints within 15 km of its centre.

Open flat ground (median, NMAD in brackets, metres):

| Site | Open flat pixels | 2016 - 2018 | D24 - 2018, GEOID18 basis | 2016 - D24, GEOID18 basis | Beyond 0.5 m, 2016 - 2018 (%) |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 539,324 | -0.088 (0.076) | -0.011 (0.073) | -0.077 (0.079) | 0.48 |
| Central cordillera (Cerro de Punta) | 458 | -0.034 (0.064) | -0.020 (0.079) | -0.015 (0.098) | 0.44 |
| El Yunque (Sierra de Luquillo) | 0 | | | | |
| Dry south coast (Guánica) | 530,159 | -0.282 (0.075) | -0.060 (0.067) | -0.231 (0.098) | 0.92 |
| Urban San Juan | 83,472 | -0.140 (0.080) | -0.095 (0.100) | -0.040 (0.126) | 0.39 |
| West coast (Mayagüez) | 43,529 | -0.053 (0.033) | -0.090 (0.018) | +0.035 (0.046) | 0.53 |
| East-central (Cayey) | 13,685 | +0.060 (0.097) | -0.080 (0.023) | +0.145 (0.087) | 0.69 |
| North-east (Carolina), registered D24 tile | 3,591 | -0.132 (0.075) | -0.062 (0.122) | -0.072 (0.147) | 3.59 |
| All open flat ground | 1,214,218 | -0.177 (0.147) | -0.040 (0.077) | -0.138 (0.135) | 0.68 |

El Yunque has no open flat ground, and Cerro de Punta and Carolina have too little for a
site value. Hatillo and Guánica hold 88% of the pooled pixels, so the pooled row is not
an island-wide offset.

Flat tree cover and flat built-up land (medians, metres):

| Site | Tree cover pixels | 2016 - 2018 | D24 - 2018 | Built-up pixels | 2016 - 2018 | D24 - 2018 |
|---|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 44,990 | -0.085 | -0.010 | 273,021 | -0.020 | -0.010 |
| Central cordillera (Cerro de Punta) | 7,379 | -0.007 | -0.031 | 64 | +2.455 | +2.426 |
| El Yunque (Sierra de Luquillo) | 821 | -0.032 | -0.084 | 0 | | |
| Dry south coast (Guánica) | 158,464 | -0.259 | -0.058 | 475,889 | -0.268 | -0.079 |
| Urban San Juan | 102,246 | -0.136 | -0.079 | 1,659,793 | -0.165 | -0.059 |
| West coast (Mayagüez) | 83,589 | -0.066 | -0.096 | 550,019 | -0.076 | -0.098 |
| East-central (Cayey) | 7,280 | -0.025 | -0.111 | 117,220 | +0.060 | -0.099 |
| North-east (Carolina), registered D24 tile | 144,525 | -0.400 | -0.888 | 80,482 | -0.125 | -0.078 |
| All sites | 549,294 | -0.180 | -0.087 | 3,156,488 | -0.137 | -0.072 |

By 2016 tile, on open and built-up flat ground. The table gives the range of the tile
medians over tiles with at least 1 ha of such ground. Tree cover is left out because
ground classification under canopy differs between the surveys. The last column is the
median, over tiles with at least 0.2 ha of each class, of built-up minus open inside the
same tile.

| Site | 2016 tiles counted | 2016 - 2018 | D24 - 2018 | 2016 - D24 | Built-up - open inside tiles (tiles) |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 6 of 12 | -0.112 to -0.006 | -0.029 to +0.018 | -0.096 to -0.013 | +0.018 (6) |
| Dry south coast (Guánica) | 5 of 9 | -0.336 to -0.255 | -0.087 to -0.028 | -0.299 to -0.191 | +0.008 (3) |
| Urban San Juan | 8 of 9 | -0.403 to -0.071 | -0.134 to -0.017 | -0.308 to +0.027 | +0.004 (5) |
| West coast (Mayagüez) | 7 of 9 | -0.108 to -0.054 | -0.102 to -0.090 | -0.008 to +0.041 | -0.003 (5) |
| East-central (Cayey) | 2 of 6 | +0.002 to +0.071 | -0.107 to -0.097 | +0.103 to +0.165 | -0.032 (2) |
| North-east (Carolina), registered D24 tile | 1 of 9 | -0.124 | -0.078 | -0.046 | |

Over all 29 counted tiles, the tile medians have a standard deviation of 0.108 m for
2016 - 2018 (NMAD 0.076 m), 0.039 m for D24 - 2018 (NMAD 0.036 m) and 0.111 m for
2016 - D24 (NMAD 0.120 m).

Checkpoints within 15 km of each site centre (medians, metres; checkpoint heights on a
GEOID18 basis):

| Site | Checkpoints | 2016 - 2018 at them | 2016 - checkpoint | 2018 - checkpoint | 2016 - 2018, open flat core |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 3 | -0.021 | -0.064 | -0.043 | -0.088 |
| Central cordillera (Cerro de Punta) | 6 | -0.044 | -0.020 | +0.019 | -0.034 |
| El Yunque (Sierra de Luquillo) | 8 | -0.003 | -0.021 | +0.013 | |
| Dry south coast (Guánica) | 5 | -0.122 | -0.005 | +0.117 | -0.282 |
| Urban San Juan | 5 | -0.062 | -0.046 | +0.018 | -0.140 |
| West coast (Mayagüez) | 5 | -0.091 | -0.047 | +0.044 | -0.053 |
| East-central (Cayey) | 4 | +0.006 | +0.110 | +0.100 | +0.060 |
| North-east (Carolina), registered D24 tile | 7 | -0.003 | -0.011 | +0.020 | -0.132 |

Over all 90 checkpoints with a 2016 value, 2016 - 2018 is -0.064 m (NMAD 0.096 m).
2016 reads -0.042 m against the checkpoints and 2018 reads +0.021 m (NMAD 0.101 and
0.087 m).

- **Place sets the difference, not land cover.** At Guánica, open, tree-covered and
  built-up flat ground read -0.282, -0.259 and -0.268 m. San Juan reads -0.140, -0.136
  and -0.165 m, and Mayagüez -0.053, -0.066 and -0.076 m. Inside a single 2016 tile,
  built-up and open ground differ by a median of 0.018 m in absolute value (21 tiles,
  -0.062 to +0.051 m). Where the classes differ across a site, they lie in different
  tiles. At Hatillo, built-up reads 0.068 m above open over the whole core but only
  0.018 m inside tiles. 77% of Hatillo's open ground is in the southern row of counted
  tiles (-0.080 to -0.112 m), and 80% of its built-up ground is in the row north of it
  (-0.006 to -0.028 m). Regrowth or debris would raise vegetated ground and leave pavement alone, so
  a shift that pavement shares is between the surveys.
- **The movement from tile to tile belongs to 2016.** Of the three pairs, the one
  without 2016 moves least. D24 - 2018 tile medians have a standard deviation of
  0.039 m, against 0.108 and 0.111 m for the two pairs that include 2016. In San Juan,
  2016 - 2018 runs from -0.071 to -0.403 m between tiles, while D24 - 2018 stays within
  -0.017 to -0.134 m. The -0.403 m tile (19QHA39006750) reads -0.095 m in D24 - 2018.
  At Guánica the whole core is low: every counted tile reads -0.255 to -0.336 m.
  Island-wide, about three quarters of the tile-to-tile movement is 2016's and a little
  under a quarter is 2018's (see [2016 place pattern: whose is it](#2016-place-pattern-whose-is-it)).
- **2016 against PRVD02, through D24.** D24 sits on the NGS leveling within 2 cm
  (median -0.019 m at 39 ground-level marks; see [NGS benchmarks](#ngs-benchmarks)). So
  2016 - D24 measures 2016 against PRVD02 to about 2 cm. On open flat ground it runs
  from -0.231 m (Guánica) to +0.145 m (Cayey). 2018 reads above D24 at every site with
  open flat ground, by 0.011 to 0.095 m. The direct route agrees at Guánica: 2016 - 2018
  is -0.282 m, and 2018 sits about 0.06 m above the bench marks, which leaves about
  -0.22 m.
- **The checkpoints do not show these departures.** Across the island, 2016 is nearly as
  close to the checkpoint heights as 2018 (NMAD 0.101 against 0.087 m). That fits the 2016
  DEM's own reported accuracy, NVA RMSEz 9.4 cm at 127 checkpoints (DEM metadata, T1).
  Near the cores the checkpoints do not reproduce the core levels either. At the five
  near Guánica, 2016 - 2018 is -0.122 m, against -0.282 m in the core, and 2016 reads
  -0.005 m against them. The 2016 departures are local, a few kilometres across.
  Checkpoints are sparse (3 to 8 within 15 km of each site) and mostly miss them.
- **The vendor's example tile.** The 2018 project's differences report (T2, see the
  D24 section) gives about 35 cm of 2018-over-2016 ground on vegetated land at tile
  19QFA23503900. One of the 2016 tiles at the Mayagüez core carries that name. On its
  open and built-up flat ground (49,233 pixels), 2016 - 2018 is -0.100 m, D24 - 2018
  is -0.097 m and 2016 - D24 is -0.007 m. So 2016 and D24 agree, and 2018 sits 0.10 m
  above both. About 0.10 m of the report's 0.35 m is therefore 2018's level on stable
  ground. The rest is on vegetated ground, which this comparison does not split by
  tile.
- **Where the storm shows: Carolina's flat tree cover.** Tree cover is 80% of the
  Carolina core. On its 144,525 pixels of flat tree cover, 2018 reads 0.400 m above
  2016 and 0.888 m above D24 (NMAD 0.291 and 0.502 m), and 15.2% of 2016 - 2018 is
  beyond 0.5 m. 2018 reads highest, 2016 next and D24 lowest. This is the mechanism the
  2018 project reports: debris and regrowth kept in the ground class after Maria. The
  same core's built-up ground (-0.125 m; D24 - 2018 -0.078 m) behaves like the other
  sites. At the six other sites with open flat ground, flat tree cover reads within
  0.09 m of the open ground.

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| On flat ground, 2016 - 2018 is a level difference between the surveys, not land-cover change | Open, tree-covered and built-up ground agree at each site; inside tiles built-up and open differ by a median absolute 0.018 m over 21 tiles (T1 survey DEMs) | High (Carolina's tree cover excepted) |
| The level moves with location at the scale of the 1.5 km tiles, and the movement is 2016's | 29 tiles: tile-median standard deviation 0.108 and 0.111 m for the pairs with 2016, 0.039 m for D24 - 2018 | Moderate (tiles cluster at five sites). Island-wide, the next section finds the same tile-scale movement and ties it to place, not to 2016's collection; over 3,136 tiles about three quarters of it is 2016's and a little under a quarter 2018's |
| Against PRVD02, 2016 at these cores reads -0.23 to +0.15 m | 2016 - D24, with D24 within 2 cm of the NGS leveling (median -0.019 m at 39 marks) | Moderate (two steps; D24 post-dates the 2020 earthquakes) |
| Across the island, 2016 is nearly as close to surveyed heights as 2018 | 90 D24 checkpoints: 2016 -0.042 m, 2018 +0.021 m, NMAD 0.101 and 0.087 m | Moderate (sparse checkpoints miss the core departures) |
| After Maria, 2018 ground sits high under flat tree cover | Carolina: 0.40 m over 2016 and 0.89 m over D24 on 144,525 pixels; not seen at six other sites | Moderate at Carolina; not supported elsewhere on flat ground |
| About 0.10 m of the vendor's 0.35 m at tile 19QFA23503900 is 2018's level on stable ground | 49,233 pixels of open and built-up flat ground in that tile (T1), set against the report's figure (T2) | Moderate (one tile; the report's 0.35 m is not re-measured) |

Limits:

- Flat ground only: slope under 2 degrees and at least 10 m inside a land-cover class.
  Maria's landslides and channel changes are on slopes and are not tested. El Yunque has
  no open flat ground and Cerro de Punta 458 pixels, so the cordillera and the rainforest
  are not covered.
- WorldCover is from 2021, after both surveys. Ground that was built over or cleared
  between 2016 and 2021 is classed by its 2021 cover. Such pixels would show as
  differences beyond 0.5 m, which are 0.4-0.9% of open flat ground at the five sites with
  more than 10,000 open pixels.
- D24 was flown after the 2020 earthquakes and Hurricane Fiona, so at Guánica the D24
  control is not free of change. The direct 2016 - 2018 difference spans only the 2017
  hurricane season.
- The 2016 campaigns, days and flight lines are set against the offsets in the next
  section, not here. There, the tile-level departures follow place, not collection.
- The checkpoints near each site are D24's own 2024 QA points, 3 to 8 per site.
- The 2016 DEM is warped from state plane. On slopes under 2 degrees, a half-pixel shift
  moves heights by under 2 cm.

## 2016 offsets: collection or place

The section above finds that 2016 - 2018 on flat ground changes between sites and between
1.5 km tiles of one site, and that the change is 2016's. This section asks whether it
follows how 2016 was collected (collection periods, days, lifts, flight lines) or the
place. No 2016 tile carries a date, but every point in its point cloud carries its GPS
time and the number of its flight line (PointSourceId).

- Script: `scripts/attribute_lidar_2016_offsets.py`. `fetch` reads each tile into a
  resumable cache under `outputs/`. `depth` reads deeper octree levels where a tile's
  file-name date was not sampled. `analyze` writes the receipt.
- Receipt: `evidence/dem_sources/lidar_2016_flight_lines_2026-12-13/`.
  `attribution.json` holds the summary and the checks. `segments.json`, `pairs.json`,
  `scan.json` and `tiles.json` hold the rows the summary is recomputed from.
  `tiles_provenance.json` gives the key, ETag and size of every tile read. Run on
  2026-12-13.
- **Source.** NOAA Digital Coast dataset 8630 (InPort 54852), on public S3 as
  cloud-optimized LAZ (COPC), one file per 1.5 km tile. It holds the same points, GPS
  times and flight-line numbers as USGS's `USGS_LPC_PR_PuertoRico_2015_LAS_2018`
  (checked below).
  - All 4,452 tiles were read. Octree levels 0-2 of each were fetched by HTTP byte
    range, 93.1 GB in all. These levels are a spatially even sample that holds every
    flight line.
  - Nothing was kept.
- **Heights.** NOAA's copy is PRVD02 through GEOID18. Each point is moved to GEOID12B
  (z + N(GEOID18) - N(GEOID12B), both grids bilinear) to match both DEMs. At the tiles
  read, N(GEOID18) - N(GEOID12B) runs from -0.14 to +0.12 m, so this step cannot be left
  out.
- **Positions.** Every NOAA file is in NAD83(2011) UTM 19N, including the 909 tiles
  named in zone 20. Positions are reprojected to EPSG:6566.
- **Ground.** Points count when they are:
  - class 2, not withheld and not flagged overlap;
  - on ground where the 2018 slope is under 2 degrees and WorldCover is open or built-up
    (the mask of the per-tile breakdown above).

  A point's offset is its height minus the 2018 DEM, sampled bilinearly.
- **Units.**
  - A segment is one flight line inside one tile, with at least 200 kept points. Its
    offset is their median.
  - A flight line is a day and a PointSourceId. 45 of the 835 PointSourceIds recur on
    more than one day.
  - Days are local (AST).
  - A lift is a run of GPS times with no gap over 3 hours. Aircraft flying at the same
    time fall in one lift.
  - Collection periods are the vendor's two campaigns, plus period 0 for points dated
    before the first campaign.
- **Same place.** Two segments are compared only on the 100 m cells they share, with at
  least 30 kept points of each in the cell. Their gap is the median, over the shared
  cells, of one cell median minus the other.
- **Land change left out.** Shares of variance leave out segments more than 5 NMAD from
  the median. 109 segments on 60 tiles are left out, with offsets from -13.04 to
  +3.08 m: quarries, earthworks and fill. The receipt lists them. Medians and the
  same-cell gaps keep every segment.

### Collection periods

| Collection period | Segments | Tiles | Median (m) | NMAD (m) | Minus period 1, all segments (m, 95% CI) | Minus period 1, same 100 m cells (m, 95% CI) | Same-cell pairs |
|---|---|---|---|---|---|---|---|
| 0: before the report (2015-09-19..2016-01-25) | 602 | 208 | -0.115 | 0.035 | -0.039 [-0.042, -0.034] | -0.000 [-0.000, +0.001] | 520 |
| 1: 2016-01-26..2016-05-15 | 10,575 | 2,713 | -0.076 | 0.076 | - | - | - |
| 2: 2016-12-08..2017-03-16 | 2,452 | 671 | +0.021 | 0.050 | +0.097 [+0.094, +0.101] | -0.002 [-0.003, +0.000] | 1,135 |

Taken over all their segments, the periods differ. Period 2 reads 0.097 m higher than
period 1, and period 0 reads 0.039 m lower. Where lines of two periods cover the same
100 m cells, they agree to within 0.002 m. Each period flew different ground, and the
difference between periods is the difference between those places.

### Same place

| Same 100 m cells, two segments | Pairs | Median \|gap\| (m) | p90 \|gap\| (m) |
|---|---|---|---|
| same day, other line | 11,309 | 0.005 | 0.027 |
| other day, same period | 6,801 | 0.010 | 0.050 |
| other period | 1,655 | 0.010 | 0.061 |

Two lines over the same ground agree to about a centimetre, whether they were flown on
the same day, on another day or in another period.

- On the 189,564 cells covered by two or more segments, place takes 95.5% of the
  variance of the cell medians (omega squared 0.955). That is over 491,321 cell medians,
  with 7,582 beyond 5 NMAD left out.
- Along its own path inside one tile, one line's offset moves by a median of 0.072 m
  (p10 to p90 of its cell medians).

### Shares of variance

These are shares of the variance of the segment offsets, given as eta squared and as
omega squared. Eta squared rises with the number of groups even for noise. Omega squared
corrects for that and is about 0 for a factor that explains no more than chance.

| Factor | Groups | Eta squared | Omega squared |
|---|---|---|---|
| collection period | 3 | 0.172 | 0.172 |
| PointSourceId block (by 1000) | 4 | 0.131 | 0.131 |
| height band | 5 | 0.027 | 0.027 |
| day | 81 | 0.434 | 0.430 |
| lift | 85 | 0.439 | 0.435 |
| flight line (day and PointSourceId) | 879 | 0.749 | 0.732 |
| 10 km cell | 128 | 0.465 | 0.460 |
| 1.5 km tile | 3,122 | 0.864 | 0.823 |

Each day flew one area, so day, lift and flight line carry place with them. The factor
that is place alone, the 1.5 km tile, takes the most. Inside 10 km cells, day still
takes 0.41 (omega squared over 114 cells), and collection period and PointSourceId block
take 0.12 and 0.14. But the same-cell pairs show that two days over the same ground
agree. The day share inside a cell is the ground each day covered there.

By PointSourceId block and by height (2016 ground height in metres; medians of segment
offsets):

| PointSourceId block | Segments | Days | Tiles | Median (m) | p10, p90 (m) |
|---|---|---|---|---|---|
| 0-999 | 9,335 | 50 | 2,329 | -0.082 | -0.165, +0.029 |
| 1000-1999 | 3,223 | 36 | 831 | +0.012 | -0.108, +0.089 |
| 4000-4999 | 831 | 11 | 238 | -0.054 | -0.194, +0.054 |
| 9000-9999 | 240 | 1 | 84 | -0.098 | -0.277, +0.245 |

| Height (m) | Segments | Days | Tiles | Median (m) | p10, p90 (m) |
|---|---|---|---|---|---|
| -50 to 50 | 5,682 | 61 | 1,372 | -0.063 | -0.174, +0.049 |
| 50 to 150 | 4,052 | 65 | 1,136 | -0.066 | -0.161, +0.045 |
| 150 to 300 | 2,035 | 59 | 694 | -0.073 | -0.156, +0.054 |
| 300 to 600 | 1,363 | 55 | 429 | -0.025 | -0.145, +0.130 |
| 600 to 1400 | 497 | 29 | 182 | -0.002 | -0.111, +0.051 |

- Block 1000-1999 holds every period-2 segment (2,452 of its 3,223), so it reads like
  period 2.
- Ground above 300 m reads 0.04 to 0.07 m higher than ground below 300 m. Height takes
  only 3% of the variance.
- The vendor split the project into three areas by height above sea level (report,
  T2). Their bounds are not published, so the height bands stand in for them.

### How far apart tiles must be to differ

| Tiles apart (km) | Pairs | Median \|difference\| (m) | p90 (m) |
|---|---|---|---|
| 0-2 | 6,552 | 0.027 | 0.092 |
| 2-4 | 19,095 | 0.041 | 0.134 |
| 4-8 | 75,523 | 0.055 | 0.171 |
| 8-16 | 236,861 | 0.068 | 0.193 |
| 16-32 | 737,724 | 0.076 | 0.209 |
| 32-64 | 1,709,268 | 0.079 | 0.207 |
| 64-250 | 2,133,061 | 0.087 | 0.205 |

Neighbouring tiles differ by a median 0.027 m. The difference grows quickly up to about
16 km and slowly after that, reaching 0.087 m across the island. The pattern is smooth
over kilometres, not a step at the edges of flight blocks.

### What the place pattern is not

These tests use 3,113 tile medians. The 24 tiles beyond 5 NMAD are left out.

- **A tilt.** A plane takes 7.6% of the variance (0.047 m per 100 km to the east).
- **The geoid change.** NOAA's copy had to be moved from GEOID18 to GEOID12B. A slip in
  that step would follow N(GEOID18) - N(GEOID12B), which runs from -0.138 to +0.121 m at
  these tiles. The rank correlation is -0.22.
- **GNSS baselines.** The 2016 trajectories were processed against ten CORS stations,
  with aircraft kept within 40 km of a station (report Table 2).
  - A kinematic GNSS error grows with the baseline. But the departure from the island
    median does not grow with distance from the nearest station (rank correlation
    -0.03).
  - The signed offset rises a little with distance (rank correlation +0.12). The 87 tiles
    beyond 30 km lie on Vieques and Culebra (57, median -0.004 m), on the south coast
    around Guayama (20, +0.033 m) and on Mona (10, -0.043 m). They read higher, but they
    stray no further from the median.

| Nearest 2016 base station (km) | Tiles | Median offset (m) | Median \|departure from the island median\| (m) |
|---|---|---|---|
| 0-10 | 800 | -0.074 | 0.064 |
| 10-20 | 1,631 | -0.068 | 0.053 |
| 20-30 | 595 | -0.042 | 0.055 |
| 30-80 | 87 | -0.009 | 0.063 |

### Scan angle

Strip adjustment fits overlapping lines together, so a roll or smile in one line's
geometry is hidden where lines overlap. This test therefore stays inside each line:

- Each line's own points are binned by scan angle, which is negative to the aircraft's
  left.
- Each bin is set against the nadir bin of the same line, with at least 50 points per
  bin.
- The bins of one line lie a few hundred metres apart across track. Place enters there
  as scatter with no sign, while a geometry error has one sign everywhere.

| Scan angle | Lines | Minus nadir, median (m, 95% CI) | p10, p90 (m) |
|---|---|---|---|
| left, over 15 deg | 5,091 | -0.005 [-0.006, -0.004] | -0.055, +0.047 |
| left, 5-15 deg | 6,020 | -0.003 [-0.003, -0.002] | -0.036, +0.030 |
| right, 5-15 deg | 5,945 | +0.000 [-0.000, +0.001] | -0.034, +0.036 |
| right, over 15 deg | 5,011 | -0.006 [-0.007, -0.005] | -0.059, +0.044 |
| right minus left, 5-15 deg | 4,789 | +0.004 [+0.003, +0.005] | -0.047, +0.056 |
| right minus left, over 15 deg | 3,247 | -0.001 [-0.002, +0.001] | -0.074, +0.073 |

There is no roll: right minus left beyond 15 degrees is -0.001 m. Both swath edges read
5 to 6 mm below nadir. That is a symmetric bend of half a centimetre, an order of
magnitude under the spread between tiles.

### Lines flown in 2015

The vendor report and WESM date the survey from 2016-01-26. The point cloud also holds
lines flown on three days in 2015. NOAA InPort and the elevation inventory give
2015-09-19 as the start, and the points confirm it in both copies.

| Day (AST) | Tiles | Points | Ground points | Lines | PointSourceIds | Segment median (m) |
|---|---|---|---|---|---|---|
| 2015-09-19 | 129 | 67,553,623 | 26,783,914 | 11 | 334-4018 | -0.132 |
| 2015-09-27 | 47 | 21,388,486 | 3,696,689 | 2 | 272-273 | -0.078 |
| 2015-10-04 | 197 | 221,812,699 | 53,623,068 | 13 | 285-297 | -0.108 |

- 320 tiles carry a 2015 file-name date: 130 on 09-19, 47 on 09-27 and 143 on 10-04.
  They lie in zones 19QFA, 19QFV, 19QGA and 19QGV, in the west.
- The lines are single-channel, with scans of ±30 degrees, flown in the early morning.
- Their segments read 0.039 m lower than period 1 overall. Where both periods cover the
  same cells, they read the same as period 1 (-0.000 m over 520 pairs).

The report does not mention them. The catalog window of both 2016 entries now starts on
2015-09-19.

### Checks

| Check | Result |
|---|---|
| NOAA copy against the USGS copy (37 tiles read from USGS earlier) | -0.001 m [-0.002, +0.001] over 387 shared cells of the same line; median \|diff\| 0.007 m |
| Point cloud against the 2016 DEM at the same points | tile medians +0.001 m (p10 -0.002, p90 +0.003); 3,090 of 3,120 tiles within 0.01 m |
| Offset from 2018: point cloud against the 2016 DEM, per tile | median \|gap\| 0.002 m; 3,115 of 3,120 within 0.03 m |
| Core-box points against the per-tile medians of the section above | 29 of 29 tiles within 0.03 m (median \|gap\| 0.004 m) |
| NOAA file-name date against each tile's first point day | equal on 4,448 of 4,452; before on 0; after on 4, where level 3 holds the file-name day (1 to 7 points, none ground) |
| Every point day inside a collection period | 82 days, 2015-09-19 to 2017-02-27; outside every period: none |

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| The 2016 offset from 2018 follows place, not 2016's collection periods, days or flight lines | 19,765 same-cell pairs: median \|gap\| 0.005-0.010 m whatever separates the lines; place takes 95.5% of the variance on 189,564 shared cells (T1 point times and line numbers, 2018 DEM) | High |
| The difference between collection periods is the ground each covered | Overall +0.097 and -0.039 m against period 1; same cells -0.002 and -0.000 m over 1,135 and 520 pairs | High |
| The place pattern is smooth over kilometres and is not a tilt, the geoid change or distance from the GNSS base stations | 0.027 m between neighbouring tiles, 0.087 m across the island; plane 7.6%; geoid rank correlation -0.22; departure against base-station distance -0.03 (3,113 tiles) | Moderate (three causes are excluded; none is identified) |
| Line geometry adds about half a centimetre | Right minus left beyond 15 degrees -0.001 m over 3,247 lines; both edges 5-6 mm below nadir | Moderate (after strip adjustment; levels 0-2 sample) |
| Higher ground reads higher | Above 300 m: -0.025 and -0.002 m, against -0.063 to -0.073 m below; 3% of the variance | Low (the vendor's height areas are not published) |
| The 2016 point cloud holds lines flown on 2015-09-19, 09-27 and 10-04 | Point GPS times in both copies (T1); NOAA metadata begin date and file-name dates (T2) | High |

Limits:

- COPC levels 0-2 are a sample. They hold every flight line, but thin lines carry few
  points, and segments under 200 kept points are not counted.
- Shared cells lie where lines overlap, which is where strip adjustment forced them
  together. Same-cell agreement shows that no line, day or period was left offset
  against its neighbours. It cannot exclude an error spread smoothly over a whole
  block; the distance and scan-angle tests bound that.
- 2018 is the reference. Its own line and block structure is not separated here. The
  section above found D24 - 2018 steady between tiles (0.039 m), but only at 29 tiles.
  Over 3,136 tiles, a little under a quarter of the 2016 - 2018 tile variance is 2018's
  (see [2016 place pattern: whose is it](#2016-place-pattern-whose-is-it)).
- WorldCover is from 2021. Open ground that changed between 2016 and 2021 enters until
  the 5 NMAD rule removes it.
- The aircraft and sensor of each line are not published. The report names two Cessna
  172s with Riegl 680i scanners and a Piper Navajo with a Riegl 780 (T2). The
  PointSourceId blocks stand in for them, untested.
- This section leaves the cause of the place pattern open. The next section excludes
  ground motion and puts most of the pattern on 2016. 2016's vertical control remains
  the candidate.

## Tile lists of the flight-line section

The section above takes two tile lists from the TNM API:

- the 2018 1 m DEM tiles, against which it measures every point;
- the USGS copies of the 2016 tiles, for its copies check. The 4,452 tiles it analyses
  come from NOAA's S3 listing instead.

Its pager stopped at the first page that came back empty, without an error, and it kept
items the API repeats. Both lists were checked against listings that do not come from the
TNM API, and the pager was replaced.

- Script: `scripts/attribute_lidar_2016_offsets.py lists`. The strict lookup is
  `tnm_listing` in `scripts/check_3dep_vertical_realization.py`, now used by `fetch`.
- Receipt: `evidence/dem_sources/lidar_2016_tile_lists_2026-12-22/tile_lists.json`.
  Run twice; the two runs gave the same sets.
- Lookup: each list is paged on the items received, up to the API's total. An error,
  malformed or empty page before the total is asked again (up to six tries). Each list
  is the union of three answers, with a URL repeated inside an answer counted once.

| Check | Result |
|---|---|
| 2018 DEM tiles: TNM against the USGS S3 staged listing (T2) | 293 and 293, the same set (projects A 67, C 13, D 58, E 26, F 19, G 24, H 86) |
| Staged projects the answer leaves out | PR_PRVI_VI_B1 (11 tiles) and VI_B2 (9): the Virgin Islands, east of -65.20 by their own GeoTIFF headers |
| D's 2018 list | Both fetch catalogues (2026-12-09, 2026-12-13): 294 rows, 293 URLs, equal to the staged set |
| The repeated row | Every answer gives total 489 but 488 URLs. The API returns `USGS_1m_x86y204_PR_PRVI_A_2018.tif` again at offset 488 and counts it in the total |
| 2018 tiles D read | 277, all in the list; 16 listed tiles were not read |
| 2016 tiles: TNM against the rockyweb index and the S3 browse and metadata folders (T2) | 4,453 in all four (S3 holds no LAZ for this project) |
| USGS copy against NOAA 8630 | 4,452 shared; only USGS: `19QGA58002700`; only NOAA: none |

Why 16 listed 2018 tiles went unread:

- The 2018 projects overlap. East of about 66.5 W the island is published on two tile
  grids: UTM 19N (`x77`-`x86`, EPSG:26919) and UTM 20N (`x13`-`x22`, EPSG:26920), read from
  the headers.
- `_reference` opens a point batch's tiles in URL order and stops once every point has a
  height. A tile whose ground an earlier tile already covered is therefore not read.
- The rule, fixed before the run, sets each unread tile against the 2016 tiles whose TNM
  box overlaps it, using the per-tile cache of what each read:
  - 8 are explained: every overlapping 2016 tile read a 2018 tile that sorts earlier;
  - 8 are not explained by the rule.
- Second look, added after the first run and kept apart from the rule:
  - in each of the 8 rows, the 2016 tiles that read no earlier tile are 20 tiles in all;
  - all 20 have no ground point in the levels D read (`ground_read` 0 in D's
    `tiles.json`), so they never asked for a 2018 height.

The 2016 tile only the USGS copy has, `19QGA58002700`:

- 66.830-66.816 W, 18.077-18.090 N, inland in the south-west.
- 32,454,589 points, 137 MB; LAS 1.4, point format 6.
- Heights from -100.43 to 679.68 m, in NAD83(2011) / Puerto Rico and Virgin Is. +
  PRVD02 height (GEOID12B). Written 2018-06-21 by GeoCue LAS Updater, read from the
  header by HTTP range.
- WorldCover 2021: 92% tree cover, 6% grassland, 1.5% built-up. It is a full land tile,
  not a sliver of coast.
- NOAA 8630 holds every 2016 tile whose box touches it, so only this one is missing.

Tile names cannot find these neighbours. The 100 km square letter of the 2016 tiles
changes along this row: `19QGV56502700` lies to the west of `19QGA58002700`.

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| D's 2018 DEM list was complete, and its repeated row is the API's | TNM (three strict answers) equal to the S3 staged listing; D's cached lists equal to both (T2) | High |
| The repeat could not change a D value | `_reference` fills only points still without a height (code); the rows are one URL | High |
| No 2016 point lost its 2018 reference to the list | List complete; 16 unread tiles explained by order (8) or by 2016 tiles with no ground points read (20 tiles behind the other 8) | High for the list; Moderate for the second look (added after the run) |
| D's copies-check list was complete | TNM equal to rockyweb and both S3 folders (T2) | High |
| NOAA 8630 lacks one full inland 2016 tile | Set comparison; the tile's own header and metadata (T1, T2) | High; why NOAA lacks it is unknown |

Limits:

- The S3 staged listing, the rockyweb index and the S3 browse and metadata folders are
  USGS systems. They could share an upstream omission. NOAA 8630 is the only independent
  2016 listing, and it is one tile short.
- Only today's state is checked. The API's answers on 2026-12-09 and 2026-12-13 are
  known only through D's cached lists, which equal today's.
- One query box. Tiles outside it are not checked; the Virgin Islands projects are left
  out by design.
- The missing tile's header is read, not its points. A 4,453rd tile would add one tile
  to D's 4,452 (0.02%); it is not added.
- This leaves every figure of the section above as it was.

## 2016 place pattern: whose is it

The section above finds that 2016 - 2018 follows place. Three causes were left: errors of
the 2016 survey that follow place, errors of the 2018 survey that follow place, or the
ground moving between the two surveys. D24 is a third survey of the same ground, and it
separates them. With e each survey's own error at a place and m the ground's vertical
motion:

- 2016 - 2018 = e16 - e18 - m(2016 to 2018)
- D24 - 2018 = e24 - e18 + m(2018 to D24)

| If the place pattern is | 2016 - 2018 against D24 - 2018 | 2016 - D24 |
|---|---|---|
| 2018's errors | rise and fall together, slope near 1 | flat |
| 2016's errors | unrelated; D24 - 2018 is flat | carries the pattern |
| ground that keeps moving | move in opposite directions | carries it too |

With three surveys whose errors are independent, each survey's own tile-to-tile variance
follows from the three differences (the three-cornered hat):

- var(2018) = cov(2016 - 2018, D24 - 2018);
- var(2016) = var(2016 - 2018) - cov;
- var(D24) = var(D24 - 2018) - cov.

2018's share of the 2016 - 2018 variance is cov / var(2016 - 2018), the slope of
D24 - 2018 on 2016 - 2018. The rest is 2016's.

- Script: `scripts/trace_lidar_2016_place_pattern.py`. `fetch` reads D24 and 2018 over
  each tile into a resumable cache under `outputs/`. `gnss` downloads the station series.
  `analyze` writes the receipt.
- Receipt: `evidence/dem_sources/lidar_2016_place_pattern_2026-12-15/`.
  `attribution.json` holds the tests. `tiles.json` holds the 3,136 tile rows they are
  recomputed from. `gnss.json` holds each station's series hash and results.
  `tiles_provenance.json` gives the ETag, size and Last-Modified of each of the 332
  rasters read. Run on 2026-12-15. Running `analyze` again reproduces the receipt byte
  for byte.
- **Tiles.** The 3,137 tiles with a 2016 - 2018 median in the section above. That median
  is of the 2016 point cloud's kept ground points minus the 2018 DEM. The point cloud
  agrees with the 2016 DEM to +0.001 m. A tile's name gives its 1.5 km square in
  EPSG:6566.
- **D24 and 2018.** Both 1 m DEMs are cut in the same 10 km tiles on the same UTM grid.
  They are read in the same windows, pixel for pixel, with no resampling: 134 D24 tiles
  and 194 2018 tiles of projects A and C to H.
  - Where two 2018 projects cover a pixel, the first by letter counts.
  - Only each 10 km tile's inner square counts, so no pixel counts twice.
- **Mask.** As in the per-tile breakdown above: 2018 slope under 2 degrees, WorldCover
  open or built-up eroded by one 10 m cell, and both surveys valid. A tile counts with at
  least 500 pixels. 3,136 tiles count, with a median of 54,894 pixels each.
- **Heights.** D24 is PRVD02 through GEOID18 and 2018 through GEOID12B. D24 - 2018 is
  taken on a GEOID18 basis: D24 - (2018 + N(GEOID12B) - N(GEOID18)).
- **Cells.** D24 - 2018 is also taken per 100 m cell (at least 30 pixels), on the cells
  of the 2016 flight-line segments. 207,769 cells are shared.
- **GNSS.** Daily IGS20 positions of the 38 stations in the island box, from the Nevada
  Geodetic Laboratory (University of Nevada, Reno).
  - A tile within 10 km of a station gets that station's vertical change across two
    spans. The first runs from the tile's 2016 day (the day with most of its ground
    points) to the middle of the 2018 window (2018-10-17). The second runs from there to
    the middle of D24's window (2024-08-07).
  - Each end is the median of the days within 15 days of it.
- **Checkpoints.** USGS's 91 D24 non-vegetated (NVA) checkpoints, with the 2016 and 2018
  DEMs (sampled in the section above) and D24 at each. 87 lie in a counted tile.
- **Land change left out.** As before, the pair statistics leave out tiles more than
  5 NMAD from the median on either difference: 53 of 3,136.
- **Verdict rule**, fixed before the run:
  - 2018's: 2018's share at least 0.5, R squared at least 0.5, and an NMAD of 2016 - D24
    at most half that of 2016 - 2018.
  - 2016's: Spearman under 0.2 in absolute value, and an NMAD of D24 - 2018 at most half
    that of 2016 - 2018.
  - ground motion: Spearman at most -0.3.
  - Otherwise mixed.

### The test

| Unit | n | Left out | Spearman (95% CI) | R squared (95% CI) | 2018's share (95% CI) | Verdict |
|---|---|---|---|---|---|---|
| 1.5 km tiles | 3,083 | 53 | +0.337 [+0.305, +0.368] | 0.104 [0.083, 0.126] | 0.223 [0.197, 0.249] | mixed |
| Tiles, shared 100 m cells only | 2,992 | 48 | +0.343 [+0.310, +0.374] | 0.111 [0.090, 0.133] | 0.231 [0.205, 0.257] | mixed |
| 100 m cells, pooled | 199,081 | 8,688 | +0.338 | 0.095 | 0.267 | - |

Each survey's own tile-to-tile spread (three-cornered hat, standard deviation) and the
spread of each difference:

| Unit | 2016 (m) | 2018 (m) | D24 (m) | NMAD 2016 - 2018 (m) | NMAD D24 - 2018 (m) | NMAD 2016 - D24 (m) | 2016's share of 2016 - 2018 |
|---|---|---|---|---|---|---|---|
| 1.5 km tiles | 0.075 | 0.040 | 0.043 | 0.085 | 0.049 | 0.085 | 78% |
| Tiles, shared 100 m cells only | 0.074 | 0.041 | 0.043 | 0.082 | 0.047 | 0.083 | 77% |
| 100 m cells, pooled | 0.087 | 0.052 | 0.071 | 0.088 | 0.068 | 0.090 | 73% |

The verdict is mixed on both units:

- **Not 2018's.** 2018's share is 0.22 and R squared 0.10. Replacing 2018 by D24 leaves
  the spread where it was: the NMAD of 2016 - D24 is 0.085 m, the same as 2016 - 2018.
- **Not 2016's alone.** Spearman is +0.34, and D24 - 2018 keeps 58% of the 2016 - 2018
  NMAD (0.049 against 0.085 m).
- **Not ground motion.** The two differences move together. Motion would move them in
  opposite directions.
- **The shares.** About three quarters of the tile-to-tile variance of 2016 - 2018 is
  2016's. A little under a quarter is 2018's: 0.223, 95% CI 0.197 to 0.249.

The medians over all tiles are -0.062 m for 2016 - 2018, -0.039 m for D24 - 2018 and
-0.029 m for 2016 - D24. At the eight comparison sites, D24 - 2018 on flat ground was
-0.075 m (mean of the site medians).

### Spread with distance

Median |difference| between two tiles, metres:

| Tiles apart (km) | Pairs | 2016 - 2018 | D24 - 2018 | 2016 - D24 |
|---|---|---|---|---|
| 0-2 | 6,551 | 0.027 | 0.021 | 0.026 |
| 2-4 | 19,088 | 0.041 | 0.030 | 0.037 |
| 4-8 | 75,500 | 0.055 | 0.037 | 0.050 |
| 8-16 | 236,807 | 0.068 | 0.043 | 0.062 |
| 16-32 | 737,497 | 0.076 | 0.049 | 0.069 |
| 32-64 | 1,708,587 | 0.079 | 0.059 | 0.078 |
| 64-250 | 2,130,918 | 0.087 | 0.053 | 0.094 |

- D24 - 2018 is flatter at every distance: 0.021 m between neighbouring tiles and
  0.053 m across the island.
- 2016 - D24 follows the 2016 - 2018 curve. With D24 in place of 2018, the pattern
  stays.

### Ground motion

- **2016 to 2018.** For 1,039 tiles, the nearest station lies within 10 km and has days
  at both ends.
  - That station moved a median of 4 mm (p90 7 mm). For 99.1% of the tiles it moved
    under 1 cm.
  - Against that, the tiles spread by 0.085 m (NMAD).
  - The tile offsets do not follow the station's change (Spearman -0.10).
- **2018 to D24.** For 908 tiles the nearest station has days at both ends. It moved a
  median of 10 mm (p90 20 mm).
  - Several stations sank 1 to 3 cm: HUPR -28 mm, PRLP -20 mm, PRAR and PRHL -18 mm,
    PRLT -16 mm, P780 -12 mm and PRFJ -10 mm.
  - D24 - 2018 does not follow it (Spearman +0.06).
- **Rates.** Where a station has them, its 2015-2019 rates lie within ±2.4 mm/yr, except
  AOPR (-5.3 mm/yr) and HUPR (-7.6 mm/yr).
- **InSAR was not run.** The sign of the test and the stations already exclude motion as
  the cause. Motion between the stations is not measured (see Limits).

### Checkpoints

At the 87 D24 checkpoints in counted tiles, the question is which survey's own error,
against surveyed ground, follows the tile medians:

| Tile median | Against, at the checkpoint | Spearman |
|---|---|---|
| 2016 - 2018 | 2016 - checkpoint | +0.612 |
| 2016 - 2018 | checkpoint - 2018 | +0.124 |
| D24 - 2018 | checkpoint - 2018 | +0.596 |
| D24 - 2018 | D24 - checkpoint | +0.076 |

- The tile pattern of 2016 - 2018 is mostly 2016's error against surveyed ground.
- The tile pattern of D24 - 2018 is 2018's error, not D24's.
- The medians at these checkpoints (GEOID18 basis) are -0.040 m for 2016, +0.021 m for
  2018 and -0.012 m for D24.
- These are the values after the sampler correction of 2026-12-15. Before it, the four
  correlations read +0.592, +0.128, +0.602 and -0.114: every reading, and the verdict,
  is the same.

### Contradiction checks

- **D24's own blocks.** D24 was processed in parts. The main island is parts 4 (west)
  and 6 (east), which meet at EPSG:6566 x = 199,000 m. Within 5 km of that seam (84 tiles
  west, 135 east), medians in metres:

  | Difference | West | East | East minus west |
  |---|---|---|---|
  | 2016 - 2018 | -0.047 | -0.051 | -0.004 |
  | D24 - 2018 | -0.004 | -0.027 | -0.023 |
  | 2016 - D24 | -0.043 | -0.015 | +0.028 |

  D24 steps by 2 to 3 cm at its own seam. 2016 - 2018 does not step there.
- **A tilt in D24.**
  - A plane takes 13.5% of the D24 - 2018 variance and 18.5% of the 2016 - D24 variance.
    Both planes tilt north-south: D24 reads higher to the north by 0.112 and
    0.120 m per 100 km.
  - For 2016 - 2018 a plane takes 7.5%, with no north-south part (-0.002 m per
    100 km).
  - So either D24 tilts against both older surveys, or 2016 and 2018 share a tilt. The
    GNSS changes from 2018 to D24 show no such tilt.
  - It is not the geoid change: D24 - 2018 against N(GEOID18) - N(GEOID12B) gives
    Spearman +0.02.
- **The geoid change.** 2016 - 2018 correlates weakly with N(GEOID18) - N(GEOID12B)
  (Spearman -0.22). That correlation is 2016's: it stays in 2016 - D24 (-0.26) and is
  absent from D24 - 2018 (+0.02). Distance from the 2016 GNSS base stations stays
  unrelated in all three differences (Spearman of the absolute departure -0.03, -0.02 and
  +0.07).
- **2018 projects and place.** Omega squared over the tiles kept:

  | Factor | Groups | 2016 - 2018 | D24 - 2018 | 2016 - D24 |
  |---|---|---|---|---|
  | 2018 project | 7 | 0.141 | 0.201 | 0.226 |
  | D24 part, main island (4, 6) | 2 | 0.070 | 0.033 | 0.149 |
  | 10 km cell | 126 | 0.477 | 0.479 | 0.533 |

  | 2018 project | Tiles | 2016 - 2018 (m) | D24 - 2018 (m) | 2016 - D24 (m) |
  |---|---|---|---|---|
  | A | 748 | -0.095 | -0.052 | -0.031 |
  | C | 78 | -0.014 | -0.014 | +0.004 |
  | D | 528 | -0.100 | -0.030 | -0.065 |
  | E | 232 | -0.102 | -0.050 | -0.050 |
  | F | 447 | -0.050 | +0.024 | -0.071 |
  | G | 288 | -0.044 | -0.036 | -0.034 |
  | H | 815 | -0.003 | -0.056 | +0.052 |

  The 2018 projects are areas, so their shares hold place as well as any project offset.
  D24 - 2018 runs from -0.056 m (H) to +0.024 m (F).
- **The outer islands:**

  | Region | Tiles | 2016 - 2018 (m) | D24 - 2018 (m) | 2016 - D24 (m) | Spearman | 2018's share |
  |---|---|---|---|---|---|---|
  | Main island | 3,050 | -0.064 | -0.040 | -0.030 | +0.339 | 0.224 |
  | Vieques | 60 | +0.001 | -0.024 | +0.019 | +0.577 | 0.515 |
  | Culebra | 16 | -0.104 | +0.021 | -0.139 | +0.280 | 0.173 |
  | Mona | 10 | -0.043 | +0.084 | -0.128 | +0.652 | 0.515 |

  On Vieques and Mona, half the pattern is 2018's, against under a quarter on the main
  island. These are 70 tiles.
- **Height.** Ground height from 2018; medians in metres:

  | Height (m) | Tiles | 2016 - 2018 | D24 - 2018 | 2016 - D24 |
  |---|---|---|---|---|
  | -50 to 50 | 1,330 | -0.062 | -0.046 | -0.017 |
  | 50 to 150 | 800 | -0.065 | -0.038 | -0.040 |
  | 150 to 300 | 471 | -0.075 | -0.033 | -0.055 |
  | 300 to 600 | 369 | -0.049 | -0.037 | -0.010 |
  | 600 to 1400 | 166 | -0.013 | -0.022 | -0.004 |

  D24 - 2018 changes by 2.4 cm across the bands. Ground above 300 m reads higher in
  2016 - 2018, and it still does in 2016 - D24, so the effect is 2016's.

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| The place pattern of 2016 - 2018 is mostly 2016's: about three quarters of its tile-to-tile variance | Three-cornered hat on 3,083 tiles (2016's share 0.777) and 199,081 cells (0.733). At 87 D24 checkpoints, 2016's own error follows the tile pattern (Spearman +0.61) and 2018's hardly does (+0.12). (T1 survey DEMs and checkpoint heights) | Moderate-high (the hat assumes the surveys' errors are independent) |
| 2018 holds the rest, a little under a quarter | 2018's share 0.223 [0.197, 0.249]; D24 - 2018 follows 2018's error at the checkpoints (+0.60) | Moderate |
| Ground motion is not the cause | Spearman +0.34, against the -0.3 or below that motion gives. At 1,039 tiles beside a GNSS station, 99.1% of the stations moved under 1 cm from 2016 to 2018 (median 4 mm), against a tile spread of 0.085 m (T1 GNSS series) | High at the stations; moderate between them (no InSAR) |
| Each survey's own tile-to-tile spread on flat open ground is 2016 0.075 m, 2018 0.040 m and D24 0.043 m | Three-cornered hat, 3,083 tiles | Moderate |
| D24 steps 2-3 cm at its part 4/6 seam | 219 tiles within 5 km; 2016 - 2018 steps 0.004 m there | Moderate |
| D24 tilts against both older surveys, about 0.11 m per 100 km higher to the north | Plane fits to D24 - 2018 and 2016 - D24; not the geoid change; no matching GNSS change | Low-moderate (a tilt shared by 2016 and 2018 would look the same) |
| Ground above 300 m reading higher is 2016's | D24 - 2018 within 2.4 cm across height bands; the effect stays in 2016 - D24 | Moderate |

Limits:

- **The hat assumes independent errors.** An error shared by 2016 and 2018 (both on
  GEOID12B, possibly tied to the same CORS) would be counted as D24's. An error shared
  by 2018 and D24 would lower 2018's share.
- **D24 - 2018 includes the motion from 2018 to 2024.** At the stations that is a median
  of 10 mm, and up to 28 mm.
- **Motion between the stations is not measured.** OPERA DISP-S1 InSAR starts in July
  2016, after the first campaign, and loses coherence under vegetation. It would need an
  Earthdata login.
- **The checkpoints are D24's own 2024 QA survey**, 87 points.
- **Flat open and built-up ground only.** Slopes and canopy are not tested.
- **2016 values are point medians.** The 2016 values are medians of points, and
  D24 - 2018 is a median of pixels. Both use the same mask, but not the same samples.
- **GEOID12A is untested.** 2016 may have been processed with the older model; the PR grid
  was not found. The checkpoint survey report states GEOID12B for the checkpoints, and the
  DEM metadata states it for the DEM. Neither says which geoid LEG used in calibration.
- **The mechanism inside 2016 is not identified.** Its collection is excluded (section
  above), and so are a tilt, the geoid change, the GNSS baselines and ground motion.
  What remains is 2016's vertical control and block adjustment, which the vendor
  report does not detail. The next section reads what is public about them.

## 2016 vertical control: what is public

What inside 2016's processing makes its place pattern? The project report says Leading
Edge Geomatics (LEG) acquired and calibrated the survey, Dewberry processed it and ran QA,
and the swaths were "adjusted to control for absolute accuracy". This section reads every
public record of how 2016 was tied to the ground and tests the parts that can be tested.

- Script: `scripts/check_lidar_2016_control.py`.
  - `fetch` downloads the records and samples the 2016 OPR, 2018 and D24 1 m DEMs at each
    checkpoint, into a cache under `outputs/`.
  - Each tile lookup takes the union of three TNM API answers. One run lost three points'
    tiles to a short answer.
  - `analyze` writes the receipt.
- Receipt: `evidence/dem_sources/lidar_2016_control_2026-12-15/`.
  - `control.json` holds the tests, the report figures with their pages, the monument
    table and the search log.
  - `checkpoints.json` holds the 213 checkpoint rows the tests are recomputed from.
  - `provenance.json` gives the ETag or SHA-256 of every record, and the ETag of each of
    the 507 rasters read.
  - Run on 2026-12-15. Running `analyze` again reproduces the receipt byte for byte.
- **Sign and datum.** Each DEM minus the checkpoint (the report's Delta Z), all on
  GEOID12B:
  - e16 = 2016 - checkpoint;
  - e18 = 2018 - checkpoint;
  - e24 = D24 + N(GEOID18) - N(GEOID12B) - checkpoint.
- **Sampling.** Each DEM is read as the value of the pixel that contains the checkpoint
  (Dewberry's ArcMap test, report p57) and bilinearly. The bilinear value is computed
  here, because the containing pixel is needed too. When F ran, the shared
  `sample_raster` did not interpolate; it now computes the position the same way (see
  [Sampler correction](#sampler-correction-2026-12-15)).
- **Rules** were fixed before the run. Gate G0 had to pass before F1-F3 were reported.

### Records

| Record | Public | What it holds |
|---|---|---|
| Checkpoint survey report (Appendix A of the project report, 25 pp) | Yes | Dewberry's VRS RTK survey on HLCM Group's KEYNET network, 2016-01-30 to 02-05, on PRVD02 through GEOID12B: 3-minute occupations, about half of them re-observed, and 13 NGS monuments checked |
| Checkpoint workbook | Yes | 213 points: NVA-1 to 130 without NVA-127 and NVA-129, and VVA-1 to 85. The report states 215 (pp 3 and 7) but lists 213 |
| Interim checkpoints (shapefile) | Yes | 141 IDs, 132 of them in the workbook, with the same elevations. Its `.prj` names NAVD_1988 |
| Ground-control workbook | Yes | Only the ten CORS base stations of the report's Table 2. There are no surveyed ground control points |
| FGDC metadata of the vendor deliverables | Yes | The 82 calibration points with 13 monuments (metadata only), the 213 checkpoints ("Four" monuments), and the project lineage |
| Appendix B, Ground Control Survey Report (project report p61) | No | |
| The 82 calibration points | No | |
| LEG's 837 GPS check points and their lidar residuals (p14) | No | |
| LEG's final acquisition and calibration report: block or mean adjustments, and the three height areas (p8) | No | |
| The base station used for each mission | No | |

Places searched on 2026-12-15 (the log is in `control.json`):

- the USGS staged metadata of the project;
- the USGS LPC metadata;
- the NOAA 8630 bucket;
- NOAA InPort 54852;
- USGS ScienceBase;
- the USGS Publications Warehouse.

The data.gov catalog API could not be reached.

### G0: Dewberry's DEM test, reproduced

The test uses the 127 NVA points of Table 5, which is every workbook NVA point except
NVA-85. 126 of them have a 2016 value; NVA-82 lies in the south-east cloud void. Taking
the containing pixel, they give mean -0.022 m, median -0.026, standard deviation 0.092,
RMSE 0.094, minimum -0.264 and maximum 0.224. These match Table 14 (p58) to the
millimetre.

The gate passes. Its rule was n within 3 of 127, and mean and RMSE each within 0.01 m. The
84 VVA points give a mean of +0.015 m, against the report's +0.016 m at 85 points.

### Tests

| Test | Rule | Result | Verdict |
|---|---|---|---|
| F1: whose error the checkpoints show in the 2016 - 2018 tile pattern | Spearman(e16, tile) at least 0.4 with CI low above 0.2, and abs(Spearman(-e18, tile)) under 0.2 | e16: +0.730 [+0.608, +0.824]. -e18: -0.069 [-0.249, +0.119]. 113 NVA points in tiles of the 2026-12-15 receipt | 2016's |
| F2: does the island-wide offset close at the checkpoints | Within 0.02 m of the tiles' median 2016 - 2018 of -0.062 m | median e16 - median e18 = -0.026 - 0.046 = -0.072 m | Closes |
| F3: blocks or a smooth field | Best grouping's omega squared at least 0.2 and 0.1 above a smooth surface's adjusted R squared (block-like), or the reverse (smooth) | See below | Undetermined at both levels |

At the 126 NVA points (medians, 95% CI):

| Error | Median (m) | 95% CI |
|---|---|---|
| e16 | -0.026 | -0.051, -0.008 |
| e18 | +0.046 | +0.036, +0.060 |
| e24 | +0.007 | -0.013, +0.019 |

2016 reads 2.6 cm below the checkpoints, 2018 reads 4.6 cm above them, and D24 reads on
them. Two parts of the comparison come from different surveys:

- The level of 2016 - 2018 at these points is mostly 2018's.
- Its place pattern is 2016's (F1).

The paired median of 2016 - 2018 is -0.075 m [-0.093, -0.050]. With bilinear sampling, F1
gives +0.728.

F3, omega squared of each grouping and the adjusted R squared of a plane plus quadratic in
x and y:

| Unit | n | Nearest CORS (9) | Height band (3) | Campaign (3) | Flight block (4) | Smooth surface | Verdict |
|---|---|---|---|---|---|---|---|
| e16 at checkpoints | 113 | 0.185 | 0.035 | 0.147 | 0.202 | 0.154 | undetermined |
| 2016 - 2018 over tiles | 3,070 (24 left out) | 0.145 | 0.016 | 0.148 | 0.114 | 0.115 | undetermined |

- After the smooth surface is removed, no grouping keeps more than 0.067. The groupings
  and the surface take overlapping parts of the same 12-20%. The rest of 2016's error
  varies on a finer scale than any of them.
- The groupings are proxies for groups that are not public:
  - Height bands of under 300 m, 300-600 m and over 600 m stand in for LEG's "three
    areas based on height above sea level". They take under 4%.
  - Campaigns come from each tile's dominant day, and flight blocks from the PointSourceId
    thousand-block of the 2026-12-13 receipt.

### F4: LEG's check against Dewberry's

| Check | n | Mean (m) | RMS (m) | Page |
|---|---|---|---|---|
| LEG, raw lidar against GPS static check points ("Average dz") | 837 | +0.062 | 0.083 (sd 0.055) | 14 |
| Dewberry, swath NVA | 125 | -0.011 | 0.097 | 15 |
| Dewberry, classified NVA | 127 | -0.023 | 0.093 | 43 |
| Dewberry, DEM NVA | 127 | -0.022 | 0.094 | 58 |

The square root of 0.062² + 0.055² is 0.083, so LEG's figure behaves like a signed mean.
A mean of |dz| fits as well: a zero-mean error with RMS 0.083 has a mean |dz| of 0.066. The
identity does not choose between them. The readings:

| Reading of LEG's +0.062 | LEG control minus Dewberry's checkpoints |
|---|---|
| Lidar minus control (TerraScan's dz), checked after the final adjustment | -0.073 m |
| Control minus lidar | +0.051 m |
| Lidar minus control, checked before the final (mean) adjustment the lineage describes | consistent: the adjustment removed it |
| Mean of abs(dz) | consistent |

The column labels match TerraScan's control report, where dz is laser minus known (T4). If
that sign is read after the adjustment, LEG's control sits about 7 cm below Dewberry's
checkpoints. Appendix B and the 837 residuals would settle which reading holds.

### F5: the checkpoints' own realization of PRVD02

The 13 NGS monuments Dewberry occupied were checked against the NGS Data Explorer. Twelve
are PRVD02 ADJUSTED, first order. UPRM GPS 13 is LMSL, third-order leveling. All 13 are
in GOOD condition.

| Measure | n | Mean (m) | Median (m) |
|---|---|---|---|
| VRS - data sheet, as the report gives it | 10 | -0.014 | -0.021 |
| VRS - leveled PRVD02, every leveled mark | 12 | -0.030 | -0.033 [-0.053, +0.005] |
| VRS ellipsoid height (H + N(GEOID12B)) - NGS h | 10 | -0.019 | -0.005 |
| GEOID12B misfit at leveled marks with h | 9 | +0.016 (sd 0.044) | +0.003 |

- The report gives "N/A" for BERRIOS and COCO, though both have leveled heights:
  - BERRIOS: -0.112 m against leveling and -0.116 m ellipsoidally, so a real VRS miss at
    that mark.
  - COCO: -0.114 m against leveling but -0.007 m ellipsoidally. That is a GEOID12B misfit
    of +0.107 m there, not a VRS error.
- The checkpoints may realize PRVD02 2 to 3 cm low (the interval reaches +0.005). That
  would move e16, e18 and e24 together. It does not change F1, or the difference in F2.

### F6 and F7: calibration points and base stations

- **The calibration points can't be tested.** The FGDC record of the 82 calibration
  points carries only metadata:
  - observations from 2016-01-26 to 2017-03-16;
  - 13 NGS monuments;
  - a bounding box identical to that of the checkpoint and project records. 72 of the
    213 checkpoints fall outside it, so it is a template, not the points' extent.

  The checkpoint record states "Four" monuments; the report checks 13. The project lineage
  says:
  - "Adjustments were made to achieve a flight line to flight line data match (relative
    calibration) and subsequently adjusted to control for absolute accuracy."
  - "Vertical accuracy is achieved through the adjustment to ground control survey points
    within the finished product."
  - "Although the base station has absolute vertical accuracy, adjustments to sensor
    parameters introduces vertical error that must be normalized in the final (mean)
    adjustment."
- **Base stations (descriptive, added after Table 2 was first read).**
  - LEG's Table 2 ellipsoid heights equal NGS's NAD83(2011) epoch 2010.0 antenna reference
    point heights (CORS `coord_08`) at 8 of 10 stations. They differ by -0.011 m at PRGY
    and +0.004 m at PRJC.
  - Its orthometric column follows no single geoid. h - H - N has:
    - GEOID12B: median -0.034 m, range -0.142 to +0.009;
    - GEOID09: median -0.012 m, sd 0.039;
    - GEOID18: median -0.022 m, sd 0.045.
  - How LEG derived those heights is not stated.

### Contradiction checks

- **NVA and VVA.**
  - NVA: as G0.
  - VVA: mean +0.015 m, median +0.010, against the report's +0.016 and +0.016.
- **The interim subset.**
  - The 90 interim NVA points read 0.101 m lower in e16 than the other 36
    [-0.146, -0.055].
  - The cause is their place. 84 of the 90 lie on campaign-1 ground, where the 2016 - 2018
    tile median is itself 0.080 m lower [-0.113, -0.047]. With the tile median subtracted,
    the difference is -0.024 m [-0.043, +0.016].
  - 2018's error differs by -0.031 m there.
  - The interim `.prj` names NAVD_1988, but the elevations match the workbook at all 132
    shared points. The label is wrong, not the heights.
- **Re-observed and single points.**
  - Re-observed points minus single ones: +0.014 m [-0.030, +0.046].
  - The 102 re-observations agree with the first occupation to 0.016 m (sd). Fifteen of
    them were made on the same visit, 5 to 24 minutes apart.
- **Tile seams.** The 38 NVA points within 100 m of a 2016 tile edge differ from the rest
  by +0.022 m [-0.039, +0.057].
- **Pixel and bilinear sampling** differ by 0.018 m RMS, with a mean of 0.000.
- **Points without a 2016 tile:** NVA-82, NVA-85 and VVA-33, all in the south-east void.
  - The project report's Table 4 gives NVA-85's easting and northing the wrong way round.
  - Table 5 still lists NVA-82 and VVA-33.
  - 2018 has no value at VVA-11 and VVA-23.

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| The public data reproduce Dewberry's DEM accuracy test exactly | G0: six statistics of Table 14 to the millimetre at 126 points (T1 checkpoint survey and DEM) | High |
| At 2016's own checkpoints, the 2016 - 2018 place pattern is 2016's error | F1: Spearman +0.73 [+0.61, +0.82] for e16 against -0.07 for e18, 113 points. Agrees with the three-cornered hat above | High |
| The level of 2016 - 2018 at these points is mostly 2018 reading high (+0.046 m); 2016 reads -0.026 m | F2 closes within 0.010 m; D24 sits on the checkpoints (+0.007 m) | Moderate-high (the checkpoints' own realization is uncertain by about 3 cm) |
| 2016's error is neither clearly block-shaped nor a smooth field | F3 undetermined at checkpoints and over 3,070 tiles. The groupings are proxies | Moderate |
| LEG's three height areas, as height bands, do not carry the pattern | omega squared 0.016 (tiles), 0.035 (checkpoints) | Low-moderate (the real boundaries are not public) |
| LEG's control and Dewberry's checkpoints may differ by about 7 cm | F4, one of four readings | Low (unresolved without Appendix B) |
| The KEYNET VRS realization sits 2-3 cm below leveled PRVD02 | F5, 12 leveled marks, median -0.033 [-0.053, +0.005] | Low-moderate |

Limits and blind spots:

- **The mechanism is still not identified.** The records that would show it are not
  public: Appendix B, the 82 calibration points, LEG's 837 residuals, its block or mean
  adjustments, and the height-area boundaries. F can show only that 2016's error is not
  cleanly blocky or smooth under the proxies.
- **Truth precision.** The 102 re-observations agree to 0.016 m (about 1.1 cm per
  occupation). The VRS realization is checked at only 13 monuments.
- **Timing and terrain of the checkpoints.** They were surveyed between 2016-01-30 and
  02-05, early in campaign 1, and NVA points lie only in open terrain.
- **Power.** With 113 points, F3 at the checkpoints separates only large effects. The
  tile-level test carries most of the power, and it measures 2016 - 2018, which includes
  2018's quarter.
- **The base stations' orthometric heights** in Table 2 cannot be derived from any of the
  three geoids tested.

## Cerro de Punta summit

At the summit cell (18.172222, -66.591667) the 2018 lidar, averaged over the cell,
reads 1,330.55 m PRVD02: 1,331.78 m on EGM96 (offset +1.231 m) and
1,331.02 m on EGM2008 (offset +0.473 m). At the same cell the DEMs read lower:

| DEM | Height | Lidar on its datum | DEM minus lidar |
|---|---|---|---|
| SRTMGL1 (EGM96) | 1,325.0 m | 1,331.78 m | -6.8 m |
| NASADEM (EGM96) | 1,323.0 m | 1,331.78 m | -8.8 m |
| COP30 (EGM2008) | 1,328.29 m | 1,331.02 m | -2.7 m |

The sign is the opposite of the island-wide bias (DEMs above bare earth), and the
datum offset is only about 1 m, so this is not a datum error. 30 m radar DEMs flatten
narrow peaks; the summit is the cell where that shows most.

## Sampler correction (2026-12-15)

The point samples of three receipts came from the shared sampler `sample_raster` in
`scripts/check_3dep_vertical_realization.py`, which did not interpolate. It was fixed
and the three receipts were run again.

- **Cause.** `DatasetReader.index(op=float)` casts the pixel position to int (rasterio
  1.4.4, 1.5.0 and 1.5.2). The sampler therefore returned the mean of the four cells
  around the top-left corner of the pixel holding the point, not the value at the point.
  It now takes the fractional position from the inverse geotransform. A test on a plane
  raster fails on the old code (200.10 against 200.15) and passes on the new one.
- **TNM API answers.** During the re-runs the TNM API at times answered HTTP 200 with an
  error object and no items, which the old code read as no tiles. It is also known to
  answer with fewer items than it holds. Each lookup now rejects an answer without its
  items, asks again (up to six tries), and takes the union of three answers. In these
  runs no point or mark got different answers. Paged listings (`tnm_listing`) also ask
  again for a page that comes back empty before the API's total, and drop an item the
  API repeats at a later offset; the flight-line section's lists now use it (see
  [Tile lists of the flight-line section](#tile-lists-of-the-flight-line-section)).
- **Tested against the defect and against PROJ.** At every point of the old and new
  receipts (91 checkpoints, 72 marks, and the 90 checkpoints with a 2016 value), the old
  DEM and geoid values equal the fixed sampler evaluated at that pixel corner, and the
  new values equal the fixed sampler at the point, to the millimetre. The fixed geoid
  heights equal PROJ `vgridshift` on the same grids exactly. The defect's GEOID12B
  heights were off by 0.135 m RMS at the checkpoints and 0.197 m RMS at the marks (up to
  0.37 m). It moved N(GEOID12B) - N(GEOID18) by only 0.006 m RMS (up to 0.03 m), and the
  1 m DEM values by 0.027-0.029 m RMS at the checkpoints (up to 0.15 m) and 0.21-0.26 m
  RMS at the marks, where raised marks sit on structures (up to 1.6 m).
- **What moved** (medians, metres):

  | Figure | Before | After |
  |---|---|---|
  | D24 - checkpoint (91), and its RMSE | -0.006, 0.049 | -0.011, 0.044 (USGS reports 0.045) |
  | 2018 - checkpoint, GEOID18 basis (91) | +0.029 | +0.022 |
  | D24 - 2018 at the checkpoints | -0.034 | -0.036 |
  | D24 - bench mark, ground level (39) | -0.001 | -0.019 |
  | 2018 - bench mark, GEOID18 basis (39) | +0.069 | +0.058 |
  | D24 - 2018 at the bench marks (39) | -0.069 | -0.077 |
  | Gap between the two D24 - 2018 figures | 0.035 (2.7 times its error) | 0.041 (3.2 times) |
  | Observed geoid height - GEOID12B (7 marks) | +0.122 | +0.008 |
  | D24 - 2018, all open flat ground | -0.044 | -0.040 |
  | Spearman at 87 checkpoints, 2016's error and 2018's (place pattern) | +0.592, +0.128 | +0.612, +0.124 |

- **What did not move.** Every 2016 - 2018 figure at the eight cores: both surveys are on
  GEOID12B and are read on grids, not through the sampler. The 72 tile medians that the
  flight-line section checks against are identical. So are the place-pattern section's
  3,136 tiles, its GNSS and its verdict, and the vertical-control section, which uses its
  own sampler. Every finding keeps its direction; the checkpoint-benchmark contradiction
  is now sharper.
- **Receipts.** `3dep_vertical_realization_2026-12-15`, `ngs_benchmarks_2026-12-15` and
  `lidar_2016_vs_2018_2026-12-15` replace `3dep_vertical_realization_2026-11-26`,
  `ngs_benchmarks_2026-12-03` and `lidar_2016_vs_2018_2026-12-03`, which stay in the git
  history. The place-pattern receipt was rewritten in place. The flight-line receipt
  (`lidar_2016_flight_lines_2026-12-13`) still names the 2026-12-03 comparison in its
  method text; its tile medians are the same in the new one.

## Caveats

- Surface models against bare earth: the DEM minus lidar difference is mostly canopy
  and buildings, not error in the ground.
- Epochs differ: 2000 (SRTM), 2006-2011 (AW3D30), 2011-2015 (COP30), 2015-2017 (2016
  lidar: two campaigns in 2016-2017 and lines flown in September-October 2015; compared
  only on flat ground), 2018-2019 (lidar), 2023-2025 (D24). The 2018 lidar was flown after Hurricane Maria stripped much of the
  canopy. That changes a bare-earth surface only through ground classification (see
  the D24 section), but the older surface models saw the canopy before the storm.
- Horizontal: the lidar is NAD83(2011) and the global DEMs WGS 84 / ITRF; the 1-2 m
  difference is under a tenth of a 30 m cell and is not corrected.
- Eight 10 km tiles (about 800 km2, less where a tile reaches the sea) sample about
  8,900 km2 of land. They were chosen for terrain variety, not at random, so the
  island-wide numbers weight each terrain by its tile, not by its area.
- The CUDEM datum test is not independent of CUDEM's own inputs, and the D24
  checkpoints test D24 only against its own QA survey. The NGS bench marks test both
  surveys independently, but at 39 ground-level marks on six sites, with heights from
  the PRVD02 leveling that most marks have not been re-leveled since.

## Open leads

- The 2018 offset against PRVD02: about 2 cm at the checkpoints, about 6 cm at the
  bench marks (D24 - 2018 differs by 0.041 m between them, about 3 times its sampling
  error). Map it over the island, using checkpoints and bench marks outside the eight
  site boxes.
- What inside 2016's processing makes its place pattern. About three quarters of the
  pattern is 2016's, and at 2016's own checkpoints it is 2016's error (Spearman +0.73).
  Its collection, a tilt, the geoid change, the GNSS baselines and ground motion are
  excluded. The public records do not show the mechanism (see "2016 vertical control:
  what is public"). Next steps:
  - The vendor's control and adjustment records for PR_PuertoRico_2015 (Leading Edge
    Geomatics; USGS contract G10PC00013, task order G15PD00885), to set the tile medians
    against the control points and blocks. The records are:
    - Appendix B;
    - the 82 calibration points;
    - the 837 GPS check points with their residuals;
    - the final acquisition and calibration report, with its block or mean adjustments
      and the three height areas;
    - the base station of each mission;
    - the geoid used.

    None of them was in the places searched on 2026-12-15. Estimated chances:
    - about 5% that they are public somewhere not yet searched;
    - about 35% through an informal request to USGS 3DEP or NGTOC user services;
    - about 60% through a USGS FOIA request (20 working days by statute, realistically 2
      to 6 months).

    The risks are records disposition on a 2015-2017 task order and exemption 4 for the
    vendor's report.
  - GEOID12A - GEOID12B, in case 2016 was processed with the older model. The weak
    correlation of 2016 - 2018 with GEOID18 - GEOID12B (Spearman -0.22) is 2016's. NGS's
    GEOID12A grid for Puerto Rico was not reachable, and the PROJ CDN carries only
    GEOID12B. The checkpoints and the DEM state GEOID12B. LEG's base-station orthometric
    heights follow no single geoid (GEOID09 comes closest, sd 0.039 m).
- A second USGS delivery of the 2016 point cloud, `USGS_LPC_PR_PuertoRico_2016_LAS_2017`.
  It has 2,457 tiles, every one also named in the 4,453-tile `_2015_LAS_2018` delivery
  that NOAA 8630 copies. Compare the two at shared tiles: same points, or processed again
  between 2017 and 2018? If reprocessed, the change could bear on 2016's place pattern.
- Why NOAA 8630 lacks `19QGA58002700`. Ask NOAA's Digital Coast or read InPort 54852's
  lineage. Read the tile at levels 0-2 if a 4,453rd tile is wanted.
- Why the KEYNET VRS realization of the 2016 checkpoints sits 2 to 3 cm below leveled
  PRVD02 at 12 NGS monuments, and why GEOID12B misfits COCO by +0.107 m.
  - InSAR (OPERA DISP-S1) for motion between the GNSS stations, from July 2016. It needs
    an Earthdata login.
- D24's own structure: a 2-3 cm step at its part 4/6 seam and a north-south tilt of
  about 0.11 m per 100 km against both older surveys. Test it with NGS bench marks
  across the island, together with the 2018 offset above.
- Who flew the 2016 point cloud's lines of 2015-09-19, 09-27 and 10-04, and why the
  vendor report leaves them out. Check the report's GPS-processing appendices and the
  lineage in InPort 54852.
- Why ground above 300 m reads 0.04 to 0.07 m higher in 2016 - 2018. It is 2016's:
  D24 - 2018 moves 2.4 cm across the height bands. Check whether it follows the vendor's
  three height areas.
- Carolina's flat tree cover, where 2018 reads 0.88 m above D24: what the cover is, and
  whether D24's vegetated checkpoints show the same.
- The vendor's 0.35 m at tile 19QFA23503900 on its vegetated ground, measured with all
  three surveys.
- Hurricane Irma (September 2017) also passed between the 2016 and 2018 surveys and is
  not in the events register.
- The 1.24 m disagreement between the two NCEI Mayagüez DEMs, both stated as MHW.
- The -0.30 m offset of NCEI San Juan 2015 against the lidar, both PRVD02.
- Coastal topobathy lidar DEMs (6211, 5154, 8571) have no fetcher, so they were not
  compared.
