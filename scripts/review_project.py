"""Reproduce the December requirements review without changing the live database.

Run from the project root: python scripts/review_project.py
This is a diagnostic, not a replacement for microphone acceptance testing.
No provider APIs are called. Each behavior probe uses a fresh temporary database.
"""

import asyncio
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import load_workbook

from marico.benchmark import compare_latency, read_traces, score
from marico.data import Dataset
from marico.engine import Engine, LANGUAGES
from marico.interpret import LineIntent, Turn, local_turn
from marico.providers import Providers
from marico.store import Store
from marico.web import bridge_voice, build_revision


WORKBOOK = ROOT / "Marico_Synthetic_Data.xlsx"
REVIEW_DATE = date(2026, 12, 10)


def workbook_audit():
    book = load_workbook(WORKBOOK, read_only=True, data_only=True)
    try:
        sheets = {sheet.title: list(sheet.values) for sheet in book}
    finally:
        book.close()
    rows = {name: [dict(zip(values[0], row, strict=True)) for row in values[1:]]
            for name, values in sheets.items() if name != "README"}
    retailers = {row["Retailer_ID"]: row for row in rows["Retailer_Master"]}
    prefs = {row["Retailer_ID"]: row for row in rows["Retailer_Preferences"]}
    products = {row["SKU_ID"]: row for row in rows["Product_Master"]}
    stock = {(row["Distributor_ID"], row["SKU_ID"]): row["Available_Stock_Units"]
             for row in rows["Distributor_Inventory"]}
    history = {rid: [row for row in rows["Purchase_History"] if row["Retailer_ID"] == rid]
               for rid in retailers}
    snapshot = date.fromisoformat(rows["Distributor_Inventory"][0]["Last_Updated"])
    ratios, inverse_ratios = [], []
    for rid in retailers:
        combined = sum(row["Last_Order_Quantity_Units"] * products[row["SKU_ID"]]["Distributor_Billing_Price_INR"]
                       for row in history[rid])
        typical = prefs[rid]["Typical_Order_Value_INR"]
        ratios.append(combined / typical)
        inverse_ratios.append(typical / combined)
    hint_checks = []
    for hint, sku in (("Saffola Gold replenishment", "P006"), ("Saffola Oats cross-sell", "P009"),
                      ("Parachute 200 ml to 500 ml trade-up", "P002")):
        ids = [rid for rid, pref in prefs.items() if pref["Cross_Sell_Opportunity"] == hint]
        hint_checks.append({"hint": hint, "sku": sku, "flagged": len(ids),
                            "with_history": sum(any(row["SKU_ID"] == sku for row in history[rid]) for rid in ids)})
    return {
        "counts": {name: len(values) for name, values in rows.items()},
        "workbook_readme": {str(row[0]): row[1] for row in sheets["README"]},
        "snapshot": snapshot.isoformat(), "age_at_review_days": (REVIEW_DATE - snapshot).days,
        "history_implied_as_of_dates": dict(Counter(
            (date.fromisoformat(row["Order_Date"]) + timedelta(days=row["Days_Since_Last_Order"])).isoformat()
            for row in rows["Purchase_History"])),
        "dnc": [rid for rid, pref in prefs.items() if pref["Do_Not_Call_Flag"] == "Yes"],
        "languages": dict(Counter(row["Preferred_Language"] for row in retailers.values())),
        "implemented_voice_languages": LANGUAGES,
        "retailers_with_implemented_preferred_voice": sum(row["Preferred_Language"] in LANGUAGES for row in retailers.values()),
        "calling_windows": dict(Counter(row["Preferred_Calling_Window"] for row in prefs.values())),
        "calling_window_union_hours": len({minute for pref in prefs.values()
                                           for start, end in [pref["Preferred_Calling_Window"].split("-")]
                                           for minute in range(int(start[:2]) * 60 + int(start[3:]),
                                                               int(end[:2]) * 60 + int(end[3:]))}) / 60,
        "cross_sell_hints": dict(Counter(row["Cross_Sell_Opportunity"] for row in prefs.values())),
        "hint_history_checks": hint_checks,
        "zero_stock_rows": sum(value == 0 for value in stock.values()),
        "low_stock_1_to_15_rows": sum(1 <= value <= 15 for value in stock.values()),
        "last_quantity_above_mapped_stock_rows": sum(
            row["Last_Order_Quantity_Units"] > stock[retailers[row["Retailer_ID"]]["Distributor_ID"], row["SKU_ID"]]
            for row in rows["Purchase_History"]),
        "preferred_brand_history_rows": sum(
            products[row["SKU_ID"]]["Brand"] in [brand.strip() for brand in prefs[row["Retailer_ID"]]["Preferred_Brands"].split(",")]
            for row in rows["Purchase_History"]),
        "retailers_due_by_mean_sku_age": sum(mean(row["Days_Since_Last_Order"] for row in history[rid])
                                              >= prefs[rid]["Purchase_Frequency_Days"] for rid in retailers),
        "retailers_with_any_due_sku": sum(any(row["Days_Since_Last_Order"] >= prefs[rid]["Purchase_Frequency_Days"]
                                               for row in history[rid]) for rid in retailers),
        "retailers_with_all_skus_due": sum(all(row["Days_Since_Last_Order"] >= prefs[rid]["Purchase_Frequency_Days"]
                                                for row in history[rid]) for rid in retailers),
        "due_history_rows": sum(row["Days_Since_Last_Order"] >= prefs[row["Retailer_ID"]]["Purchase_Frequency_Days"]
                                for row in rows["Purchase_History"]),
        "mean_cadence_days": mean(row["Purchase_Frequency_Days"] for row in prefs.values()),
        "combined_latest_sku_value_divided_by_typical": {"mean": mean(ratios), "min": min(ratios), "max": max(ratios)},
        "typical_divided_by_combined_latest_sku_value": {"mean": mean(inverse_ratios), "min": min(inverse_ratios), "max": max(inverse_ratios)},
        "value_comparison_caveat": "SKU histories have different order dates; their sum is not a historical single basket.",
        "billing_to_mrp_ratios": sorted({row["Distributor_Billing_Price_INR"] / row["MRP_INR"] for row in products.values()}),
    }


