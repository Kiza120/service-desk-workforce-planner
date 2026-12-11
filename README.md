# Service Desk Workforce Planner

**v0.9 · portfolio release candidate**

**Where can I move coverage without making another half-hour worse?** Compare a fixed service-desk roster with plans that add or move staff. See the donor interval, weekly workload and incremental labour cost before interpreting the result.

The inputs, rates and outcomes are synthetic. This AI-assisted portfolio project supports scenario analysis, not staffing forecasts, payroll decisions or individual SLA predictions.

![Actual application screenshot: the desktop comparison with baseline and four plans, including paid hours, backlog and costs](comparison-desktop.png)

## Architecture at a glance

![Local data flow from paired CSVs through validation, separate Python and JavaScript engines, and local downloads, with independent parity tests](architecture.svg)

The app and CLI read the same schema; neither needs a live ticketing system. Use the browser for interactive comparisons and the Python CLI for reproducible reports. The browser version also shows the full weekly backlog path and its exact values in an accessible table.

## Start with the offline application

1. Download and open [Workforce_Planner_v0.9.html](Workforce_Planner_v0.9.html) in a browser. The four built-in plans include a Monday addition, a Monday move, a late Friday addition and coverage additions on two days.
2. Select a comparison end date. Change any plan, add several coverage edits, and select **Update comparison**. Inspect the edited slots as well as overall costs and backlog. Plans with hard edit errors show reasons instead of a projection.
3. Select **Apply adverse assumptions** to compare rising demand and handle time with less available productive time. The table also runs one-factor changes relative to the applied settings.
4. Save the **JSON report** to keep inputs, the applied assumptions and edits, interval-level results, sensitivity results and limitations. The report can contain private data if you used a private input file; it isn't an anonymized report.

The standalone file works offline. Imports are processed in browser memory without uploads, transmission or persistence. Reloading clears the current session. Alternatively open `docs/index.html` with its neighboring files. There is no hosted copy.

## Paired data files

| Local CSV | Exact header |
| --- | --- |
| Workload template in the source ZIP | `slot,arrivals,handle_minutes` |
| Staffing template in the source ZIP | `slot,analysts,minimum` (the `minimum` column is optional and its values may be blank) |

Use UTF-8 comma-separated CSV and local Budapest timestamps such as `2026-03-02T10:00`. Inputs must list the same slots in increasing order without duplicates and contain every half-hour from 09:00 through 16:30 for every represented weekday; gaps between modeled weekdays are rejected. Weekends are closed. Each input is limited to 1 MiB and 320 rows (20 weekdays). Distinguish an observed zero workload from a missing row: the latter is invalid. The calendar deliberately does not infer holiday closures, Sunday work, shifts outside 09:00–17:00, or daylight-saving changes in shift policy.

## Run or modify the Python model

Download the full source ZIP from [Releases](../../releases); it contains the source tree, both engines, test suites, CSV templates and synthetic fixtures.

Python 3.10+; core functionality uses only the standard library. Run from the extracted project directory, with a new or empty output folder each time:

```bash
python workforce.py demo --out demo-output
python workforce.py run --workload examples/workload.csv --staffing examples/staffing.csv --plans examples/plans.json --out custom-output
python workforce.py run --workload examples/workload.csv --staffing examples/staffing.csv --plans examples/plans.json --horizon 2026-03-02 --out monday-output
python workforce.py run --help
```

The sample plan definitions in `examples/plans.json` in the source ZIP show the JSON format. A plan combines `add` edits (target slot, whole headcount, optional pay multiplier) and `move` edits (distinct source and target slots on the same day, whole headcount). Plan IDs are unique. The CLI accepts up to 30 plans and 64 edits per plan; the browser editor is capped at eight plans and 16 edits per plan to keep the comparison usable. The CLI's `summary.json` contains settings, diagnostics, comparisons and five stress cases. The interval CSVs include the baseline and plans that could be simulated, including those with flagged existing shortfalls. Invalid edits have diagnostics but no plan export.

## Architecture and formulas

**Inputs → validated calendar join → atomic edit validation → workload projection → financial/horizon comparison → sensitivity → local report.**

