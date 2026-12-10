# How reliable is the Tube? A live tracker and 16 years of TfL delay data

**Live dashboard: https://vignes786.github.io/tfl-tube-reliability/** (refreshes every 15 minutes)

**Passengers lost 52.3 million hours to Tube delays in 2003/04. By 2012/13 that had roughly halved, and it then stayed stuck at 23 to 26 million hours a year until TfL stopped publishing the figure. Train and signal failures fell by 57% and 68%, but strikes cost 2.7 times as many hours as before. The Central line alone accounts for 22% of all lost time, and the Circle and Hammersmith & City lines lose the most per train-kilometre run, nearly twice the network average.**

The project has two parts:

1. **A live tracker.** A GitHub Actions job calls the TfL Unified API every 15 minutes, stores a snapshot of every line's status, works out how much of each line's service time was disrupted and why, and redeploys the dashboard. It started collecting on 10 December 2026.
2. **A historical analysis** of TfL's own performance almanac: lost customer hours by line and by cause for every four-week period from April 2003 to March 2019, checked against TfL's second published workbook and against figures quoted in public.

![Lost customer hours per year](reports/figures/01_network_lch_trend.png)

## Why I built it

Everyone in London has an opinion about which line is the worst. I wanted to answer it with data, and two things made that harder than it sounds:

- TfL's best measure of disruption, **lost customer hours** (the extra time passengers spend travelling because of any delay of two minutes or more), was last published for 2019/20. TfL changed the method in 2019 and Covid broke the passenger model it relies on.
- The live API only tells you what is happening right now. Nobody keeps the history for you.

So the historical part answers "which lines lose the most time, and what causes it" up to 2019, and the live tracker starts building a record from today.

## Data

