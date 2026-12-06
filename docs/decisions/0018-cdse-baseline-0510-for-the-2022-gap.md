# 0018 CDSE baseline 05.10 for the 2022 gap
Status: Accepted 2026-12-06 by Jarrod, after the overlap result (pass) and the
gap run. Proposed 2026-12-04. Amends 0001. Acceptance includes the decision (b)
amendment. The staged CDSE rows still enter the output store only through
st-587f, after st-b6bf's decision files are committed.

## Context

Earth Search `sentinel-2-c1-l2a` ("c1") holds no usable item over the AOI from
2022-01-01 to 2022-11-30 except one 50JLL scene (spike S4 in LEARNINGS.md).
The change baselines, hypotheses H1 to H4 and the whole-history Spearman check
all start at 2022-12. The Copernicus Data Space Ecosystem (CDSE) serves ESA's
2024 reprocessing of those months at baseline 05.10. Product names carry
N0510, and the eodata keys sit under `s3://eodata/Sentinel-2/MSI/L2A_N0500/`.

The first draft of this ADR quoted figures from probes run on 2026-11-16 and
2026-11-17 over the Ramsar-only bbox (115.61389, -33.10388, 116.04035,
-31.70659): 216 items in 2022, 187 items on 186 acquisitions, a fill of 185,
and 80 c1 and 81 CDSE overlap items with their per-tile split. The approved
scope rule and `discover` use the AOI as `_load` computes it on
`config/pipeline.toml` (27 Ramsar plus 1404 DEA Waterbodies polygons, bbox
115.5095, -33.25992, 116.41971, -31.49306). The gap and overlap figures below
were re-measured on 2026-12-04 from STAC metadata only (CDSE
`https://stac.dataspace.copernicus.eu/v1` collection `sentinel-2-l2a` and Earth
Search `sentinel-2-c1-l2a`) with `wetland_change.sources.cdse.scope`,
`config/cdse-backfill.toml` and `config/cdse-overlap.toml`. The band-asset and
guard observations that follow were made on 2026-11-16 and 2026-11-17.

- Measured 2026-12-04: the CDSE STAC collection `sentinel-2-l2a` over the AOI
  bbox with cloud cover below 20 percent has 283 items on 282 acquisitions in
  2022, all N0510.
- Measured 2026-12-04: from 2022-01-01 to 2022-11-30 there are 245
  cloud-passing items on 244 acquisitions (sensing time, relative orbit, tile).
  Of these, 29 are outside every AOI polygon, 1 acquisition is held by c1 (S2A
  2022-03-22 T50JLL, c1 item `S2A_T50JLL_20220322T022405_L2A`) and 1 item is a
  superseded duplicate. CDSE lacks none that c1 holds. The admitted fill is 214
  items (50HLJ 25, 50HLK 33, 50HMJ 55, 50HMK 32, 50JLL 34, 50JML 35).
- Measured 2026-12-04: the fill is 185 items from relative orbit R060 (50HLJ 25,
  50HLK 33, 50HMJ 28, 50HMK 30, 50JLL 34, 50JML 35) and 29 from R017 (50HMJ 27,
  50HMK 2), so R017 is 29 of 214, 13.6 percent. Each R017 pass touches 1 to 32
  polygons, all DEA Waterbodies, and none touches a Ramsar polygon. `discover`
  admits the same kind of pass from c1 (24 of the 140 admitted c1 items from
  2023-01 to 2023-06 are R017). The R060 part of 185 equals the fill quoted in
  the first draft.
- Band assets (B03_10m, B04_10m, B08_10m, B11_20m, SCL_20m) are JP2 files, plus
  product metadata (`MTD_MSIL2A.xml`). There is no `raster:bands` array. Each
  band asset carries `raster:scale` 0.0001, `raster:offset` -0.1, nodata 0,
  `data_type`, `proj:code` EPSG:32750, `proj:transform`, `file:size` and
  `file:checksum` (a multihash with prefix 1620, read as sha3-256). The sampled
  XML gives PROCESSING_BASELINE 05.10, BOA_QUANTIFICATION_VALUE 10000 and
  BOA_ADD_OFFSET -1000 per band.
