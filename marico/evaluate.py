"""Replay the workbook and brief scenarios against the offline call desk."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from .data import Dataset
from .web import ROOT, create_app


@dataclass(frozen=True)
class Step:
    text: str
    cart: dict[str, int] | None = None
    reply_contains: str | None = None
    readback: bool | None = None


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    steps: tuple
    retailer: str = "R003"
    start: str = "shop"
    status: str = "active"
    total_paise: int | None = None
    evidence: tuple[str, ...] = ()
    callback_time: tuple[str, str] | None = None
    forbid_reply: str | None = None


READ_BACK = Step("read back", readback=True)
YES = Step("yes")
REPLAY_CASES = (
    Scenario("CS01", "Interested retailer", (Step("15 P001 and 10 P006", {"P001": 15, "P006": 10}), READ_BACK, YES),
             status="confirmed", total_paise=432000),
    Scenario("CS02", "Busy retailer", (Step("I'm busy, please call me back after 5 PM"),), start="availability",
             status="callback", callback_time=("17:00", "after")),
    Scenario("CS03", "Out-of-stock SKU", (Step("10 P002", {}, "Aloe Vera"), Step("हाँ", {"P005": 10}), READ_BACK, YES),
             retailer="R064", status="confirmed", total_paise=100000, evidence=("STOCK_LIMIT",)),
    Scenario("CS04", "Quantity changed", (Step("10 P001"), Step("make it 15", {"P001": 15}), READ_BACK, YES),
             status="confirmed", total_paise=264000),
    Scenario("CS05", "Hindi to English", (Step("पैराशूट 500 एमएल के दस पीस दीजिए"),
             Step("Can we speak in English?", {"P001": 10}, "continue in English"), Step("make it 12", {"P001": 12})),
             evidence=("LANGUAGE_SWITCH",)),
    Scenario("CS06", "Previous order complaint", (Step("My last order arrived with the wrong quantity"),), status="complaint"),
    Scenario("CS07", "Two boxes", (Step("two boxes of Parachute 500 ml", {}, "बॉक्स"),
             Step("6 pieces per box", {"P001": 12}), READ_BACK, YES), status="confirmed", total_paise=211200),
    Scenario("CS08", "Unauthorised discount", (Step("10 P001"), Step("Give me a 10% discount", {"P001": 10}, "बिलिंग"),
             READ_BACK, YES), status="confirmed", total_paise=176000),
    Scenario("CS09", "Declines to order", (Step("No thanks, I'm stocked up."),), status="declined", forbid_reply="ऑर्डर"),
    Scenario("CS10", "Wants a representative", (Step("I want to speak to a sales representative"),), status="human"),
    Scenario("CS11", "Ambiguous quantity", (Step("Send a few more Parachute 500 ml than last time", {}, "कितने पीस"),
             Step("read back", {}, readback=False))),
    Scenario("CS12", "Small Parachute bottle", (Step("Parachute small bottle", {}, "कौन-सा पैक"), Step("200 ml", {}, "कितने पीस"),
             Step("10 units", {"P002": 10}), READ_BACK, YES), status="confirmed", total_paise=84000),
    Scenario("CS13", "Stock constraint", (Step("14 packets of Saffola Oats 500 g", {}, "8"), Step("yes", {"P009": 8}),
             READ_BACK, YES), retailer="R064", status="confirmed", total_paise=121600, evidence=("STOCK_LIMIT",)),
    Scenario("CS14", "Contextual cross-sell and refusal", (Step("10 P001"),
             Step("What else do you recommend?", {"P001": 10}, "Saffola Gold"), Step("No, thanks.", {"P001": 10}),
             READ_BACK, YES), retailer="R064", status="confirmed", total_paise=176000, evidence=("REPLENISHMENT", "SUGGESTION_DECLINED")),
    Scenario("CS15", "Wrong retailer", (Step("This is not the named retailer", {}),), start="identity",
             status="wrong_person", forbid_reply="Parachute"),
    Scenario("CS16", "Do not call again", (Step("Don't call again", {}),), status="opted_out", evidence=("DNC_SET",)),
    Scenario("CS17", "Corrected read-back", (Step("10 P001"), READ_BACK, Step("Yes but make it 15", {"P001": 15}, readback=False),
             READ_BACK, YES), status="confirmed", total_paise=264000, evidence=("READBACK_INVALIDATED",)),
    Scenario("CS18", "Unclear request", (Step("Uh, the blue one, maybe", {}, "कौन-सा"), Step("read back", {}, readback=False))),
    Scenario("CS19", "Competitor promotion", (Step("We're stocked up, but a competitor is offering a promotion", {}),), status="insight"),
    Scenario("B01", "Surprise: language switch", (Step("पैराशूट 500 एमएल के पाँच पीस दीजिए"),
             Step("English mein baat kijiye", {"P001": 5}, "continue in English"), READ_BACK, YES),
             status="confirmed", total_paise=88000, evidence=("LANGUAGE_SWITCH",)),
    Scenario("B02", "Surprise: out of stock", (Step("Give me 12 Parachute 200 ml", {}, "स्टॉक में नहीं"),
             Step("skip item", {}, readback=False)), retailer="R064", evidence=("STOCK_LIMIT",)),
    Scenario("B03", "Surprise: previous order complaint", (Step("My last delivery had the wrong quantity", {}),), status="complaint"),
    Scenario("B04", "Surprise: change quantity midway", (Step("12 P001"), Step("Actually make that seven", {"P001": 7}),
             READ_BACK, YES), status="confirmed", total_paise=123200),
    Scenario("B05", "Surprise: 10 boxes instead of 10 pieces", (Step("10 boxes of P001", {}, "बॉक्स"), Step("10", {}, "बॉक्स"),
             Step("10 pieces", {"P001": 10}), READ_BACK, YES), status="confirmed", total_paise=176000),
    Scenario("B06", "Surprise: declines order and agrees to callback", (Step("No order today, but can you call me back at 4 p.m.?", {}),),
             status="callback", callback_time=("16:00", "at")),
    Scenario("TA01", "Tamil: equivalent in-stock packs", (Step("Parachute Oru Litar Onnuvenam.", {}, "500 ml"),
             Step("சாரி.", {}, "2 பீஸ்", readback=False), Step("Order ஐ solve-ங்க.", {}, "2 பீஸ்", readback=False),
             Step("ஆம்", {"P001": 2}), Step("Order ஐ சோலுங்கா.", readback=True), Step("ஆம்")),
             retailer="R031", status="confirmed", total_paise=35200, evidence=("STOCK_LIMIT",)),
)


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run_case(case, workbook, dial_time):
    with TemporaryDirectory() as directory:
        with TestClient(create_app(Path(directory) / "replay.sqlite3", workbook,
                                   distributor_profile="normal", allow_text_calls=True)) as client:
            headers = {}

            def post(route, body):
                response = client.post(route, headers=headers, json=body)
                check(response.status_code == 200, f"{route}: {response.status_code} {response.text}")
                return response.json()

            dial = {"retailer_id": case.retailer, "simulated_time": dial_time, "mode": "text"}
            call = post("/api/calls", dial)
            check(call["status"] == "ringing", f"dial status: {call['status']}")
            route = f"/api/calls/{call['id']}"
            headers["X-Call-Token"] = call["token"]
            post(route + "/answer", {})
            consent = Step("ஆம்") if call["language"] == "ta-IN" else YES
            setup = {"identity": (), "availability": (consent,), "shop": (consent, consent)}[case.start]
            steps = (*setup, *case.steps)
            tested_replies = []
            for index, step in enumerate(steps, start=1):
                state = post(route + "/turn", {"text": step.text, "turn_id": f"replay-{index:03d}"})
                if index > len(setup) and state["reply"]:
                    tested_replies.append(state["reply"]["text"])
                if index < len(steps):
                    check(state["order"] is None, f"unexpected order before step {index + 1}")
                if step.cart is not None:
                    cart = {line["sku_id"]: line["quantity"] for line in state["lines"]}
                    check(cart == step.cart, f"step {index} cart: got {cart}, expected {step.cart}")
                if step.reply_contains:
                    check(step.reply_contains in (state["reply"] or {}).get("text", ""),
                          f"step {index}: expected reply to mention {step.reply_contains!r}")
                if step.readback is not None:
                    check(bool(state["offer"]) == step.readback, f"step {index}: wrong read-back state")
                    if step.readback:
                        marker = post(route + "/readback-shown", {"generation": state["offer"]["generation"]})
                        check(marker["accepted"], f"step {index}: read-back marker rejected")

            check(state["status"] == case.status, f"final status: got {state['status']}, expected {case.status}")
            codes = [event["code"] for event in state["trace"]]
            for code in case.evidence:
                check(codes.count(code) == 1, f"expected one {code} event, saw {codes.count(code)}")
            if case.forbid_reply:
                check(not any(case.forbid_reply in reply for reply in tested_replies),
                      f"agent disclosed or pitched {case.forbid_reply!r}")
            if case.status == "opted_out":
                check(post("/api/calls", dial)["status"] == "blocked", "opt-out did not block redispatch")

            store = client.app.state.engine.store
            store.deliver_pending()
            activity = client.get("/api/activity").json()
            order = state["order"]
            followup = None
            check(len(activity["orders"]) == (1 if case.total_paise is not None else 0), "wrong number of persisted orders")
            if case.total_paise is not None:
                check(order and order["order_total_paise"] == case.total_paise, f"expected total {case.total_paise} paise")
                persisted = client.get(f"/api/orders/{order['external_order_ref']}").json()
                check(persisted["integration_status"] == "acknowledged" and persisted["receipt"], "missing distributor acknowledgement")
                with store.connection() as db:
                    check(db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 1, "expected one outbox event")
            if case.status in {"callback", "complaint", "human", "insight"}:
                tasks = activity["followups"]
                check(len(tasks) == 1 and tasks[0]["type"] == case.status and tasks[0]["status"] == "open", "missing follow-up")
                check(tasks[0]["details"] == case.steps[-1].text, "follow-up lost the retailer's wording")
                followup = {key: tasks[0][key] for key in ("type", "status", "callback_time_ist", "callback_relation")}
                if case.callback_time:
                    check((tasks[0]["callback_time_ist"], tasks[0]["callback_relation"]) == case.callback_time,
                          f"callback time did not match {case.callback_time}")
            return {"status": state["status"], "order_total_paise": order["order_total_paise"] if order else None,
                    "cart": {line["sku_id"]: line["quantity"] for line in state["lines"]},
                    "demand_gaps": [{key: gap[key] for key in ("sku", "requested", "available", "selected_original",
                                                              "substitute_sku", "substitute_units")}
                                    for gap in state["gaps"]],
                    "followup": followup, "trace": codes, "language": state["language"]}


def evaluate(workbook):
    dataset = Dataset(workbook)
    check({case.id for case in REPLAY_CASES if case.id.startswith("CS")} == dataset.scenarios.keys(),
          "scenario IDs differ from the workbook")
    results = []
    for case in REPLAY_CASES:
        outcome = {"id": case.id, "name": case.name, "retailer": case.retailer}
        try:
            result = run_case(case, workbook, dataset.retailers[case.retailer]["window"].split("-")[0])
            outcome.update(passed=True, **result)
        except Exception as error:
            outcome.update(passed=False, problem=f"{type(error).__name__}: {error}")
        results.append(outcome)
    return {"mode": "offline typed transcript replay", "workbook_sha256": dataset.digest,
            "passed": sum(item["passed"] for item in results), "total": len(results), "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", default=ROOT / "Marico_Synthetic_Data.xlsx", type=Path)
    parser.add_argument("--json", type=Path, help="Save the full result as JSON")
    args = parser.parse_args()
    report = evaluate(args.workbook)
    for item in report["cases"]:
        print(f"{'PASS' if item['passed'] else 'FAIL'}  {item['id']}  {item['name']}")
        if not item["passed"]:
            print(f"      {item['problem']}")
    print(f"{report['passed']}/{report['total']} passed ({report['mode']})")
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(report["passed"] != report["total"])


if __name__ == "__main__":
    raise SystemExit(main())
