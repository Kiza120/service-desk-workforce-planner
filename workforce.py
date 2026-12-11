"""Plan synthetic service desk staffing in half-hour intervals (Python 3.10+)."""
import argparse
import csv
import io
import json
import os
import re
import stat
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

FIELDS = ("slot", "arrivals", "handle_minutes", "analysts", "minimum")
WORKLOAD = FIELDS[:3]
STAFFING = ("slot", "analysts")
STAFFING_MIN = (*STAFFING, "minimum")
MAX_ROWS, MAX_BYTES, MAX_PLANS, MAX_EDITS = 320, 1024 * 1024, 30, 64
PLAN_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
PLAN_NAME_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff\ufeff]")
CSV_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufeff\ufffd]")
OUT_FIELDS = FIELDS + (
    "incoming_minutes", "capacity_minutes", "backlog_in_minutes",
    "served_minutes", "backlog_out_minutes", "paid_analyst_minutes", "staffing_cost",
)
HALF_HOUR = timedelta(minutes=30)
ZERO = Decimal(0)
ONE = Decimal(1)
DEFAULT_HOURLY_RATE = Decimal(5000)
CARRY_POLICY = "full_carry_no_processing_outside_modeled_slots"
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]{1,2})?")
INTEGER = re.compile(r"[0-9]+")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")


@dataclass(frozen=True)
class Slot:
    slot: datetime
    arrivals: int
    handle_minutes: Decimal
    analysts: int
    minimum: int | None = None

    @property
    def incoming(self):
        return self.arrivals * self.handle_minutes


def number(text, label, low, high, *, integer=False):
    pattern = INTEGER if integer else DECIMAL
    if len(text) > 16 or not pattern.fullmatch(text):
        raise ValueError(f"{label} must be a {'whole number' if integer else 'number with up to 2 decimal places'}")
    value = int(text) if integer else Decimal(text)
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def slot_time(text):
    if not TIMESTAMP.fullmatch(text):
        raise ValueError("slot must be local Budapest time formatted YYYY-MM-DDTHH:MM")
    stamp = datetime.fromisoformat(text)
    if stamp.weekday() > 4 or not 9 <= stamp.hour < 17 or stamp.minute not in (0, 30):
        raise ValueError("slot must be a weekday half-hour starting from 09:00 through 16:30")
    return stamp


def validate_calendar(slots):
    """Reject missing half-hours or missing workdays rather than hiding unpaid time."""
    if not slots:
        raise ValueError("CSV must contain at least one slot")
    day = slots[0].slot.date()
    last = slots[-1].slot.date()
    index = 0
    while day <= last:
        if day.weekday() < 5:
            start = datetime.combine(day, time(9))
            for offset in range(16):
                expected = start + HALF_HOUR * offset
                if index == len(slots) or slots[index].slot != expected:
                    raise ValueError(f"missing modeled weekday slot {stamp_text(expected)}; "
                                     "include all 16 half-hours on every weekday")
                index += 1
        if day == last:
            break
        day += timedelta(days=1)
    if index != len(slots):
        raise ValueError("slots must be in increasing order without duplicates")


def demo_slots():
    """Five days of deliberately invented data; no customer or employer records."""
    monday = datetime.fromisoformat("2026-03-02T09:00")
    shape = (6, 9, 15, 11, 10, 8, 6, 5, 6, 8, 7, 8, 6, 5, 4, 3)
    headcount = (3, 4, 4, 4, 4, 4, 3, 2, 3, 3, 3, 3, 3, 3, 2, 2)
    aht = (8, 8, 8, 7, 8, 7, 6, 6, 7, 8, 8, 7, 7, 6, 7, 6)
    return [
        Slot(monday + timedelta(days=day) + HALF_HOUR * index,
             max(0, arrivals - (0, 2, 1, 2, 3)[day]),
             Decimal(aht[index]), headcount[index])
        for day in range(5) for index, arrivals in enumerate(shape)
    ]


def stamp_text(stamp):
    return stamp.isoformat(timespec="minutes")