- Overlap, measured 2026-12-04: from 2022-12-01 to 2023-02-28 Earth Search c1
  holds 95 admitted items on 95 acquisitions, all baseline 05.09, with none
  rejected (R060 80, R017 15; 50HLJ 12, 50HLK 12, 50HMJ 27, 50HMK 15, 50JLL 14,
  50JML 15). CDSE holds 96 admitted items, all N0510 (R060 81, R017 15; 50HLJ
  12, 50HLK 12, 50HMJ 27, 50HMK 15, 50JLL 14, 50JML 16). All 95 c1 acquisitions
  have a CDSE counterpart and CDSE has one extra (50JML R060). The earlier 80
  and 81 equal the R060 counts. No product name is shared. The overlap test
  therefore compares two processing baselines of one acquisition and cannot
  require identical values.
- Every c1 guard refuses a CDSE item today: the `StacConfig` validator in
  `config.py`, `parse_item`, and `verify --run-id` re-parsing the ledger
  `source_item`.

Source CRS is EPSG:32750 (UTM zone 50S) and operation CRS is EPSG:32750.
Indices are unitless, areas are in hectares and wet gaps are in percentage
points.

## Decision-making

Jarrod gave two answers on 2026-11-17.

1. Stage now and merge later. The backfill is built, run and verified into
   local staging roots now. Rows enter the shared store only after st-b6bf's
   decision files are committed (its sample closes by 2026-12-31 at the
   latest). ADR numbers 0014 and 0015 are held by st-b6bf and st-dd0d.
2. A separate CDSE adapter, not a multi-source generalisation of `config`,
   `discover` and `parse_item`, and not synthetic c1 items. The generalisation
   was rejected because it changes code that st-b6bf's rows reuse and
   `config/pipeline.toml` during both samples. Synthetic c1 items were rejected
   because they would carry the collection id `sentinel-2-c1-l2a` for data
   that is not from it.

He then approved the design section by section on 2026-11-17
(`docs/plans/2026-11-17-cdse-2022-gap-design.md`). The O1 to O3 thresholds
below are proposals approved with the design. They are not measured. Acceptance
of this ADR needs Jarrod's approval after the overlap result.

Decision (b) is an amendment made during story planning on 2026-11-17. The
design, approved section by section, took scale and offset from
`MTD_MSIL2A.xml` because the asset fields had not been seen (design lines
36-39 and 107-111). The amendment is recorded in the design and carried by the
story. Jarrod's approval of it is part of accepting this ADR.

## Decision

(a) Scope rule. CDSE supplies an acquisition only if it was sensed from
2022-01-01T00:00:00Z to 2022-11-30T23:59:59Z, has cloud cover strictly below
`stac.cloud_cover_max` (20.0), has a footprint intersecting the AOI, has
baseline 05.xx, and Earth Search c1 holds no item with the same sensing time,
relative orbit and tile. The c1 holdings come from Earth Search STAC metadata,
never from the output store. Where one acquisition has several products, the
newest processing time wins and the others are logged rejections. Every
refused item is logged with a reason.

(b) Scaling. Scale, offset and nodata come from each band asset's
`raster:scale`, `raster:offset` and nodata, checked against `MTD_MSIL2A.xml` by
the unchanged `check_band_scaling`. An item is refused unless the scale equals
0.0001 and the offset equals -0.1, the values of the stored c1 history.

(c) Transfer and processing. Downloads go to a local cache and are verified
against `file:size` and `file:checksum`. The local files are read through the
unchanged `process_scene`. The ledger `collection` is recorded as
`sentinel-2-l2a`. The observation schema is unchanged.

(d) Amendment of ADR 0001. The CDSE backfill departs from two clauses of
ADR 0001, the collection clause (only `sentinel-2-c1-l2a`) and "Scale and
offset come from `raster:bands`"
(`docs/decisions/0001-sentinel-2-collection-1-only.md` lines 16-20), for the
CDSE backfill only. It applies to 2022-01 to 2022-11 acquisitions that c1
lacks. Nothing from it enters the output store before this ADR is accepted.

## Pre-registration

The rules are in LEARNINGS.md under 'Pre-registered rules (CDSE overlap,
2026-12-04)' and are not repeated here. In summary:

- The overlap gate runs the existing `backfill` (c1) and a new
  `backfill-cdse --keep-downloads` over 2022-12-01 to 2023-02-28, into separate
  local staging roots.
- O1: pooled water-call agreement over pixels clear in both sources, by
  `clear_mask(scl, green, nir, swir16)`, is at least 0.98.
- O2: the share of matched rows with |gap_pp| at most 5.0 is at least 0.95
  (the ADR 0006 clause).
