# Workforce Planner: learn it, change it, explain it

**Private interview practice.** Work in a copy. Nothing needs to be uploaded or published. The project is AI-assisted and uses invented data. By the end, you should be able to trace one interval, reject a bad staffing plan, and add a small Python feature with a test you understand.

## 1. Start with one interval

Open the offline HTML. Leave the default assumptions in place, set **Compare through → 2026-03-02**, and select **Update comparison**. In the edited-interval table, find Monday **10:00** for **Add Monday peak coverage**. It compares 4 → 5 analysts and 38.4 → 18 workload minutes left after the interval.

Now find **Move existing Monday coverage**. It adds that same analyst at 10:00 but takes one from **11:30**, where backlog ends at **6.6 minutes** rather than zero under the add plan. The move costs zero *extra modeled pay*, not zero operational cost.

| What you touch | What it actually changes |
| --- | --- |
| **Workload CSV** + **Staffing CSV**, then **Use these files** | Two local files are read in `docs/app.js` and validated together by `parseInputs` in `docs/planner.js`. Workload header: `slot,arrivals,handle_minutes`. Staffing header: `slot,analysts,minimum`; `minimum` may be blank or the entire column omitted. |
| **Add a named plan**; choose type and slots | The editor creates a plan with an ID, a name and a list of edits. An add uses `type,slot,analysts` and optional `premium`. A move uses `type,source_slot,target_slot,analysts`. The two slots must differ and be on the same day. |
| **Compare through** | Includes every modeled interval through the selected date. Future edits still have to be valid, but earn no capacity and incur no cost inside this comparison. |
| **Update comparison** | Runs the engine and refreshes the comparison, edited slots, backlog paths and sensitivity table. Paid hours, productive capacity and work actually served are separate measures. |
| **Apply adverse assumptions** | Loads the app's adverse preset and recalculates. The sensitivity table then tests further changes relative to the applied settings; it is not a forecast or a probability. |
| **Download report (.json)** | Saves the applied inputs and results locally. Check what it contains before sharing if you ever import non-synthetic data. |

**Same flow in the CLI**, from the extracted project directory (use a fresh output folder on each run):

```bash
python workforce.py run --workload examples/workload.csv --staffing examples/staffing.csv --plans examples/plans.json --horizon 2026-03-02 --out practice-mon
```

Open `practice-mon/baseline.csv` and `practice-mon/plan-monday-add.csv` at 10:00. Find `capacity_minutes` and `backlog_out_minutes`. Open `summary.json` for the overall comparison. If `python` is unavailable, try `python3` (macOS/Linux) or `py -3` (Windows). Shell commands in this guide are examples; type them in your terminal, not the Python prompt.

## 2. Read the actual code, in this order

Search for the function names rather than relying on line numbers. These excerpts are copied from the v0.9 Python and browser engines, with surrounding lines omitted.

### A. Validate and join before calculating

**Python: `workforce.py` → `load_inputs`**

<!-- source: workforce.py -->
```python
    demand = read_rows(workload, (WORKLOAD,))
    headcount = read_rows(staffing, (STAFFING, STAFFING_MIN))
    missing_staff = sorted(demand.keys() - headcount.keys())
    missing_work = sorted(headcount.keys() - demand.keys())
```

1. The first call validates workload rows and indexes them by time.
2. The second does the same for staffing, accepting either supported header.
3. Subtracting the sets of timestamps finds workload rows without matching staff.
4. Subtracting in the opposite direction finds staff with no workload record. Either mismatch is rejected. Then `validate_calendar` checks the joined data includes every weekday half-hour 09:00 through 16:30. A missing row is not a zero.

**JavaScript: `docs/planner.js` → `parseInputs`**

<!-- source: docs/planner.js -->
```javascript
    const work=table(workloadCsv,"Workload CSV",[WORKLOAD_HEADER]);
    const staffing=table(staffingCsv,"Staffing CSV",[STAFFING_HEADER,MINIMUM_HEADER]);
    if(work.size!==staffing.size||[...work.keys()].some(slot=>!staffing.has(slot)))
      throw Error("Workload and staffing CSVs must contain exactly the same intervals.");
```

1. `table` builds a time-indexed map for each file.
2. The staffing call permits both headers, including optional `minimum`.
3. If row counts differ, or any workload key is missing on the staffing side, the two calendars cannot match.
4. Throwing an error prevents a model run with mismatched inputs. `verifySlots` later checks the full calendar. These errors are surfaced in the page, not silently fixed.

### B. A plan succeeds or fails as a whole