def bounded_utf8_file(path, label):
    """Read only one bounded regular local file, without blocking on pipes."""
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"{label} must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as file:
        meta = os.fstat(file.fileno())
        if not stat.S_ISREG(meta.st_mode):
            raise ValueError(f"{label} must be a regular file")
        if meta.st_size > MAX_BYTES:
            raise ValueError(f"{label} exceeds 1 MiB")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"{label} exceeds 1 MiB")
    return data.decode("utf-8-sig", errors="strict")


def read_rows(path, headers):
    source = bounded_utf8_file(path, f"{path.name}: CSV")
    if CSV_CONTROLS.search(source):
        raise ValueError(f"{path.name}: CSV contains invalid text")
    result = {}
    with io.StringIO(source, newline="") as file:
        reader = csv.reader(file, strict=True)
        header = tuple(next(reader, []))
        if header not in headers:
            raise ValueError(f"{path.name}: CSV header must be " + " or ".join(",".join(h) for h in headers))
        for row in reader:
            try:
                if len(result) >= MAX_ROWS:
                    raise ValueError(f"CSV has more than {MAX_ROWS} rows / 20 weekdays")
                if len(row) != len(header):
                    raise ValueError(f"expected exactly {len(header)} columns")
                raw_stamp, *values = (v.strip() for v in row)
                stamp = slot_time(raw_stamp)
                if result and stamp <= next(reversed(result)):
                    raise ValueError("slots must be in increasing order without duplicates")
                if header == WORKLOAD:
                    arrivals, aht = values
                    result[stamp] = (number(arrivals, "arrivals", 0, 100000, integer=True),
                                     number(aht, "handle_minutes", Decimal("0.01"), 480))
                else:
                    analysts, *minimum = values
                    result[stamp] = (number(analysts, "analysts", 0, 10000, integer=True),
                                     number(minimum[0], "minimum", 0, 10000, integer=True)
                                     if minimum and minimum[0] else None)
            except ValueError as error:
                raise ValueError(f"{path.name} line {reader.line_num}: {error}") from error
    if not result:
        raise ValueError(f"{path.name}: CSV must contain at least one slot")
    return result


def load_inputs(workload, staffing):
    workload, staffing = Path(workload), Path(staffing)
    demand = read_rows(workload, (WORKLOAD,))
    headcount = read_rows(staffing, (STAFFING, STAFFING_MIN))
    missing_staff = sorted(demand.keys() - headcount.keys())
    missing_work = sorted(headcount.keys() - demand.keys())
    if missing_staff or missing_work:
        details = []
        if missing_staff:
            details.append(f"missing staffing at {stamp_text(missing_staff[0])}")
        if missing_work:
            details.append(f"missing workload at {stamp_text(missing_work[0])}")
        raise ValueError("CSV slot sets differ: " + "; ".join(details))
    joined = [Slot(stamp, *values, *headcount[stamp]) for stamp, values in demand.items()]
    validate_calendar(joined)
    return joined


def plan_list(payload):
    if not isinstance(payload, dict) or set(payload) != {"plans"} or not isinstance(payload["plans"], list):
        raise ValueError('Plans JSON must be an object with a "plans" array')
    if len(payload["plans"]) > MAX_PLANS:
        raise ValueError(f"at most {MAX_PLANS} plans")
    seen, result = set(), []
    for plan in payload["plans"]:
        if not isinstance(plan, dict) or set(plan) != {"id", "name", "edits"}:
            raise ValueError("each plan must contain id, name and edits")
        pid = plan["id"]
        if not isinstance(pid, str) or not PLAN_ID.fullmatch(pid) or pid == "baseline" or pid in seen:
            raise ValueError("plan IDs must be unique, not baseline, and match [a-z][a-z0-9_-]{0,31}")
        raw_name = plan["name"]
        if isinstance(raw_name, str) and PLAN_NAME_CONTROLS.search(raw_name):
            raise ValueError(f"plan {pid}: name must not contain control or direction-override characters")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not 1 <= len(name) <= 80:
            raise ValueError(f"plan {pid}: name must be 1–80 characters")
        seen.add(pid)
        result.append({**plan, "name": name})
    return result


def check_json_depth(source, maximum=16):
    """Bound nesting before decoding, ignoring punctuation inside strings."""
    depth = 0
    in_string = escaped = False
    for char in source:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > maximum:
                raise ValueError("plans JSON is nested too deeply")
        elif char in "]}":
            depth -= 1