- O3: the median absolute `ndvi_median` difference over matched rows is at most
  0.02.
- Reported, not decisions: per-layer and per-tile O1 to O3, SCL class 6
  agreement, `valid_fraction` differences, and one-sided rows.
- Gap-row checks, reported and not gating: the per-pass DEA Waterbodies wet
  fraction (within 10 pp and 3 days) and NDVI against DEA NBART, on the staged
  2022-01 to 2022-11 rows, calling the existing verify functions unchanged.
  `dea_wo_agreement` stays null, as for every backfill row (ADR 0009).
- Minimum-sample floor, checked before O1 to O3 (LEARNINGS.md amendment of
  2026-12-04): with fewer than 30 matched rows, or fewer than 10 distinct
  matched acquisitions among them, the overlap is inconclusive. Nothing
  merges, this ADR records the counts and the inconclusive result and stays
  Proposed, O1 to O3 are reported for context only, and whether to rerun is
  Jarrod's decision. At or above the floor the next item applies unchanged.
- If O1 to O3 all hold, the overlap passes and this ADR may go to Jarrod for
  acceptance. If any fails, nothing merges and this ADR records the rejection.
  A rule that cannot be computed does not hold, so it fails.

The comparison script and its tests are committed before the decision run.

Merge steps, after st-b6bf's decision files are committed:

1. Append a dated LEARNINGS.md section that pre-registers the re-test of H1 to
   H4 on the extended history, leaves the recorded results untouched, and
   states the `spearman_min` recalibration by ADR 0007's rule: the floor to
   0.01 of the lowest per-lake rho minus 0.02.
2. Compute the recalibrated threshold read-only over the store plus the staged
   rows.
3. Copy the staged CDSE observations, ledger part and run manifest into the
   store unchanged and compare checksums.
4. Run `compact-ledger`, `score --start 2022-01-01 --end <today>` and
   `build-catalogue`.
5. Commit the `spearman_min` update in the same window, before the next
   scheduled run at 10:17 UTC. If st-dd0d's sample is still open, its rule
   lists that commit, which the rule allows.

Open for Jarrod before the decision run, and not part of the rules unless he
approves them in a dated LEARNINGS.md amendment committed before that run:

1. Minimum-sample floors, for example at least 30 matched rows from at least 10
   matched acquisitions, below which the overlap would be inconclusive rather
   than pass or fail.
2. Counting clear pixels with the observation mask
   `clear_mask(scl, *CLEAR_BANDS)`, which adds red, instead of the DEA WO
   check's mask, so the O1 and O2 counts share one clear set with
   `valid_fraction` and `ndvi_median`.

Answered 2026-12-04: Jarrod replied "approve recommended" to the
orchestrator's recommendation on both items. Item 1 is adopted with the
example values, at least 30 matched rows from at least 10 matched
acquisitions, by the dated LEARNINGS.md amendment 'Amendment (2026-12-04):
minimum-sample floor' at the end of the overlap pre-registration section,
committed before the decision run. Item 2 is declined: O1 and O2 keep counting
clear pixels with `clear_mask(scl, green, nir, swir16)`, as committed.

## Rejected alternatives

- Windowed `/vsis3/` reads. A 1024-pixel 10 m band window took about 29 s and
  an SCL window 3.9 s. Downloading the five band files of a scene (412 MB)
  took about 31 s at about 14 MB/s, after which a local window reads in 0.1 to
  0.2 s.
- The Sentinel Hub Process API. No probe was run against it. It returns
  processed rasters per request, not the product files that Decision (c)
  downloads, verifies against `file:checksum` and reads through
  `process_scene`.
- The Sentinel Hub OAuth client. Downloads return HTTP 401, DAT-ZIP-609 'Token
  audience not allowed'. The eodata S3 key pair works.
- A multi-source generalisation of `config`, `discover` and `parse_item`. See
  Decision-making.
- Synthetic c1 items. See Decision-making.

## Evidence

The gap and overlap counts under Context were re-measured on 2026-12-04 by an
uncommitted probe script that calls the scope module over the AOI as `discover`
computes it. The band-asset and guard observations under Context and the probe
timings under Rejected alternatives were measured on 2026-11-16 and 2026-11-17
by uncommitted scratch probes. One CDSE product
(`S2A_MSIL2A_20221127T021341_N0510_R060_T50JML_20240803T071855`) was read as
1024-pixel windows for the timing figures.

