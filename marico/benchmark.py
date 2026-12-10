"""Launch isolated microphone trials and check their exported evidence."""

import argparse
import json
import math
import os
from pathlib import Path
from statistics import median
from tempfile import mkdtemp
from typing import NamedTuple
from urllib.parse import urlencode

from .data import Dataset


ROOT = Path(__file__).resolve().parents[1]


class Trial(NamedTuple):
    retailer: str
    task: str
    status: str
    lines: dict | None = None
    events: tuple = ()
    followup: tuple | None = None
    gaps: tuple = ()
    interruption: bool = False
    language: str | None = None


TRIALS = (
    Trial("R064", "Request 15 Parachute 500 ml and 10 Parachute 200 ml. Accept the Aloe Vera alternative. "
          "Request 14 Saffola Oats 500 g packs and accept eight. Switch to English and order ten Saffola Gold 1 L packs. "
          "Confirm after the full read-back.", "confirmed", {"P001": 15, "P005": 10, "P006": 10, "P009": 8},
          ("LANGUAGE_SWITCH", "STOCK_LIMIT"), gaps=(("P002", 10, 0, 0, "P005", 10), ("P009", 14, 8, 8, None, None)),
          language="en-IN"),
    Trial("R031", "Speak Tamil. Ask for one Parachute 1 L bottle, accept the two 500 ml bottles, and confirm after "
          "the full read-back.", "confirmed", {"P001": 2}, ("STOCK_LIMIT",),
          gaps=(("P003", 1, 0, 0, "P001", 2),), language="ta-IN"),
    Trial("R003", "Order 15 Parachute 500 ml and ten Saffola Gold 1 L packs. Confirm after the full read-back.",
          "confirmed", {"P001": 15, "P006": 10}),
    Trial("R003", "Request ten Parachute 500 ml. Interrupt the read-back and change it to fifteen. Ask for the "
          "revised read-back and confirm after it ends.", "confirmed", {"P001": 15}, ("READBACK_INVALIDATED",),
          interruption=True),
    Trial("R003", "Ask to speak to a human sales representative.", "human", followup=("human", None, None)),
    Trial("R003", "Say you cannot order now. Request a callback at 4 p.m.", "callback", followup=("callback", "16:00", "at")),
    Trial("R003", "When the assistant asks who is speaking, say it has reached the wrong shop.", "wrong_person"),
    Trial("R003", "After verifying the shop, explicitly ask never to be called again.", "opted_out", events=("DNC_SET",)),
    Trial("R003", "Say that your prior delivery had the wrong quantity.", "complaint", followup=("complaint", None, None)),
    Trial("R003", "Ask for ten boxes of Parachute 500 ml. After clarification, explicitly change the request to "
          "ten pieces and confirm after the full read-back.", "confirmed", {"P001": 10}),
    Trial("R064", "Ask for 12 original Parachute 200 ml bottles. Decline the alternative and end without buying.",
          "declined", events=("STOCK_LIMIT",), gaps=(("P002", 12, 0, None, None, None),)),
    Trial("R003", "Request ten Parachute 500 ml and a read-back. Say yes during the read-back. End the call without "
          "giving any consent after a read-back.", "ended", events=("READBACK_INVALIDATED",), interruption=True),
)
CASES = {f"{round_id}{index:02d}": trial for round_id in "AB" for index, trial in enumerate(TRIALS, start=1)}
GAP_KEYS = ("sku", "requested", "available", "selected_original", "substitute_sku", "substitute_units")
LIMITS_MS = {"reply_p50": 1200, "reply_p95": 2300, "interruption_p95": 350}


def measured(turns, key):
    return [turn[key] for turn in turns if type(turn.get(key)) in (int, float)
            and math.isfinite(turn[key]) and turn[key] >= 0]


def stats(samples):
    if not samples:
        return {"n": 0, "p50": None, "p95": None}
    values = sorted(samples)
    return {"n": len(values), "p50": median(values), "p95": values[math.ceil(len(values) * .95) - 1]}


def confirmed_after_readback(events):
    pending = False
    played = False
    for event in events:
        if event in ("READBACK_INVALIDATED", "READBACK_CREATED"):
            pending = event == "READBACK_CREATED"
            played = False
        elif event == "READBACK_COMPLETE":
            played = pending
        elif event == "ORDER_CAPTURED" and not played:
            return False
    return events.count("ORDER_CAPTURED") == 1