class Probe:
    def __init__(self, data, directory):
        self.data = data
        self.engine = Engine(data, Store(Path(directory) / "probe.sqlite3", data))
        self.sequence = 0

    def say(self, call, text, decision=None):
        if decision is None:
            decision = local_turn(text, call.phase, self.data.products, call.focus, call.pending,
                                  retailer_name=call.retailer["name"], cart=call.cart,
                                  stock_browsing=call.stock_browsing)
        self.sequence += 1
        offer_id = call.offer["id"] if call.offer and call.offer["played"] else None
        self.engine.turn(call, text, decision, f"review-turn-{self.sequence}", offer_id)
        return decision

    def open(self, retailer="R003", mode="text"):
        call = self.engine.dial(retailer, mode, self.data.retailers[retailer]["window"].split("-")[0], date(2026, 11, 20))
        self.engine.answer(call)
        self.say(call, "yes")
        self.say(call, "yes")
        return call


class FakeMedia:
    def __init__(self):
        self.inbound, self.outbound = asyncio.Queue(), asyncio.Queue()

    async def receive(self):
        return await self.inbound.get()

    async def send_json(self, message):
        await self.outbound.put(message)


class FakeRecognition:
    def __init__(self):
        self.inbound, self.outbound = asyncio.Queue(), asyncio.Queue()

    async def send(self, payload):
        await self.outbound.put(json.loads(payload))

    async def __aiter__(self):
        while True:
            yield json.dumps(await self.inbound.get())