def load_plans(path):
    path = Path(path)
    source = bounded_utf8_file(path, "plans JSON")
    check_json_depth(source)

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key}")
            result[key] = value
        return result
    try:
        payload = json.loads(source, parse_float=Decimal, object_pairs_hook=unique_keys)
    except RecursionError as error:
        raise ValueError("plans JSON is nested too deeply") from error
    return plan_list(payload)


@dataclass(frozen=True)
class Settings:
    occupancy_pct: Decimal = Decimal(85)
    shrinkage_pct: Decimal = Decimal(20)
    opening_backlog_minutes: Decimal = ZERO
    hourly_rate: Decimal = DEFAULT_HOURLY_RATE
    currency: str = "HUF"
    add_premium: Decimal = ONE
    min_staff: int = 1
    source_floor: int = 1
    demand_factor: Decimal = ONE
    aht_factor: Decimal = ONE
    horizon: str | None = None

    def metadata(self):
        return {**vars(self), "time_zone": "Europe/Budapest", "slot_minutes": 30,
                "carry": CARRY_POLICY,
                "dominance_objectives": ["staffing_cost", "peak_backlog_minutes", "ending_backlog_minutes"]}


def selected_slots(slots, horizon):
    if horizon is None or horizon == "all":
        return slots
    if not isinstance(horizon, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", horizon):
        raise ValueError("horizon must be a modeled weekday YYYY-MM-DD or all")
    end = date.fromisoformat(horizon)
    if not any(s.slot.date() == end for s in slots):
        raise ValueError("horizon must be a modeled weekday")
    return [s for s in slots if s.slot.date() <= end]


def minimum(slot, settings):
    return max(settings.min_staff, slot.minimum if slot.minimum is not None else 0)


def apply_plan(by_stamp, settings, edits):
    """Validate all edits atomically; nothing is simulated if any conflict exists."""
    if not isinstance(edits, list) or not edits or len(edits) > MAX_EDITS:
        return {}, {}, [f"plan must contain 1–{MAX_EDITS} edits"]
    touched, staffing, premiums, reasons = set(), {}, {}, []
    for at, edit in enumerate(edits, 1):
        try:
            if not isinstance(edit, dict):
                raise ValueError("must be an edit object")
            kind = edit.get("type")
            allowed = ({"type", "slot", "analysts"}, {"type", "slot", "analysts", "premium"})
            if kind == "add" and set(edit) not in allowed:
                raise ValueError("add requires slot and analysts, with optional premium")
            if kind == "move" and set(edit) != {"type", "source_slot", "target_slot", "analysts"}:
                raise ValueError("move requires source_slot, target_slot and analysts")
            if kind not in ("add", "move"):
                raise ValueError("type must be add or move")
            quantity = edit["analysts"]
            if (type(quantity) not in (int, float, Decimal) or not Decimal(str(quantity)).is_finite()
                    or not 1 <= quantity <= 1000
                    or int(quantity) != quantity):
                raise ValueError("analysts must be an integer from 1 to 1000")
            quantity = int(quantity)
            target = edit["slot" if kind == "add" else "target_slot"]
            source = edit["source_slot"] if kind == "move" else None
            if (not isinstance(target, str) or target not in by_stamp or
                    (kind == "move" and (not isinstance(source, str) or source not in by_stamp))):
                raise ValueError("edit names a slot outside the modeled calendar")
            if source is not None and (source == target or source[:10] != target[:10]):
                raise ValueError("move requires distinct slots on the same day")
            if target in touched or source in touched:
                raise ValueError("conflicting coverage changes reuse a slot")
            touched.add(target)
            if source is not None:
                touched.add(source)
            target_slot = by_stamp[target]
            incoming = target_slot.analysts + quantity
            if incoming < minimum(target_slot, settings):
                raise ValueError("target staffing after change is below the effective minimum")
            if kind == "add":
                premium = edit.get("premium", settings.add_premium)
                if type(premium) not in (int, float, Decimal):
                    raise ValueError("premium must be numeric, between 1 and 10")
                parsed = Decimal(str(premium))
                if (not parsed.is_finite() or not 1 <= parsed <= 10
                        or parsed != parsed.quantize(Decimal("0.01"))):
                    raise ValueError("premium must be between 1 and 10 with up to 2 decimal places")
                premiums[target] = (quantity, parsed)
            else:
                donor = by_stamp[source]
                remaining = donor.analysts - quantity
                if remaining < max(minimum(donor, settings), settings.source_floor):
                    raise ValueError("source staffing after the move is below the effective floor")
                staffing[source] = remaining
            staffing[target] = incoming
        except ValueError as error:
            reasons.append(f"edit {at}: {error}")
    return ({}, {}, reasons) if reasons else (staffing, premiums, [])


def model(slots, settings, edits=None, premiums=None):
    """Fluid workload balance, full carry between listed slots."""
    edits, premiums = edits or {}, premiums or {}
    backlog = settings.opening_backlog_minutes
    ratio = (1 - settings.shrinkage_pct / 100) * (settings.occupancy_pct / 100)
    rows = []
    for slot in slots:
        stamp = stamp_text(slot.slot)
        analysts = edits.get(stamp, slot.analysts)
        added, premium = premiums.get(stamp, (0, ONE))
        paid = analysts * 30
        capacity = paid * ratio
        incoming = slot.incoming * settings.demand_factor * settings.aht_factor
        served = min(backlog + incoming, capacity)
        following = backlog + incoming - served
        cost = (paid + added * 30 * (premium - ONE)) * settings.hourly_rate / 60
        rows.append(dict(zip(OUT_FIELDS, (
            stamp, slot.arrivals, slot.handle_minutes, analysts, minimum(slot, settings),
            incoming, capacity, backlog, served, following, paid, cost,
        ))))
        backlog = following
    return rows


def summary(rows):
    peak = max(rows, key=lambda row: row["backlog_out_minutes"])
    return {
        "total_arrivals": sum(r["arrivals"] for r in rows),
        "incoming_minutes": sum(r["incoming_minutes"] for r in rows),
        "served_minutes": sum(r["served_minutes"] for r in rows),
        "peak_backlog_minutes": peak["backlog_out_minutes"], "peak_backlog_slot": peak["slot"],
        "ending_backlog_minutes": rows[-1]["backlog_out_minutes"],
        "paid_analyst_minutes": sum(r["paid_analyst_minutes"] for r in rows),
        "staffing_cost": sum(r["staffing_cost"] for r in rows),
        "coverage_violation_slots": [r["slot"] for r in rows if r["analysts"] < r["minimum"]],
        "capacity_minutes": sum(r["capacity_minutes"] for r in rows),
        "idle_capacity_minutes": sum(r["capacity_minutes"] - r["served_minutes"] for r in rows),
    }


def comparison(baseline, changed):
    additional_served = changed["served_minutes"] - baseline["served_minutes"]
    incremental_cost = changed["staffing_cost"] - baseline["staffing_cost"]
    return {
        "additional_paid_analyst_minutes": changed["paid_analyst_minutes"] - baseline["paid_analyst_minutes"],
        "incremental_cost": incremental_cost,
        "additional_capacity_minutes": changed["capacity_minutes"] - baseline["capacity_minutes"],
        "additional_served_minutes": additional_served,
        "cost_per_additional_served_minute": incremental_cost / additional_served if additional_served > 0 else None,
        "dominated_by": [],
    }


def dominates(candidate, other):
    keys = ("staffing_cost", "peak_backlog_minutes", "ending_backlog_minutes")
    return (all(candidate[k] <= other[k] for k in keys) and
            any(candidate[k] < other[k] for k in keys))


def coverage_status(values):
    return "coverage_violation" if values["coverage_violation_slots"] else "feasible"


def evaluate(slots, config, plans):
    horizon = selected_slots(slots, config.horizon)
    by_stamp = {stamp_text(s.slot): s for s in slots}
    rows = model(horizon, config)
    base_summary = summary(rows)
    baseline = {"status": coverage_status(base_summary), "summary": base_summary, "rows": rows}
    evaluated = []
    for plan in plans:
        edits, premiums, reasons = apply_plan(by_stamp, config, plan["edits"])
        item = {"id": plan["id"], "name": plan["name"], "reasons": reasons, "summary": None,
                "rows": [], "comparison": None, "status": "infeasible" if reasons else "feasible"}
        if not reasons:
            item["rows"] = model(horizon, config, edits, premiums)
            item["summary"] = summary(item["rows"])
            item["status"] = coverage_status(item["summary"])
            item["comparison"] = comparison(baseline["summary"], item["summary"])
        evaluated.append(item)
    summaries = ([("baseline", baseline["summary"])] if baseline["status"] == "feasible" else []) + [
        (plan["id"], plan["summary"]) for plan in evaluated if plan["status"] == "feasible"]
    for plan in evaluated:
        if plan["status"] == "feasible":
            plan["comparison"]["dominated_by"] = [
                pid for pid, candidate in summaries if pid != plan["id"] and dominates(candidate, plan["summary"])]
    return {"settings": config.metadata(), "baseline": baseline, "plans": evaluated}


def sensitivity(slots, config, plans):
    demand = min(Decimal(10), config.demand_factor * Decimal("1.20"))
    aht = min(Decimal(10), config.aht_factor * Decimal("1.10"))
    occupancy = max(Decimal("0.01"), config.occupancy_pct - 10)
    shrinkage = min(Decimal(100), config.shrinkage_pct + 10)
    variants = [
        ("demand_up", {"demand_factor": demand}),
        ("aht_up", {"aht_factor": aht}),
        ("occupancy_down", {"occupancy_pct": occupancy}),
        ("shrinkage_up", {"shrinkage_pct": shrinkage}),
        ("combined_adverse", {"demand_factor": demand, "aht_factor": aht,
                              "occupancy_pct": occupancy, "shrinkage_pct": shrinkage}),
    ]
    result = []
    for name, changes in variants:
        report = evaluate(slots, replace(config, **changes), plans)
        result.append({"case": name, "settings": report["settings"],
                       "baseline": report["baseline"]["summary"],
                       "baseline_status": report["baseline"]["status"], "plans": [
                           {k: plan[k] for k in ("id", "status", "summary", "comparison")}
                           for plan in report["plans"]]})
    return result


def demo_plans():
    return [
        {"id": "monday-add", "name": "Add Monday peak coverage",
         "edits": [{"type": "add", "slot": "2026-03-02T10:00", "analysts": 1}]},
        {"id": "monday-move", "name": "Move existing Monday coverage",
         "edits": [{"type": "move", "source_slot": "2026-03-02T11:30",
                    "target_slot": "2026-03-02T10:00", "analysts": 1}]},
        {"id": "late-add", "name": "Add late Friday coverage",
         "edits": [{"type": "add", "slot": "2026-03-06T16:30", "analysts": 1}]},
        {"id": "two-day-coverage", "name": "Add Monday and Wednesday peak coverage", "edits": [
            {"type": "add", "slot": "2026-03-02T10:00", "analysts": 1},
            {"type": "add", "slot": "2026-03-04T10:00", "analysts": 1},
        ]},
    ]


def open_private_output(path):
    """Exclusive creation and owner-only mode on platforms honoring file modes."""
    return open(path, "x", newline="", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600))