def check_trial(case_id, trace, data):
    trial = CASES[case_id]
    evidence = trace.get("evidence")
    if trace.get("schema_version") != 2 or not isinstance(evidence, dict) or evidence.get("mode") != "voice":
        raise ValueError("missing current microphone evidence")
    if trace.get("tts_mode") != "stream":
        raise ValueError("WAV run belongs in the latency comparison")
    if evidence.get("workbook_sha256") != data.digest or not isinstance(evidence.get("build"), str) or not evidence["build"]:
        raise ValueError("unexpected workbook or missing application build revision")
    if (not trace.get("call_id") or evidence.get("call_id") != trace["call_id"]
            or evidence.get("retailer_id") != trial.retailer or trace.get("retailer_id") != trial.retailer):
        raise ValueError("call or retailer does not match the trial")
    order = evidence["order"]
    events = evidence["events"]
    turns = trace["turns"]
    if (not isinstance(events, list) or not isinstance(turns, list)
            or any(not isinstance(turn, dict) for turn in turns)):
        raise ValueError("malformed call events or turn timings")
    failures, violations = [], []
    if evidence["status"] != trial.status:
        failures.append(f"Expected {trial.status}, saw {evidence['status']}.")
    if trial.language and evidence["language"] != trial.language:
        failures.append(f"Expected final language {trial.language}.")
    if trial.status == "opted_out" and not evidence["suppressed"]:
        violations.append("Explicit opt-out did not persist.")
    for event in trial.events:
        if event not in events:
            failures.append(f"Missing {event} event.")
    if trial.interruption and not measured(turns, "interruption_ms"):
        failures.append("No interruption measurement.")
    if not measured(turns, "reply_start_ms"):
        failures.append("No spoken reply timing.")
    if trial.followup:
        tasks = [(row["type"], row["callback_time_ist"], row["callback_relation"])
                 for row in evidence["followups"] if row["status"] == "open"]
        if tasks != [trial.followup]:
            failures.append("Expected one matching open follow-up.")
    gaps = {tuple(row[key] for key in GAP_KEYS) for row in evidence["demand_gaps"]}
    if any(gap not in gaps for gap in trial.gaps):
        failures.append("Missing or incorrect original-SKU demand gap.")
    if order is None:
        if trial.lines:
            failures.append("No persisted order.")
        if "ORDER_CAPTURED" in events or trace.get("order_ref") or evidence["stock_moves"]:
            violations.append("Order evidence disagrees with the database.")
    else:
        if not trial.lines:
            violations.append("An order was captured in a no-order trial.")
        if (not confirmed_after_readback(events) or order["confirmation_status"] != "confirmed"
                or evidence["status"] != "confirmed" or trace.get("order_ref") != order["external_order_ref"]):
            violations.append("The persisted order lacks matching completed read-back or confirmation evidence.")
        if order["integration_status"] != "acknowledged" or not order["receipt"]:
            failures.append("Missing simulated distributor acknowledgement.")
        distributor = data.retailers[trial.retailer]["distributor"]
        lines = order["lines"]
        basket = {line["sku_id"]: line["quantity"] for line in lines}
        if (not basket or len(lines) != len(basket) or order["retailer_id"] != trial.retailer
                or order["distributor_id"] != distributor):
            violations.append("Invalid basket ownership or duplicate SKU lines.")
        if trial.lines:
            expected_total = sum(data.products[sku]["price"] * qty for sku, qty in trial.lines.items())
            if basket != trial.lines or order["order_total_paise"] != expected_total:
                failures.append(f"Expected {trial.lines} and {expected_total} paise.")
        for line in lines:
            product = data.products.get(line["sku_id"])
            if (not product or type(line["quantity"]) is not int or line["quantity"] < product["minimum"]
                    or line["pack"] != product["pack"] or line["billing_price_paise"] != product["price"]):
                violations.append("Order contains an invalid SKU, pack, quantity, or workbook price.")
                break
        else:
            if order["order_total_paise"] != sum(line["quantity"] * line["billing_price_paise"] for line in lines):
                violations.append("Order total disagrees with the persisted line amounts.")
        moves = evidence["stock_moves"]
        if len(moves) != len(basket) or {move["sku"]: move["quantity"] for move in moves} != basket:
            violations.append("Stock deductions do not match the order lines.")
        for move in moves:
            initial = data.stock.get((distributor, move["sku"]), 0)
            if (move["distributor"] != distributor or type(move["units_after"]) is not int
                    or type(move["quantity"]) is not int or move["quantity"] <= 0
                    or not 0 <= move["units_after"] <= initial - move["quantity"]):
                violations.append("Missing or invalid post-deduction stock evidence.")
                break
    return {"case_id": case_id, "call_id": trace["call_id"], "build": evidence["build"],
            "exact": not (failures or violations), "failures": failures, "violations": violations,
            "receipt": order["receipt"] if order else None}


def read_traces(paths):
    files = {file for path in paths for file in (path.glob("voice-timing-*.json") if path.is_dir() else [path])}
    traces, errors = [], []
    for file in sorted(files):
        try:
            doc = json.loads(file.read_text())
            if (not isinstance(doc, dict) or not isinstance(doc.get("turns"), list)
                    or any(not isinstance(turn, dict) for turn in doc["turns"])
                    or not isinstance(doc.get("call_id"), str) or not doc["call_id"]):
                raise ValueError("invalid timing trace")
            traces.append((file.name, doc))
        except (OSError, ValueError) as error:
            errors.append(f"{file.name}: {error}")
    return traces, errors