**Python: `apply_plan` catches errors, then returns no changes if any failed.**

<!-- source: workforce.py -->
```python
        except ValueError as error:
            reasons.append(f"edit {at}: {error}")
    return ({}, {}, reasons) if reasons else (staffing, premiums, [])
```

1. A bad edit is caught during validation.
2. Its edit number and reason are saved for the user.
3. Any reason means both change dictionaries are empty, even when another edit was valid. With no errors, the full validated staffing and premium changes proceed. Slot reuse, invalid headcount, a donor below its floor, and a cross-day move are examples of hard errors.

**JavaScript: `trial` uses the full roster to compile an edit and the chosen horizon to project it.**

<!-- source: docs/planner.js -->
```javascript
      const {changes,reasons}=compilePlan(plan,index,c);
      if(reasons.length)return {id:plan.id,name:plan.name,status:"infeasible",reasons,summary:null,rows:[],comparison:null};
      const evaluated=projection(active,c,changes);
```

1. `compilePlan` validates the edits and collects reasons using the full time index.
2. Any reason returns an `infeasible` plan with no rows. A valid edit cannot slip through on its own.
3. A valid plan is projected only across `active` dates. A **pre-existing** shortfall elsewhere is different: that plan can be simulated for diagnosis but is marked `coverage_violation` (shown as below minimum) and excluded from dominance.

### C. Track work, not ticket waiting times

**Python: `model`**

<!-- source: workforce.py -->
```python
        capacity = paid * ratio
        incoming = slot.incoming * settings.demand_factor * settings.aht_factor
        served = min(backlog + incoming, capacity)
        following = backlog + incoming - served
        cost = (paid + added * 30 * (premium - ONE)) * settings.hourly_rate / 60
```

1. `paid` is analyst headcount × 30 minutes. Multiplying by `ratio` removes unavailable time and applies occupancy to what remains.
2. Incoming work is arrivals × mean handle minutes, scaled by the two scenario factors.
3. You cannot serve more than the work that exists or the capacity available.
4. What you did not serve becomes the next interval's opening backlog, including after a weekend. Spare capacity does not accumulate.
5. Base pay covers all paid minutes. Only freshly added analyst minutes receive the extra part of the premium. The division converts minutes into hours.

**JavaScript: `projection` makes the same decisions in integer ticks.**

<!-- source: docs/planner.js -->
```javascript
      const capacity=BigInt(paid)*shrink*occ*100n;
      const opening=backlog,work=opening+workload,served=work<capacity?work:capacity;
      backlog=work-served;
```

1. Paid time is converted to capacity through scaled shrinkage and occupancy values. `BigInt` stores whole ticks; `100n` is an integer scaling factor, not 100 extra workload minutes.
2. `opening` is the old balance; `work` adds new workload; the conditional picks the smaller of work and capacity.
3. The next interval inherits the difference. Conversion to display minutes happens after these calculations. Python uses `Decimal`; test both implementations on the same input rather than comparing screenshots.

**Check by hand:** 15 arrivals × 8 minutes = 120 minutes of work. One analyst supplies 30 × 0.80 × 0.85 = 20.4 usable minutes. Four supply 81.6 and leave 38.4; five supply 102 and leave 18. The conservation check is always opening + incoming = served + ending.

### D. Know what the comparison really means

**Python: `dominates`**

<!-- source: workforce.py -->
```python
def dominates(candidate, other):
    keys = ("staffing_cost", "peak_backlog_minutes", "ending_backlog_minutes")
    return (all(candidate[k] <= other[k] for k in keys) and
            any(candidate[k] < other[k] for k in keys))
```

1. Read the arguments as “Does candidate dominate other?”
2. It considers **only** these three metrics, all of which are minimized.
3. The candidate must be no worse on all three.
4. It must also be strictly better on at least one, so an exact tie does not count. In `evaluate` and browser `trial`, only floor-compliant, feasible plans are candidates. A cheaper plan with a worse peak is a trade-off, not automatically a winner.

A separate metric divides **extra cost** by **extra served minutes**, only when extra served minutes are positive. More usable capacity does not guarantee more work processed by the selected end. For example, both Monday plans clear everything by close, but they reach that point differently.

## 3. Practice without looking at the answers