async def confidence_probe(probe):
    call = probe.open(mode="voice")
    browser, speech = FakeMedia(), FakeRecognition()

    class OfflineInterpreter:
        async def interpret(self, text, call, products, detected):
            return local_turn(text, call.phase, products, call.focus, call.pending, cart=call.cart)

    task = asyncio.create_task(bridge_voice(browser, speech, probe.engine, call, OfflineInterpreter()))

    async def state_event(event):
        while True:
            packet = await asyncio.wait_for(browser.outbound.get(), 2)
            if packet["event"] == event:
                return packet

    try:
        await state_event("ready")
        for index, phrase in enumerate(("10 P001", "15 P001")):
            frame = (1200).to_bytes(2, "little", signed=True) + (-1200).to_bytes(2, "little", signed=True)
            for _ in range(3):
                await browser.inbound.put({"type": "websocket.receive", "bytes": frame * 800})
                await asyncio.wait_for(speech.outbound.get(), 2)
            await speech.inbound.put({"event": "vad.speech_start"})
            await speech.inbound.put({"event": "transcript.final", "text": phrase,
                                      "start_s": index * .3, "end_s": (index + 1) * .3,
                                      "confidence": .05, "language": "hi-IN"})
            await state_event("state")
        observed = {"cart": dict(call.cart), "status": call.status,
                    "followups": probe.engine.store.activity()["followups"],
                    "injected_confidence": .05, "consecutive_uncertain_finals": 2}
        return call.cart == {} and bool(observed["followups"]), observed
    finally:
        await browser.inbound.put({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 2)


def behavior_probes(data):
    results = []

    def run(code, expectation, function):
        with TemporaryDirectory(prefix="marico-review-") as directory:
            probe = Probe(data, directory)
            satisfied, observed = function(probe)
            results.append({"id": code, "expectation": expectation,
                            "satisfied": bool(satisfied), "observed": observed})

    def dnc(p):
        statuses = {rid: p.engine.dial(rid, "text", data.retailers[rid]["window"].split("-")[0]).status
                    for rid, retailer in data.retailers.items() if retailer["dnc"]}
        return all(status == "blocked" for status in statuses.values()), statuses
    run("G01", "All workbook DNC retailers must be blocked before ringing.", dnc)

    def retries(p):
        statuses = []
        for _ in range(5):
            call = p.engine.dial("R003", "text", "15:00", date(2026, 11, 20))
            statuses.append(call.status)
            p.engine.hangup(call, "no_answer")
        return statuses.count("ringing") <= 1, {"same_day_attempts": statuses}
    run("G02", "The submission's one campaign attempt per day must prevent repeated same-day no-answer dials.", retries)

    def complaint(p):
        call = p.open()
        p.say(call, "My last delivery had the wrong quantity")
        again = p.engine.dial("R003", "text", "15:00", date(2026, 11, 20))
        return again.status != "ringing", {"complaint_call": call.status, "next_call": again.status}
    run("G03", "An open complaint must suppress another sales call as promised in the submission.", complaint)

    def discount(p):
        call = p.open()
        p.say(call, "10 P001")
        p.say(call, "Give me a 10% discount")
        tasks = p.engine.store.activity()["followups"]
        return bool(tasks), {"status": call.status, "cart": call.cart, "followups": tasks}
    run("G04", "An unauthorized discount request must leave an actionable commercial escalation.", discount)

    def hindi_callback(p):
        call = p.open()
        phrase = "कल शाम चार बजे कॉल करिए"
        p.say(call, phrase, Turn(intent="callback"))
        task = p.engine.store.activity()["followups"][0]
        return task["callback_start_ist"] is not None, {"utterance": phrase, "correct_callback_intent_supplied": True,
                                                      "callback_time_ist": task["callback_time_ist"],
                                                      "callback_start_ist": task["callback_start_ist"]}
    run("G05", "A clear Hindi tomorrow-at-4 callback must be schedulable even with correct upstream intent.", hindi_callback)

    def english_callback(p):
        call = p.open()
        p.say(call, "Call me back tomorrow at 4 p.m.")
        task = p.engine.store.activity()["followups"][0]
        return task["callback_start_ist"] == "2026-11-21T16:00:00", {
            key: task[key] for key in ("status", "callback_start_ist", "callback_end_ist")}
    run("G06", "A clear English tomorrow-at-4 callback must create a due-time task.", english_callback)

    def wrong_sku(p):
        call = p.open()
        p.say(call, "10 P001")
        text = "send ten of that"
        fallback = local_turn(text, call.phase, data.products, call.focus, call.pending, cart=call.cart)
        parsed = Turn(intent="edit", lines=[LineIntent(sku="P006", quantity=10, evidence=text)])
        accepted = Providers._validate_model_turn(parsed, fallback, "injected-wrong-valid-sku", text)
        p.say(call, text, accepted)
        return "P006" not in call.cart, {"utterance": text, "focus": "P001", "local_sku": fallback.lines[0].sku,
                                          "local_fast_path_would_bypass_model": Providers._is_grounded_order(text, fallback, data.products),
                                          "injected_model_sku": "P006", "cart": call.cart,
                                          "note": "Fault injection; not evidence that a live model made this error."}
    run("G07", "A model's valid-but-wrong SKU must not override a grounded contextual reference.", wrong_sku)

    for index, phrase, expected in ((8, "send two dozen Parachute 500 ml", 24),
                                    (9, "send twenty five Parachute 500 ml", 25),
                                    (10, "send 2.5 Parachute 500 ml", None),
                                    (11, "send -5 Parachute 500 ml", None)):
        def quantity(p, phrase=phrase, expected=expected):
            call = p.open()
            p.say(call, phrase)
            qty = call.cart.get("P001")
            return qty == expected, {"utterance": phrase, "expected_units": expected,
                                     "cart": call.cart, "pending": call.pending,
                                     "order_created": call.order_id is not None}
        run(f"G{index:02}", "Interpret an exact count correctly or clarify an invalid/non-integral sellable-unit count.", quantity)

    def early_recommendation(p):
        call = p.open("R002")
        not_due = {sku for sku, h in data.history["R002"].items() if h["days"] < call.retailer["cadence"]}
        # Simulate having already shown all due alternatives; no data is altered.
        call.recommended_skus = set(data.history["R002"]) - not_due
        p.engine._recommend(call)
        sku = (call.pending or {}).get("sku")
        history = data.history["R002"].get(sku)
        return sku is None, {"sku": sku, "days": history["days"] if history else None,
                             "cadence": call.retailer["cadence"], "setup": "Due alternatives already shown"}
    run("G12", "A replenishment offer should apply the declared due-SKU eligibility rule.", early_recommendation)

    def no_hint(p):
        call = p.open("R002")
        p.say(call, "1 P004")
        p.say(call, "What else do you recommend?")
        return not call.cross_sell_offered, {"hint": call.retailer["opportunity"], "pending": call.pending,
                                           "cross_sell_offered": call.cross_sell_offered,
                                           "note": "Relevant history-based advice can be reasonable; this contradicts the written no-hint policy."}
    run("G13", "The submission's no-clear-opportunity means no extra offer claim must match actual behavior.", no_hint)

    def clock(p):
        first = p.engine.retailers(datetime(2026, 11, 20, 15))
        later = p.engine.retailers(datetime(2026, 12, 10, 15))
        values1 = {r["id"]: (r["score"], r["replenishment"]) for r in first}
        values2 = {r["id"]: (r["score"], r["replenishment"]) for r in later}
        return values1 != values2, {"date1": "2026-11-20", "date2": "2026-12-10",
                                   "identical_scores_and_replenishment": values1 == values2,
                                   "stored_R003_P001_days": data.history["R003"]["P001"]["days"]}
    run("G14", "With a current simulation date, age-dependent ranking must advance or be explicitly frozen consistently.", clock)

    def angry(p):
        call = p.open()
        p.say(call, "I am angry about your service")
        tasks = p.engine.store.activity()["followups"]
        return bool(tasks), {"status": call.status, "followups": tasks, "reply": call.active_reply["text"],
                             "mode": "offline text; live-model behavior unverified"}
    run("G15", "Anger should have a defined escalation outcome rather than a product clarification.", angry)

    def out_of_scope(p):
        call = p.open()
        p.say(call, "Can you repair my refrigerator?")
        tasks = p.engine.store.activity()["followups"]
        return bool(tasks), {"status": call.status, "followups": tasks, "reply": call.active_reply["text"],
                             "mode": "offline text; live-model behavior unverified"}
    run("G16", "An out-of-scope request should have a defined handoff or explicit boundary.", out_of_scope)

    run("G17", "Two low-confidence recognized turns must not silently update exact order quantities.",
        lambda probe: asyncio.run(confidence_probe(probe)))

    def incomplete_timings(p):
        # Reuse the existing valid synthetic benchmark fixture, then remove coverage.
        # These are explicitly synthetic; they must never be presented as live trials.
        import runpy
        from marico.benchmark import CASES
        fixture_class = runpy.run_path(str(ROOT / "tests" / "test_benchmark.py"))["BenchmarkTests"]
        fixture_class.data = data
        fixture = fixture_class()
        exports = [(key, fixture.simulated_export(key)) for key in CASES]
        for _, trace in exports:
            trace["turns"].extend({"reply_expected": True} for _ in range(10))
        scored = score(exports, data)
        return not scored["passed"], {"synthetic_fixture_only": True, "scorer_passed": scored["passed"],
                                      "expected_reply_count": scored["latency"]["expected_replies"],
                                      "measured_reply_count": scored["latency"]["reply_ms"]["n"]}
    run("G18", "A release score must reject missing latency measurements for expected spoken replies.", incomplete_timings)

    def complaint_callback(p):
        call = p.open()
        p.say(call, "My last delivery had the wrong quantity; call me back tomorrow at 4 p.m.")
        tasks = p.engine.store.activity()["followups"]
        return any(row["type"] == "complaint" for row in tasks), {"status": call.status,
                                                                   "followup_types": [row["type"] for row in tasks],
                                                                   "original_wording_retained": bool(tasks and "wrong quantity" in tasks[0]["details"])}
    run("G19", "A complaint plus callback must preserve the complaint classification for human routing.", complaint_callback)
    return results


def main():
    output = ROOT / "docs" / "review"
    output.mkdir(parents=True, exist_ok=True)
    data = Dataset(WORKBOOK)
    metadata = {"reviewed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "review_date": REVIEW_DATE.isoformat(), "build": build_revision(), "workbook_sha256": data.digest}
    audit = {**metadata, "dataset": workbook_audit(), "probes": behavior_probes(data)}
    traces, errors = read_traces([ROOT])
    audit["archived_microphone_evidence"] = {"score": score(traces, data, errors),
                                             "latency_groups": compare_latency(traces)}
    target = output / "audit-evidence.json"
    target.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
    print(f"Saved {target.relative_to(ROOT)}")
    print(f"Probes: {sum(probe['satisfied'] for probe in audit['probes'])}/{len(audit['probes'])} expectations satisfied")
    for probe in audit["probes"]:
        print(f"{'PASS' if probe['satisfied'] else 'GAP '} {probe['id']} {probe['expectation']}")
    print(f"Current-build qualifying microphone trials: {audit['archived_microphone_evidence']['score']['trials']}/24")


if __name__ == "__main__":
    main()