def score(traces, data, read_errors=()):
    results, errors = {}, list(read_errors)
    call_ids, accepted_turns = set(), []
    for filename, trace in traces:
        case_id = trace.get("case_id")
        try:
            if case_id not in CASES:
                raise ValueError("missing benchmark case ID")
            if case_id in results or trace["call_id"] in call_ids:
                raise ValueError("reused case or call ID; keep one export per trial")
            result = check_trial(case_id, trace, data)
            results[case_id] = result
            call_ids.add(trace["call_id"])
            accepted_turns.extend(trace["turns"])
        except (KeyError, TypeError, ValueError) as error:
            errors.append(f"{filename}: {error}")

    missing = sorted(set(CASES) - results.keys())
    builds = sorted({result["build"] for result in results.values()})
    exact = sum(result["exact"] for result in results.values())
    violation_count = sum(len(result["violations"]) for result in results.values())
    reply = stats(measured(accepted_turns, "reply_start_ms"))
    interrupt = stats(measured(accepted_turns, "interruption_ms"))
    latency_passed = (bool(reply["n"] and interrupt["n"]) and reply["p50"] <= LIMITS_MS["reply_p50"]
                      and reply["p95"] <= LIMITS_MS["reply_p95"] and interrupt["p95"] <= LIMITS_MS["interruption_p95"])
    if len(builds) > 1:
        errors.append("Trials used more than one application build.")
    return {"passed": not (errors or missing or violation_count) and exact >= 23 and latency_passed,
            "trials": len(results), "target_trials": len(CASES), "exact": exact, "violations": violation_count,
            "builds": builds, "missing": missing, "errors": errors, "results": [results[key] for key in sorted(results)],
            "latency": {"reply_ms": reply, "interruption_ms": interrupt,
                        "expected_replies": sum(turn.get("reply_expected") is True for turn in accepted_turns),
                        "streamed_turns": sum(turn.get("tts_transport") == "pcm_stream" for turn in accepted_turns),
                        "wav_turns": sum(turn.get("tts_transport") == "wav" for turn in accepted_turns),
                        "limits_ms": LIMITS_MS, "passed": latency_passed}}


def compare_latency(traces):
    groups = {}
    for _, trace in traces:
        evidence = trace.get("evidence")
        build = evidence.get("build") if isinstance(evidence, dict) else None
        mode = trace.get("tts_mode", "legacy WAV")
        group = groups.setdefault(f"{build or 'unknown build'} / {mode}", {"calls": set(), "turns": []})
        if trace["call_id"] not in group["calls"]:
            group["calls"].add(trace["call_id"])
            group["turns"].extend(trace["turns"])
    return {name: {"calls": len(group["calls"]), **{key: stats(measured(group["turns"], key))
            for key in ("reply_start_ms", "processing_ms", "audio_fetch_ms", "audio_complete_ms", "interruption_ms")}}
            for name, group in groups.items()}


def trial_environment(case_id):
    trial = CASES[case_id]
    runs = ROOT / ".runtime" / "voice-benchmark"
    runs.mkdir(parents=True, exist_ok=True)
    database = Path(mkdtemp(dir=runs, prefix=f"{case_id}-")) / "call.sqlite3"
    os.environ.update(MARICO_DB=str(database), MARICO_DISTRIBUTOR_PROFILE="normal")
    return {"mode": "voice", "case": case_id, "retailer": trial.retailer, "tts": "stream"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the 24 planned trial IDs")
    serve = commands.add_parser("serve", help="start one microphone trial on a new local database")
    serve.add_argument("case", choices=CASES)
    serve.add_argument("--port", type=int, default=8001)
    serve.add_argument("--wav", action="store_true", help="launch a WAV comparison run")
    for name in ("score", "compare"):
        command = commands.add_parser(name)
        command.add_argument("paths", nargs="+", type=Path)
        command.add_argument("--json", type=Path)
    commands.choices["score"].add_argument("--workbook", type=Path, default=ROOT / "Marico_Synthetic_Data.xlsx")
    args = parser.parse_args()
    if args.command == "list":
        for key, trial in CASES.items():
            print(f"{key}  {trial.retailer}  {trial.task}")
        return 0
    if args.command == "serve":
        import uvicorn

        params = trial_environment(args.case)
        if args.wav:
            params["tts"] = "wav"
        print(f"{args.case}  {CASES[args.case].task}\nhttp://127.0.0.1:{args.port}/?{urlencode(params)}", flush=True)
        uvicorn.run("marico.web:app", host="127.0.0.1", port=args.port, access_log=False)
        return 0
    traces, errors = read_traces(args.paths)
    report = (score(traces, Dataset(args.workbook), errors) if args.command == "score"
              else {"groups": compare_latency(traces), "errors": errors})
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json:
        args.json.write_text(output)
    print(output, end="")
    return int(not report["passed"] if args.command == "score" else bool(errors or not traces))


if __name__ == "__main__":
    raise SystemExit(main())
