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
  - `evidence/dem_sources/3dep_vertical_realization_2026-11-26/`: `geoid_statements.json`
    (each survey's datum and geoid in its own metadata) and `checkpoints.json` (both
    surveys at USGS's D24 checkpoints).
  - `evidence/dem_sources/ngs_benchmarks_2026-12-03/benchmarks.json`: both surveys at
    NGS leveled PRVD02 bench marks (`scripts/check_3dep_ngs_benchmarks.py`, see
    [NGS benchmarks](#ngs-benchmarks)).
  - `evidence/dem_sources/lidar_2016_vs_2018_2026-12-03/`: `comparison.json` (2016,
    2018 and D24 on flat ground at each site's 3 x 3 km core, by land cover and by 2016
    tile, plus the 2016 DEM at the D24 checkpoints) and `tiles_provenance.json` (each
    2016 tile's sha256) (`scripts/compare_lidar_2016_2018.py`, see
    [2016 against 2018 on open ground](#2016-against-2018-on-open-ground)).
- Lidar streamed: 4.40 GB in 18 tiles, each downloaded to a temporary file, hashed,
  used and deleted. No raster is committed.
- Run on 2026-11-26. It replaces the 2026-11-24 run, which moved the 2018 lidar off
  PRVD02 with GEOID18 instead of the GEOID12B the survey used.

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
  - D24 minus checkpoint: median -0.006 m, RMSE 0.049 m;
  - 2018 minus checkpoint: median +0.029 m (+0.008 m as published);
  - D24 minus 2018 at the checkpoints: median -0.034 m.

  So about 3 cm of the offset is a 2018 bias in open terrain at the checkpoints. The
  checkpoints are D24's own QA points, so they test 2018 independently but D24 only
  against its own control. The 2018 spread there (std 0.36 m) includes ground that
  changed between 2018 and 2024.
- **Benchmark test.** NGS leveled bench marks test both surveys with heights neither
  produced (see [NGS benchmarks](#ngs-benchmarks)). At 39 ground-level marks D24 reads
  -0.001 m and 2018 +0.069 m on a GEOID18 basis (medians), so at these sites the whole
  flat-ground level of D24 - 2018 is a 2018 offset, not the 3 cm the checkpoints give.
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
| About 3 cm of the level is a 2018 bias in open terrain | 91 D24 checkpoints (T1 survey heights) | Moderate (checkpoints are D24's own) |
| At the comparison sites the flat-ground level is a 2018 offset of about 7 cm; D24 sits on the leveling | 39 NGS leveled bench marks (T1), independent of both surveys | Moderate (39 marks at six sites, mostly San Juan and Mayagüez; contradicts the checkpoint split, see below) |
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
(`evidence/dem_sources/ngs_benchmarks_2026-12-03/benchmarks.json`) holds each query's
URL and sha256, and every mark with its NGS fields, DEM values and differences. The
requests carried Python's default User-Agent: with a project-named one the API
returned an HTML page instead of JSON (2026-12-03), and the receipt records that.

Medians in metres, NMAD in brackets:

| Sample | Marks | D24 - benchmark | 2018 - benchmark, as published | 2018 - benchmark, GEOID18 basis | D24 - 2018, GEOID18 basis |
|---|---|---|---|---|---|
| Ground level | 39 | -0.001 (0.142) | +0.067 (0.175) | +0.069 (0.182) | -0.069 (0.047) |
| Ground level, slope under 5 deg | 21 | -0.030 (0.096) | +0.063 (0.125) | +0.064 (0.113) | -0.081 (0.052) |
| Every usable mark, raised included | 69 | -0.087 (0.258) | +0.005 (0.259) | +0.008 (0.248) | -0.081 (0.061) |

Ground-level marks by site (medians, metres):

| Site | Marks | D24 - benchmark | 2018 - benchmark, GEOID18 basis | D24 - 2018 | Flat-ground D24 - 2018, one geoid (table above) |
|---|---|---|---|---|---|
| Urban San Juan | 16 | -0.054 | +0.037 | -0.055 | -0.064 |
| West coast (Mayagüez) | 11 | -0.031 | +0.064 | -0.096 | -0.108 |
| North karst belt (Hatillo / Camuy) | 4 | +0.162 | +0.152 | -0.072 | -0.009 |
| East-central (Cayey) | 4 | +0.198 | +0.278 | -0.081 | -0.088 |
| North-east (Carolina) | 3 | +0.073 | +0.143 | -0.054 | -0.065 |
| Dry south coast (Guánica) | 1 | -0.039 | +0.069 | -0.108 | -0.107 |

Two marks in Cayey and one raised mark in Carolina have no 2018 value and are left
out of the paired rows.

- **D24 sits on the leveling.** Its median is -0.001 m at 39 ground-level marks and
  -0.030 m on flat ground. That agrees with its own checkpoints (-0.006 m) using
  heights it did not produce.
- **2018 sits about 7 cm above it:** +0.067 m as published, +0.069 m on a GEOID18 basis.
  The geoid change does not account for this. GEOID12B - GEOID18 at these marks has a
  median of 0.001 m (largest 0.089 m).
- **At the marks the surveys differ by what flat ground shows.** D24 - 2018 is
  -0.069 m (NMAD 0.047 m). The flat-ground site medians in the D24 section give
  -0.075 m, and the two sites with most marks agree site by site (San Juan -0.055 and
  -0.064 m, Mayagüez -0.096 and -0.108 m).
- **This contradicts the checkpoint split.** At the checkpoints 2018 read +0.029 m and
  D24 - 2018 was -0.034 m; at the bench marks the figures are +0.069 m and -0.069 m. The
  0.035 m gap in D24 - 2018 is about 2.7 times the combined sampling error of the two
  medians (about ±0.013 m, from NMADs of 0.067 m over 91 checkpoints and 0.047 m over
  39 marks), so it is unlikely to be noise. It more likely reflects where each sample
  lies. Only 5 of the 91 checkpoints are inside a site box; they are spread
  across the island. The bench marks sit at six sites, two thirds of them in San Juan
  and Mayagüez, where the area comparison also gives the larger differences. Read
  together: the 2018 offset against PRVD02 varies across the island, about 3 cm on
  average at the checkpoints and about 7 cm at these sites.
- **Raised marks are reported but not used.** A bare-earth DEM does not model a disk on
  a bridge pier or a wall. With them included, D24 reads -0.087 m and the spread almost
  doubles.
- **Geoid models: seven marks, no test.** Seven usable marks also have an
  NAD 83(2011) epoch 2010.00 ellipsoidal height, so the observed geoid height h - H can
  be compared with the models. It exceeds GEOID12B by a median of 0.122 m and GEOID18
  by 0.135 m, but three marks agree within 0.05 m and four differ by 0.12 to 0.38 m.
  Seven marks at two sites, with GNSS and leveling observed years apart, cannot tell a
  model error from mark motion.

Limits:

- The published heights come from the PRVD02 leveling adjustment. 38 of the 39
  ground-level marks were last recovered before Hurricane Maria, and a recovery reports
  the mark's condition, not a new height. Motion since the leveling shifts both
  surveys' difference from the mark; only motion between 2018 and 2024 shifts
  D24 - 2018.
- Guánica has one ground-level mark (DO1309, last recovered 2008). It reads -0.039 m
  in D24 and +0.069 m in 2018, within the spread elsewhere. One mark cannot test the
  2020 earthquakes there.
- A disk on a curb or on a monument top is sampled from a 1 m grid. A curb is a
  0.1-0.2 m step, and a monument may stand above the ground around it. This widens the
  spread (NMAD 0.14-0.18 m). It does not change D24 - 2018, because both surveys are
  sampled the same way.
- Mark positions are mostly NAD 83(1986), used as NAD 83(2011); the difference is under
  a metre.

## 2016 against 2018 on open ground

The 2016 Commonwealth lidar (TNM project `PR_PuertoRico_2015`, catalog
`usgs_3dep_opr_pr_puertorico_2015`) was flown, its vendor reports, in two campaigns,
2016-01-26 to 2016-05-15 and 2016-12-08 to 2017-03-16. Its point cloud also holds lines
flown in September and October 2015 (catalog note on `pr_commonwealth_lidar_2016`). Like
the 2018 lidar it is PRVD02 through GEOID12B, so the two are differenced directly. Hurricane Maria (2017-09-20) falls between
them. On flat ground that the storm should not have changed, the difference is the
offset between the surveys.

- Script: `scripts/compare_lidar_2016_2018.py`. `select` records each core's 2016 tiles
  in the tile config; `run` writes the receipt.
- Receipt: `evidence/dem_sources/lidar_2016_vs_2018_2026-12-03/`. The 72 2016 tiles
  (619 MB) were downloaded, hashed, used and deleted. The 2018, D24 and WorldCover
  rasters were read as windows and are identified by ETag. Run on 2026-12-03.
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
| North karst belt (Hatillo / Camuy) | 539,324 | -0.088 (0.076) | -0.016 (0.072) | -0.072 (0.079) | 0.48 |
| Central cordillera (Cerro de Punta) | 458 | -0.034 (0.064) | -0.027 (0.081) | -0.010 (0.100) | 0.44 |
| El Yunque (Sierra de Luquillo) | 0 | | | | |
| Dry south coast (Guánica) | 530,159 | -0.282 (0.075) | -0.062 (0.067) | -0.229 (0.097) | 0.92 |
| Urban San Juan | 83,472 | -0.140 (0.080) | -0.102 (0.100) | -0.033 (0.128) | 0.39 |
| West coast (Mayagüez) | 43,529 | -0.053 (0.033) | -0.093 (0.018) | +0.038 (0.044) | 0.53 |
| East-central (Cayey) | 13,685 | +0.060 (0.097) | -0.084 (0.024) | +0.150 (0.086) | 0.69 |
| North-east (Carolina), registered D24 tile | 3,591 | -0.132 (0.075) | -0.057 (0.119) | -0.076 (0.146) | 3.59 |
| All open flat ground | 1,214,218 | -0.177 (0.147) | -0.044 (0.076) | -0.135 (0.137) | 0.68 |

El Yunque has no open flat ground, and Cerro de Punta and Carolina have too little for a
site value. Hatillo and Guánica hold 88% of the pooled pixels, so the pooled row is not
an island-wide offset.

Flat tree cover and flat built-up land (medians, metres):

| Site | Tree cover pixels | 2016 - 2018 | D24 - 2018 | Built-up pixels | 2016 - 2018 | D24 - 2018 |
|---|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 44,990 | -0.085 | -0.015 | 273,021 | -0.020 | -0.013 |
| Central cordillera (Cerro de Punta) | 7,379 | -0.007 | -0.036 | 64 | +2.455 | +2.421 |
| El Yunque (Sierra de Luquillo) | 821 | -0.032 | -0.085 | 0 | | |
| Dry south coast (Guánica) | 158,464 | -0.259 | -0.061 | 475,889 | -0.268 | -0.081 |
| Urban San Juan | 102,246 | -0.136 | -0.085 | 1,659,793 | -0.165 | -0.064 |
| West coast (Mayagüez) | 83,589 | -0.066 | -0.098 | 550,019 | -0.076 | -0.102 |
| East-central (Cayey) | 7,280 | -0.025 | -0.116 | 117,220 | +0.060 | -0.102 |
| North-east (Carolina), registered D24 tile | 144,525 | -0.400 | -0.878 | 80,482 | -0.125 | -0.075 |
| All sites | 549,294 | -0.180 | -0.089 | 3,156,488 | -0.137 | -0.076 |

By 2016 tile, on open and built-up flat ground. The table gives the range of the tile
medians over tiles with at least 1 ha of such ground. Tree cover is left out because
ground classification under canopy differs between the surveys. The last column is the
median, over tiles with at least 0.2 ha of each class, of built-up minus open inside the
same tile.

| Site | 2016 tiles counted | 2016 - 2018 | D24 - 2018 | 2016 - D24 | Built-up - open inside tiles (tiles) |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 6 of 12 | -0.112 to -0.006 | -0.034 to +0.013 | -0.092 to -0.008 | +0.018 (6) |
| Dry south coast (Guánica) | 5 of 9 | -0.336 to -0.255 | -0.089 to -0.030 | -0.296 to -0.189 | +0.008 (3) |
| Urban San Juan | 8 of 9 | -0.403 to -0.071 | -0.139 to -0.023 | -0.302 to +0.033 | +0.004 (5) |
| West coast (Mayagüez) | 7 of 9 | -0.108 to -0.054 | -0.110 to -0.091 | -0.004 to +0.055 | -0.003 (5) |
| East-central (Cayey) | 2 of 6 | +0.002 to +0.071 | -0.111 to -0.100 | +0.107 to +0.168 | -0.032 (2) |
| North-east (Carolina), registered D24 tile | 1 of 9 | -0.124 | -0.075 | -0.050 | |

Over all 29 counted tiles, the tile medians have a standard deviation of 0.108 m for
2016 - 2018 (NMAD 0.076 m), 0.039 m for D24 - 2018 (NMAD 0.042 m) and 0.112 m for
2016 - D24 (NMAD 0.123 m).

Checkpoints within 15 km of each site centre (medians, metres; checkpoint heights on a
GEOID18 basis):

| Site | Checkpoints | 2016 - 2018 at them | 2016 - checkpoint | 2018 - checkpoint | 2016 - 2018, open flat core |
|---|---|---|---|---|---|
| North karst belt (Hatillo / Camuy) | 3 | -0.023 | -0.086 | -0.063 | -0.088 |
| Central cordillera (Cerro de Punta) | 6 | -0.046 | -0.037 | +0.068 | -0.034 |
| El Yunque (Sierra de Luquillo) | 8 | +0.002 | -0.020 | +0.032 | |
| Dry south coast (Guánica) | 5 | -0.119 | +0.020 | +0.139 | -0.282 |
| Urban San Juan | 5 | -0.062 | -0.048 | +0.014 | -0.140 |
| West coast (Mayagüez) | 5 | -0.087 | -0.041 | +0.070 | -0.053 |
| East-central (Cayey) | 4 | -0.013 | +0.111 | +0.105 | +0.060 |
| North-east (Carolina), registered D24 tile | 7 | -0.005 | -0.037 | +0.015 | -0.132 |

Over all 90 checkpoints with a 2016 value, 2016 - 2018 is -0.067 m (NMAD 0.092 m).
2016 reads -0.041 m against the checkpoints and 2018 reads +0.026 m (NMAD 0.090 and
0.095 m).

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
  0.039 m, against 0.108 and 0.112 m for the two pairs that include 2016. In San Juan,
  2016 - 2018 runs from -0.071 to -0.403 m between tiles, while D24 - 2018 stays within
  -0.023 to -0.139 m. The -0.403 m tile (19QHA39006750) reads -0.101 m in D24 - 2018.
  At Guánica the whole core is low: every counted tile reads -0.255 to -0.336 m.
- **2016 against PRVD02, through D24.** D24 sits on the NGS leveling (median -0.001 m
  at 39 ground-level marks; see [NGS benchmarks](#ngs-benchmarks)). So 2016 - D24
  measures 2016 against PRVD02. On open flat ground it runs from -0.229 m (Guánica) to
  +0.150 m (Cayey). 2018 reads above D24 at every site with open flat ground, by 0.016
  to 0.102 m. The direct route agrees at Guánica: 2016 - 2018 is -0.282 m, and 2018
  sits about 0.07 m above the bench marks, which leaves about -0.21 m.
- **The checkpoints do not show these departures.** Across the island, 2016 is as close
  to the checkpoint heights as 2018 (NMAD 0.090 against 0.095 m). That fits the 2016
  DEM's own reported accuracy, NVA RMSEz 9.4 cm at 127 checkpoints (DEM metadata, T1).
  Near the cores the checkpoints do not reproduce the core levels either. At the five
  near Guánica, 2016 - 2018 is -0.119 m, against -0.282 m in the core, and 2016 reads
  +0.020 m against them. The 2016 departures are local, a few kilometres across.
  Checkpoints are sparse (3 to 8 within 15 km of each site) and mostly miss them.
- **The vendor's example tile.** The 2018 project's differences report (T2, see the
  D24 section) gives about 35 cm of 2018-over-2016 ground on vegetated land at tile
  19QFA23503900. One of the 2016 tiles at the Mayagüez core carries that name. On its
  open and built-up flat ground (49,233 pixels), 2016 - 2018 is -0.100 m, D24 - 2018
  is -0.101 m and 2016 - D24 is -0.004 m. So 2016 and D24 agree, and 2018 sits 0.10 m
  above both. About 0.10 m of the report's 0.35 m is therefore 2018's level on stable
  ground. The rest is on vegetated ground, which this comparison does not split by
  tile.
- **Where the storm shows: Carolina's flat tree cover.** Tree cover is 80% of the
  Carolina core. On its 144,525 pixels of flat tree cover, 2018 reads 0.400 m above
  2016 and 0.878 m above D24 (NMAD 0.291 and 0.506 m), and 15.2% of 2016 - 2018 is
  beyond 0.5 m. 2018 reads highest, 2016 next and D24 lowest. This is the mechanism the
  2018 project reports: debris and regrowth kept in the ground class after Maria. The
  same core's built-up ground (-0.125 m; D24 - 2018 -0.075 m) behaves like the other
  sites. At the six other sites with open flat ground, flat tree cover reads within
  0.09 m of the open ground.

Confidence:

| Finding | Basis | Confidence |
|---|---|---|
| On flat ground, 2016 - 2018 is a level difference between the surveys, not land-cover change | Open, tree-covered and built-up ground agree at each site; inside tiles built-up and open differ by a median absolute 0.018 m over 21 tiles (T1 survey DEMs) | High (Carolina's tree cover excepted) |
| The level moves with location at the scale of the 1.5 km tiles, and the movement is 2016's | 29 tiles: tile-median standard deviation 0.108 and 0.112 m for the pairs with 2016, 0.039 m for D24 - 2018 | Moderate (tiles cluster at five sites; the 2016 flight blocks are not checked) |
| Against PRVD02, 2016 at these cores reads -0.23 to +0.15 m | 2016 - D24, with D24 on the NGS leveling (median -0.001 m at 39 marks) | Moderate (two steps; D24 post-dates the 2020 earthquakes) |
| Across the island, 2016 is as close to surveyed heights as 2018 | 90 D24 checkpoints: 2016 -0.041 m, 2018 +0.026 m, NMAD 0.090 and 0.095 m | Moderate (sparse checkpoints miss the core departures) |
| After Maria, 2018 ground sits high under flat tree cover | Carolina: 0.40 m over 2016 and 0.88 m over D24 on 144,525 pixels; not seen at six other sites | Moderate at Carolina; not supported elsewhere on flat ground |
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
- Which areas each 2016 campaign covered is not checked, so the tile-level departures
  are not yet tied to flight blocks.
- The checkpoints near each site are D24's own 2024 QA points, 3 to 8 per site.
- The 2016 DEM is warped from state plane. On slopes under 2 degrees, a half-pixel shift
  moves heights by under 2 cm.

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

## Caveats

- Surface models against bare earth: the DEM minus lidar difference is mostly canopy
  and buildings, not error in the ground.
- Epochs differ: 2000 (SRTM), 2006-2011 (AW3D30), 2011-2015 (COP30), 2016-2017 (2016
  lidar, compared only on flat ground), 2018-2019 (lidar), 2023-2025 (D24). The 2018 lidar was flown after Hurricane Maria stripped much of the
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

- The 2018 offset against PRVD02: about 3 cm at the checkpoints, about 7 cm at the
  bench marks. Map it over the island, using checkpoints and bench marks outside the
  eight site boxes.
- The 2016 survey against D24 on stable flat ground across the island, tile by tile,
  set against the 2016 campaigns' flight blocks: where its -0.23 to +0.15 m departures
  begin and end.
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