Until the decision run, no c1 against CDSE value had been computed and no
05.09 against 05.10 difference had been measured in this project.

Overlap result, decision run of 2026-12-05. The report is
`docs/research/2026-12-05-cdse-overlap.md`, with the figures in
`docs/research/2026-12-05-cdse-overlap.csv` and
`docs/research/2026-12-05-cdse-overlap.json`. The run used the script
`docs/research/2026-12-04-cdse-overlap.py` at sha256
`2bcbf24474dd4e62165b253e16d22e7041f86c80ba7a6f9b688a12eef3e3e450` and code
commit `834f75b2e73f4266cdfc873a979723f48691fc82`. Floor: 11700 matched rows
against 30 and 95 matched acquisitions against 10, so the floor is met. O1 is
0.9915 against at least 0.98 and holds. O2 is 0.9714 against at least 0.95 and
holds. O3 is 0.0023 against at most 0.02 and holds. The decision is pass. The
status stays Proposed and acceptance is Jarrod's call. The ADR goes to Jarrod
for acceptance and nothing merges before he accepts it.

Gap run, 2026-12-05. The report is `docs/research/2026-12-05-cdse-gap-run.md`
and the gap-check outputs are
`docs/research/2026-12-05-cdse-gap-checks-waterbodies.csv`,
`docs/research/2026-12-05-cdse-gap-checks-ndvi.csv` and
`docs/research/2026-12-05-cdse-gap-checks.json`. One backfill run, run id
`20261205T085838Z`, admitted 214 acquisitions, of which 214 succeeded and 0
failed (succeeded plus failed equals admitted), and rejected 328. The run
downloaded 79450128427 bytes and deleted each product after it was processed.
The waterbodies check compared 61 rows, 47 within tolerance and 14 outside,
and skipped 61468. Of the skipped rows, 61381 are skipped because the polygon
is not one of the four lakes in the script's `LAKES` list. The NDVI check
compared 26972 rows, 14554 within tolerance and 12418 outside, and skipped
35923. The values are reported without a decision. The status stays Proposed.
No quota error occurred: the backfill and gap-check logs contain no `429`,
`SlowDown` or `quota` line.

## Limits

- The thresholds O1 to O3 are unmeasured proposals. Note 2026-12-05: the
  decision run measured O1 to O3 against them (see Evidence); the thresholds
  were not changed.
- The overlap run keeps the 96 CDSE overlap downloads on local disk until the
  report is committed: about 40 GB (96 x 412 MB = 39,552 MB).
- If 05.10 changed the SCL cloud mask materially, O1 can fail on clear-mask
  differences alone. The reported `valid_fraction` differences show whether it
  did.
- The overlap compares two baselines of one acquisition, not identical values.
- The overlap window covers December to February and the gap covers January
  to November. The overlap test says nothing direct about March to November,
  and the gap-row checks against DEA Waterbodies and DEA NBART are the only
  check of those months.
- Rows from 2022-01 to 2022-11 shift every later change baseline, the H1 to H4
  results and the Spearman series, so the merge records new results in a new
  section.
- The merge date depends on st-b6bf's sample close.
- Transfer, at the measured rate of about 412 MB and 31 s per scene, is the 214
  gap scenes plus the 96 CDSE overlap scenes that `backfill-cdse
  --keep-downloads` downloads: 310 scenes, about 128 GB and about 2.7 hours
  sequentially (310 x 412 MB = 127,720 MB; 310 x 31 s = 9,610 s). This replaces
  the earlier 110 GB and 2.5 hours for 185 and 80 scenes. CDSE S3 quotas are to
  be checked before the full run.
- The counts under Context are dated 2026-12-04. CDSE or Earth Search may add
  or change items, so the run recounts.
- Access depends on an eodata key pair in 1Password valid to 2027-11-01. It is
  never printed or stored.
- Gap rows are verified only against DEA Waterbodies and DEA NBART, with
  `dea_wo_agreement` null.

## Consequences

While Proposed: the scheduled pipeline, `config/pipeline.toml`, the verify code
and the output store are unchanged. The CDSE rows live only in local staging
roots. The README, `data/SOURCES.md` and the catalogue provider credit change
in later stories.

If accepted: the 2022 gap is filled by the merge steps above and the README
limitation is rewritten.

If rejected: the README limitation stands and this ADR records the overlap
numbers.
