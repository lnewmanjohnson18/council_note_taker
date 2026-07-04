# Discovery: building the universe of councils to collect

Research notes (2026-07) on how to get an exhaustive list of US civil entities
— cities, counties, townships, special districts, school boards — that might
publish meeting recordings, for the planned automated meeting finder. Two
distinct problems, best treated as two layers:

1. **The universe** — every governing body that *exists* (a static-ish master list).
2. **The recordings layer** — which of them *publish video/transcripts*, and where
   (per-platform probing against the universe).

## Layer 1: the universe of entities

### Census Bureau 2022 Government Units Listing — the backbone (verified)

The Census of Governments enumerates **every** state and local government in
the US — 90,887 units in 2022. The public-use "Government Units Listing" is a
single free download, no license or API key:

- Landing page: https://www.census.gov/programs-surveys/gus/data/orgpublicusefiles.html
- Direct file: https://www2.census.gov/programs-surveys/gus/datasets/2022/govt_units_2022.ZIP
  (one .xlsx + documentation PDF)

Verified contents (we downloaded and inspected it):

| sheet            | rows   | breakdown                                             |
|------------------|--------|-------------------------------------------------------|
| General Purpose  | 38,736 | 3,031 counties · 19,491 municipalities · 16,214 townships |
| Special District | 39,555 | housing authorities, water districts, transit, etc.   |
| School District  | 12,546 | independent school districts                          |
| DEP School Dist  | 1,313  | dependent school districts                            |

Columns include `UNIT_NAME`, `UNIT_TYPE`, `STATE`, `FIPS_STATE/COUNTY/PLACE`,
`COUNTY_AREA_NAME`, `POPULATION` (general purpose), `ENROLLMENT` (schools),
`IS_ACTIVE`, and — crucially for discovery — `WEB_ADDRESS` (16,176 of the
38,736 general-purpose units, ~42%, have one). `CENSUS_ID_PID6` is a stable
unit identifier we can key on.

Caveats: refreshed only with each five-yearly census (next: 2027); web
addresses are self-reported and partly stale; names are ALL-CAPS legal names
("COUNTY OF AUTAUGA", "CITY OF CHAMPAIGN") that need normalizing to our
`council_name` convention.

### Supplements / cross-references

- **Census TIGER + Gazetteer files** — geometry, GEOIDs, and current ACS
  population for places and county subdivisions; joinable on FIPS codes.
- **OCD Division IDs** (https://github.com/opencivicdata/ocd-division-ids) —
  the civic-tech-standard stable identifiers
  (`ocd-division/country:us/state:il/place:champaign`), CSVs per state.
  Worth storing alongside FIPS if we ever exchange data with other civic tools.
- **USGS GNIS** "Civil" feature class — another all-entities list; mostly
  redundant with the above.
- **Wikidata/Wikipedia** — per-state municipality lists, sometimes with
  official website and YouTube channel claims; patchy, best as enrichment.

## Layer 2: who actually publishes recordings

There is no national index of council recordings — coverage comes from
enumerating the handful of dominant platforms, plus YouTube:

- **Cablecast** (already supported by our ETL) — community-TV sites at
  `<org>.cablecast.tv` or custom domains. Hosts can be enumerated from
  Certificate Transparency logs (e.g. query crt.sh for `%.cablecast.tv`) and
  web search; each host is then explorable with our existing gallery-discovery
  code.
- **Granicus / Legistar** — the biggest player for large cities ("70% of the
  largest cities and counties"). Legistar has a free JSON API per client
  (`https://webapi.legistar.com/v1/{client}/events`), but **no public client
  directory** — client slugs must be guessed from municipality names and
  probed (a 200 vs 404 on the events endpoint is a cheap test). Video lives at
  `<client>.granicus.com`.
- **CivicPlus / CivicClerk** — thousands of small-to-mid municipalities. Big
  Local News's civic-scraper project maintains a curated site list
  (`docs/civicplus_sites.csv` in https://github.com/biglocalnews/civic-scraper)
  and scrapers for CivicPlus, Legistar, Granicus, and PrimeGov — both a data
  source and prior art worth studying.
- **YouTube** — very common for small towns (our Fort Worth and Arlington
  samples came from YouTube). The YouTube Data API can search channels for
  `"<unit name>" city council`; validating the channel against the unit's
  `WEB_ADDRESS` domain limits false positives.
- **Others to probe**: Swagit (`<city>.swagit.com`, now Granicus), IQM2/Accela,
  PrimeGov, Viebit, and independent PEG stations.
- **Council Data Project** (https://councildataproject.org/) — open-source
  civic-transcript infrastructure with ~17 city deployments; small coverage
  but ready-made transcripts and a model worth borrowing from.

## Suggested shape for the meeting finder

1. Ingest the Government Units Listing into a `government_units` (or
   `municipalities`) table keyed by `CENSUS_ID_PID6` — name (normalized),
   type, state, FIPS, population, web address. Start with general-purpose
   units; special/school districts can wait.
2. Add a `sources` table: unit id → platform (`cablecast` | `legistar` |
   `youtube` | ...) → endpoint, discovered/verified timestamps.
3. Discovery workers per platform fill `sources`: CT-log enumeration for
   Cablecast, slug probing for Legistar, channel search for YouTube, the
   civic-scraper CSV for CivicPlus.
4. Prioritize by population and by the `council_requests` queue the frontend
   now feeds; the extractor then walks `sources` per unit, reusing the
   existing per-source subpackage pattern.