1. **Predict before clicking.** With Monday as the horizon, keep shrinkage at 20% and change occupancy to **75%**. Predict the 10:00 capacity and end backlog with four and five staff. Then check the 10:00 CSV line or edited-interval table. Is that value necessarily Monday's peak?
2. **Change a real input.** Copy `examples/plans.json` to `my-plans.json`. In the first plan, add `"premium": 1.5` to the existing add edit. Do not edit the borrowed files. Run the same CLI command with `--plans my-plans.json --out practice-premium` in place of its original paths. Predict what happens to incremental cost, capacity and served minutes at Monday close. Then add a **second** add edit targeting the same 10:00 inside that plan; use another fresh output folder and predict whether the other plans survive.
3. **Prove bad data does not become zero.** Copy `examples/staffing.csv` to `my-staffing.csv` and delete only `2026-03-02T10:30`. Try it against unchanged workload and use a new output folder. Explain why this cannot be treated as a closure or an empty slot.
4. **Make a small code change you can explain.** In your practice copy, add a Python helper `capacity_use_pct(rows)`. It should return total served ÷ total usable capacity × 100, or `None` if total capacity is zero. This is measured usage of usable capacity in these model rows, **not** the input occupancy assumption. Do not change the forecasting equation or report schema. Add a test first with two rows: capacities **20 and 80**, served **20 and 40**; add a separate zero-capacity assertion. Run:
   ```bash
   python -m unittest discover -s tests -p test_my_capacity.py -v
   ```
   Confirm the missing function makes the test fail. Then implement the helper in `workforce.py`, run the new test again, and run all the existing Python tests. In an interview, explain why averaging two interval percentages would answer a different question.

## 4. Answers and ready-to-check code

**1.** At 75% occupancy each analyst supplies **18 minutes** (30 × 0.80 × 0.75). Four supply **72** and leave **48** at 10:00; five supply **90** and leave **30**. Monday peaks are **61 baseline**, **43 add** and **45 move**. Always distinguish a single interval from a day or week peak.

**2.** At 5,000 HUF/hour, an extra half-hour costs **2,500 HUF** at 1× and **3,750 HUF** at 1.5×. Extra capacity stays **20.4 minutes**, and extra served work through Monday close is **0**. So cost per extra served minute is **null**, not 0 HUF. With the repeated target, the first plan is `infeasible` and its CSV is absent. Other valid plans still export.

**3.** Expect an error like `CSV slot sets differ: missing staffing at 2026-03-02T10:30` and no successful report. Workload exists at a time whose staffing is unknown; inventing zero staffing would create a false capacity shortfall.

**4.** A passing test to compare with yours (`tests/test_my_capacity.py`):

```python
from decimal import Decimal
import unittest

from workforce import capacity_use_pct


class CapacityUseTests(unittest.TestCase):
    def test_weights_intervals_by_available_capacity(self):
        rows = [
            {"capacity_minutes": Decimal("20"), "served_minutes": Decimal("20")},
            {"capacity_minutes": Decimal("80"), "served_minutes": Decimal("40")},
        ]
        self.assertEqual(capacity_use_pct(rows), Decimal("60"))

    def test_zero_capacity_has_no_rate(self):
        rows = [{"capacity_minutes": Decimal("0"), "served_minutes": Decimal("0")}]
        self.assertIsNone(capacity_use_pct(rows))
```

One implementation to place after `summary` in your copy of `workforce.py`:

```python
def capacity_use_pct(rows):
    capacity = sum(row["capacity_minutes"] for row in rows)
    if capacity == 0:
        return None
    served = sum(row["served_minutes"] for row in rows)
    return 100 * served / capacity
```

The sum-based answer is **60%** (60 ÷ 100). A simple average of the two percentages gives **75%** and incorrectly weighs the smaller and larger intervals equally. Returning `None` avoids implying zero utilization when no capacity exists. If you later add this to exports, update both engines and parity expectations before changing the release.

## 5. Interview rehearsal

> “I developed this as a private AI-assisted project to explore a problem familiar from service desk queue management. I can show how the paired CSVs are validated, explain one interval by hand, and compare the backlog and modeled labor costs of adding versus moving coverage. I also made and tested a small Python change independently.” 

Use that last sentence only after you have done the exercise. A strong demo is **one result, one limitation, one check**: show the donor effect, say why workload minutes are not customer wait time, and show that a missing slot is rejected. Say what you personally changed and tested; do not claim independent authorship of the entire project or real-data validation.

For a deeper technical conversation, point to `tests/test_workforce.py` for a test like `test_opening_backlog_and_full_carry_conservation`, and `tests/workforce_v03_parity.cjs` for comparing the CLI, Python API and JS engine. Model agreement shows the same rules were implemented on those tests; it does not demonstrate business accuracy, demand forecasting or production readiness.