| Source | What it gives | Licence |
|---|---|---|
| [TfL Unified API](https://api.tfl.gov.uk/), `/Line/Mode/tube/Status` | Current status of all 11 lines: severity, reason text, planned or unplanned | Powered by TfL Open Data |
| [LU Performance Data Almanac](https://data.london.gov.uk/dataset/london-underground-performance-reports) (London Datastore) | Lost customer hours by line and by 22 cause codes, train-km run and scheduled, excess journey time, for every 4-week period 2003/04 to 2019/20 P1 | OGL v2.0 |
| [TfL tube performance key trends](https://data.london.gov.uk/dataset/london-underground-performance-reports) (same page) | Network totals per period to March 2020, used as a cross-check | OGL v2.0 |

Contains TfL data. This project is not affiliated with or endorsed by TfL.

## Approach

**Historical analysis** (`scripts/extract_history.py`, `analyse_history.py`)

1. The almanac is a 57-sheet workbook laid out for printing, with one block of rows per financial year stacked down each sheet. The extractor finds each block, reads it into one tidy table (59,283 rows: metric, line, cause, year, period, value) and drops what is not real data: text notes, empty future periods and 2019/20, which is on a different method.
2. Lines are compared on two measures: total lost hours, and lost hours **per 1,000 train-kilometres run**. Big, busy lines naturally lose more in total, so the second measure is fairer. Circle and Hammersmith & City are reported together by TfL.
3. TfL's 22 cause codes are grouped into 11 causes a passenger would recognise (for example "Fleet" becomes "Train faults").
4. The first five years of data (2003/04 to 2007/08) are compared with the last five (2014/15 to 2018/19).

**Live tracker** (`scripts/collect_status.py`, `analyse_status.py`, `.github/workflows/collect-and-publish.yml`)

1. Every 15 minutes: fetch the status of all 11 lines, check none are missing, and append one row per line status to a monthly CSV on the `data` branch (so ~100 automated commits a day stay out of the main history).
2. Each snapshot counts for the time until the next one, capped at 20 minutes so a missed run is not stretched over hours. Overnight "Service Closed" time is removed.
3. A line's state is its worst current status. Delays and suspensions that TfL tags as planned work count as planned closures, not unplanned disruption.
4. The cause is read from TfL's reason text. Where a message gives a root cause ("due to a shortage of trains caused by leaf fall"), the root cause wins.
5. A run of consecutive disrupted snapshots on one line is one incident.

**Checking the numbers** (`scripts/verify_history.py`, results in [`reports/verification.md`](reports/verification.md))

Every headline figure is recomputed a second way, in SQL with DuckDB, and the source is reconciled against itself and against other publications. Highlights:

- The ten lines add up to the network total in all 208 periods, and the 22 cause codes add up to their totals in all 2,288 line-periods.
- My yearly averages match the summary table TfL printed at the top of the same sheet to the last decimal.
- TfL's second workbook matches the almanac exactly for 2003/04 to 2015/16. From 2016/17 it is 16 to 37% higher. Its notes say TfL changed the method in 2019 and planned to restate past years, and the almanac's 2017/18 total (23,939,663 hours) is the figure that was reported in the press at the time, so I use the almanac and say so.
- The checks run in CI: on every push the workflow re-downloads the raw workbooks, rebuilds the figures and fails if they differ from the published ones.

## Results

### 1. Delays halved, then stalled

Lost customer hours fell from 52.3 million in 2003/04 to 22.9 million in 2012/13 and then stayed between 23 and 26 million a year to 2018/19. The spike in 2005/06 (62.8 million) is the July 2005 bombings: period 4 of that year lost 13.2 million hours, 5.7 times a typical period, 79% of it coded as safety and security.

### 2. Which line is worst depends on how you measure it

![Lines ranked](reports/figures/02_lines_ranked.png)

| Line (2014/15 to 2018/19) | Lost hours a year | Share of all lost hours | Per 1,000 train-km |
|---|---:|---:|---:|
| Central | 5.45m | 21.8% | 420 |
| Piccadilly | 4.19m | 16.8% | 350 |
| Jubilee | 3.68m | 14.7% | 345 |
| District | 2.86m | 11.4% | 293 |
| Circle + Hammersmith & City | 2.29m | 9.2% | **580** |
| Northern | 2.22m | 8.9% | 152 |
| Victoria | 1.92m | 7.7% | 263 |
| Metropolitan | 1.14m | 4.6% | 146 |
| Bakerloo | 1.14m | 4.6% | 310 |
| Waterloo & City | 0.14m | 0.5% | 386 |
| **Network** | **25.0m** | | **301** |

The **Central line** costs passengers the most time in total. Per train-kilometre the **Circle and Hammersmith & City** lines are worst, at 580 lost hours per 1,000 km against a network average of 301, and they also ran the lowest share of their scheduled service (93.9%). The **Northern** and **Metropolitan** lines did best on that measure.

### 3. The railway got more reliable; people and strikes did not

![Causes then and now](reports/figures/03_causes_then_and_now.png)

Comparing the first five years with the last five, average lost hours a year from:

- **Train faults** fell 57% (12.1m to 5.2m), **signals** 68% (9.5m to 3.1m) and **track and infrastructure** 78% (6.8m to 1.5m). Train-fault hours fell most on the Circle and Hammersmith & City (86%), which got new trains in 2012 to 2014, and on the Victoria and Northern (both 79%).
- **Strikes** went the other way: 1.2m to 3.3m hours a year, up 2.7 times, and now 13% of all lost time.
- **Passengers and the public** (customer illness, people on the track, crowding) fell only 15% and is now the second-biggest cause.

Line by line, the causes are very different. Train-fault hours barely moved on the Piccadilly (down 7%) and fell only 30% on the Central line (2.5m to 1.8m a year). Central line train faults, at 1.8m hours a year, are now the largest single line-and-cause combination on the network and a third of that line's lost time. On the Circle and Hammersmith & City, staff absence or shortage is 35% of lost time. On the Victoria and Northern lines, passenger-related incidents are about a third.

### 4. What happened next

TfL's network-only figures for 2019/20 (periods 1 to 12, before Covid) show 41.1m lost hours against 28.5m for the same periods of 2018/19, up 44%. That comparison mixes in the 2019 method change, so I don't lean on it. A measure the change cannot touch points the same way: the share of scheduled train-kilometres actually run fell from 96.8% to 95.7%.

## Recommendation

If I were advising TfL's performance team on where the next pound of reliability money goes: the asset-renewal story has largely worked (signals and track hours are down by two thirds or more), so the remaining big levers are **the Central and Piccadilly fleets**, where train faults have hardly improved (Central line train faults are the single largest source of lost hours on the network), and **staff availability on the Circle and Hammersmith & City and the Piccadilly**. Strikes are the fastest-growing cause and are outside what engineering can fix.

## Repository layout

```
scripts/collect_status.py     one API snapshot -> data/status/YYYY-MM.csv (runs every 15 min)
scripts/analyse_status.py     snapshots -> time-weighted metrics, incidents -> docs/data/live.json
scripts/extract_history.py    TfL almanac workbook -> data/history/almanac_long.csv (tidy)
scripts/analyse_history.py    lost customer hours by line, cause, year -> docs/data/history.json
scripts/verify_history.py     reconciliation + SQL (DuckDB) recompute -> reports/verification.md
scripts/make_figures.py       README charts -> reports/figures/
docs/                         the dashboard (GitHub Pages), plain HTML/JS/SVG, no framework
tests/                        28 tests, including a real API response saved on 10 Dec 2026
.github/workflows/            collect every 15 min, test + verify on push, deploy to Pages
```

The live snapshots are on the [`data` branch](../../tree/data).

## How to run

```bash
pip install -r requirements-dev.txt
python scripts/extract_history.py --download      # ~2 MB of TfL workbooks into data/raw/
python scripts/analyse_history.py
python scripts/verify_history.py                  # exits 1 if any check fails
python scripts/make_figures.py
python scripts/collect_status.py                  # one live snapshot
python scripts/analyse_status.py                  # metrics for the dashboard
python -m pytest -q tests
python -m http.server -d docs                     # dashboard at http://localhost:8000
```

An API key is optional. If you set a free key from the [TfL API portal](https://api-portal.tfl.gov.uk/) as the repository secret `TFL_APP_KEY`, the collector sends it.

## Limitations

- **Lost customer hours stop in 2019.** TfL changed the method in 2019 and stopped publishing after Covid, so the history cannot say whether things got better or worse since. The live tracker measures something simpler.
- **The live status is TfL's label, not a measured delay.** "Minor delays" covers a lot of ground, and two lines with the same label can be in very different states.
- **GitHub's scheduler is not exact.** Runs can be late or skipped at busy times. The dashboard shows coverage, and the 20-minute cap keeps a missed run from being over-counted. GitHub also pauses scheduled workflows in a public repository after 60 days with no commits.
- **Causes in the live data come from free text.** Some messages give no reason, and the keyword rules will miss unusual wording. The rules are tested on real TfL messages.
- **Per train-km is a rough normaliser.** Lost hours depend on how many people are on the train, and the almanac has no passenger numbers by line (the column exists but is empty). Excess journey time, which is per passenger, is included in the data for anyone who wants to take that further.
- **A 2% gap** between the almanac's line sheet and its cause sheets in 2017/18 and 2018/19 is unexplained. It does not change any ranking.