def write_csv(path, fields, rows):
    with open_private_output(path) as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def json_number(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(type(value).__name__)


def dump(path, payload):
    data = json.dumps(payload, indent=2, default=json_number, allow_nan=False) + "\n"
    with open_private_output(path) as file:
        file.write(data)


def export(out, report, stress):
    write_csv(out / "baseline.csv", OUT_FIELDS, report["baseline"]["rows"])
    for plan in report["plans"]:
        if plan["status"] != "infeasible":
            write_csv(out / f"plan-{plan['id']}.csv", OUT_FIELDS, plan["rows"])
    dump(out / "summary.json", {
        "settings": report["settings"], "baseline": report["baseline"]["summary"],
        "baseline_status": report["baseline"]["status"], "plans": [{k: v for k, v in p.items() if k != "rows"} for p in report["plans"]],
        "sensitivity": stress,
    })


def display_two(value):
    """Match the browser's half-away-from-zero two-decimal display policy."""
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), ".2f")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="generate and compare plans on the synthetic business week")
    run = commands.add_parser("run", help="compare plans using paired workload and staffing CSVs")
    run.add_argument("--workload", type=Path, required=True)
    run.add_argument("--staffing", type=Path, required=True)
    run.add_argument("--plans", type=Path, required=True)
    demo.add_argument("--plans", type=Path, help="override bundled demo plans")
    for command in (demo, run):
        command.add_argument("--out", type=Path, required=True, help="new or empty folder")
        command.add_argument("--horizon", help="last modeled workday to summarize, YYYY-MM-DD or all")
        command.add_argument("--occupancy", default="85", help="productive share of post-shrinkage time, in percent")
        command.add_argument("--shrinkage", default="20", help="share of paid time unavailable, in percent")
        command.add_argument("--opening-backlog", default="0", help="workload minutes before the first slot")
        command.add_argument("--hourly-rate", default="5000", help="illustrative fully loaded hourly rate")
        command.add_argument("--currency", default="HUF", help="three-letter reporting label; no conversion")
        command.add_argument("--add-premium", default="1", help="default multiplier for added paid coverage")
        command.add_argument("--min-staff", default="1", help="global floor; slot-specific floors may increase it")
        command.add_argument("--source-floor", default="1", help="minimum staff left in redistribution source")
        command.add_argument("--demand-factor", default="1", help="unrounded arrivals multiplier")
        command.add_argument("--aht-factor", default="1", help="average-handle-time multiplier")
    args = parser.parse_args()
    try:
        if not re.fullmatch(r"[A-Z]{3}", args.currency):
            raise ValueError("currency must be a three-letter uppercase label")
        config = Settings(
            occupancy_pct=number(args.occupancy, "occupancy", Decimal("0.01"), 100),
            shrinkage_pct=number(args.shrinkage, "shrinkage", 0, 100),
            opening_backlog_minutes=number(args.opening_backlog, "opening backlog", 0, 10000000),
            hourly_rate=number(args.hourly_rate, "hourly rate", 0, 1000000), currency=args.currency,
            add_premium=number(args.add_premium, "added-coverage premium", 1, 10),
            min_staff=number(args.min_staff, "global minimum", 0, 10000, integer=True),
            source_floor=number(args.source_floor, "source floor", 0, 10000, integer=True),
            demand_factor=number(args.demand_factor, "demand factor", Decimal("0.01"), 10),
            aht_factor=number(args.aht_factor, "AHT factor", Decimal("0.01"), 10),
            horizon=None if args.horizon == "all" else args.horizon,
        )
        slots = demo_slots() if args.command == "demo" else load_inputs(args.workload, args.staffing)
        plans = load_plans(args.plans) if args.plans else demo_plans()
        report = evaluate(slots, config, plans)
        stress = sensitivity(slots, config, plans)
        args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(args.out.iterdir()):
            raise ValueError("--out must be empty; results are never overwritten")
        if args.command == "demo":
            write_csv(args.out / "workload.csv", WORKLOAD, (
                dict(zip(WORKLOAD, (stamp_text(s.slot), s.arrivals, s.handle_minutes))) for s in slots))
            write_csv(args.out / "staffing.csv", STAFFING, (
                dict(zip(STAFFING, (stamp_text(s.slot), s.analysts))) for s in slots))
            dump(args.out / "plans.json", {"plans": plans})
        export(args.out, report, stress)
    except (OSError, ValueError, UnicodeError, csv.Error) as error:
        parser.exit(1, f"Planner failed: {error}\n")
    print(f"Reports: {args.out}")
    print("Baseline peak backlog: "
          f"{display_two(report['baseline']['summary']['peak_backlog_minutes'])} workload minutes")
    for plan in report["plans"]:
        if plan["status"] == "infeasible":
            print(f"{plan['id']}: infeasible ({'; '.join(plan['reasons'])})")
        else:
            print(f"{plan['id']}: peak {display_two(plan['summary']['peak_backlog_minutes'])} minutes; "
                  f"cost delta {display_two(plan['comparison']['incremental_cost'])} {config.currency} "
                  f"({plan['status']})")


if __name__ == "__main__":
    main()