- **Inputs and workload.** Demand volume × average handling minutes gives incoming workload. Demand and handling-time multipliers scale that product. Multipliers create fractional modeled workload, not fractional observed tickets; the input arrival count stays unchanged when summarized.
- **Usable capacity.** Scheduled analysts × 30 min × (1 − shrinkage) × occupancy. Shrinkage is the paid share unavailable to handle tickets; occupancy is applied to the remainder. These are assumptions, not productivity benchmarks. Each interval's workload is available to the fluid model within that interval; this is not a discrete queue.
- **Backlog conservation.** Served = min(opening backlog + incoming workload, usable capacity). Ending backlog = opening + incoming − served. The ending balance becomes the next interval's opening balance, including across closed hours and weekends. No demand or processing is assumed outside the listed windows. Unused capacity cannot be banked. Work minutes are neither waiting minutes nor ticket counts.
- **Staffing validity.** No interval may appear in more than one edit in a plan, including as donor vs target. Combine repeated additions to one slot into a single edit. Moves conserve total paid minutes and must leave the donor at or above the largest applicable floor (global, per-slot and donor-specific). Negative staffing, invalid targets, conflicts and floor-breaking edits reject the entire plan before simulation. Plans with unchanged shortfalls are still shown as **below minimum** for diagnosis but are excluded from dominance; they are not feasible alternatives.
- **Costs and capacity.** Direct labour = total paid analyst-hours × loaded hourly rate, plus any premium above 1× on the additional paid hours only. Per-add premiums can override the shared multiplier. Productive capacity is measured separately from paid hours and workload actually processed. Incremental cost per extra processed workload minute is displayed only if the plan processes more through the selected horizon. A plan that finishes sooner without processing more by the chosen end can still have a real modeled timing benefit; the cost ratio is undefined, not zero. The dashboard uses HUF; the CLI currency option is a reporting label, not a conversion.
- **Comparison horizon and dominance.** Changing the date includes intervals from the start through that date. All edits are validated against the full roster, but edits after the selected horizon contribute no cost or outcome to that comparison. Only feasible alternatives enter dominance: one plan is dominated if an alternative has no higher cost, peak backlog or ending backlog and is strictly better on at least one of those. It does not rank alternatives on service levels, individual queue priorities or factors not in those three dimensions.
- **Sensitivity.** The five tests raise demand 20%, raise mean handling time 10%, lower occupancy 10 percentage points, raise shrinkage 10 percentage points, and combine the four. The tests start from the applied settings and are capped at valid assumption bounds; neither their magnitude nor their co-occurrence is a probability statement.
- **Implementation and tests.** `workforce.py` is the Python/Decimal CLI and reference-side engine. `docs/planner.js` is a pure JS engine using scaled integer arithmetic for consistent calculations. `docs/app.js` handles file reads, input controls, charts and Blob downloads. Parity tests compare interval values, classifications, financial outputs and reconciliation using the same inputs in both engines. Precision for report display is separate from the model arithmetic. CLI monetary headlines and browser values round halfway cases away from zero at two decimals. Raw JSON uses interoperable numbers and is not an exact accounting ledger at extreme magnitudes.

**Not modeled:** real arrival or handling-time distributions, individual staffing assignments, skills, handoffs, break rules, employment or payroll constraints, opportunity cost, off-hours arrivals, forecasts and uncertainty intervals, customer waits, quality outcomes, SLA penalties, and non-labour cost. No employer or client data is included. Equal direct labour cost is not zero operational cost.

## Verify or rebuild

```bash
python -m unittest discover -s tests -v
node --test tests/planner.test.cjs tests/planner_security.test.cjs
node tests/workforce_v03_parity.cjs
node tests/dashboard_v09_accessibility.cjs
python review/audit_model.py .
python scripts/build_sample.py --check
python scripts/build_offline.py
```

The browser suite is `tests/browser_v09.py`. It requires Python Playwright and locally installed browser engines. Use `WORKFORCE_ENGINE=chromium` or `WORKFORCE_ENGINE=firefox`, with `WORKFORCE_CHROMIUM` to select an installed Chromium binary if needed. `WORKFORCE_AXE` can point to an axe-core JavaScript file for the optional Chromium accessibility scan. The tests use fresh offline browser contexts, actual file inputs and downloads, and do not create any website. `scripts/capture_screenshots.py` reproduces the screenshots.

The delivered HTML has no runtime dependencies. The Python CLI uses the standard library only. Browser engines and axe-core are test-only and are not bundled. For the CLI, run with ordinary user permissions and a new or empty local output folder; reports are opened exclusively to avoid overwriting existing files.

More views: [weekly backlog chart](weekly-backlog.png) · [mobile verification view](mobile-coverage.png). These are actual local Chromium captures of the synthetic demo, not concept art.

See the [verification report](VERIFICATION.md) for what passed and what is unresolved. The [Hungarian quick start](KEZDES_HU.md) and [technical interview guide](INTERVIEW_GUIDE.md) are available here.
