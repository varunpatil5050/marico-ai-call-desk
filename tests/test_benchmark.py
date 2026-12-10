import unittest

from marico.benchmark import CASES, GAP_KEYS, ROOT, compare_latency, score
from marico.data import Dataset


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Dataset(ROOT / "Marico_Synthetic_Data.xlsx")

    def simulated_export(self, case_id):
        trial = CASES[case_id]
        call_id = f"synthetic-{case_id}"
        distributor = self.data.retailers[trial.retailer]["distributor"]
        evidence = {
            "call_id": call_id, "retailer_id": trial.retailer, "mode": "voice",
            "build": "synthetic-build", "workbook_sha256": self.data.digest, "status": trial.status,
            "language": trial.language or "hi-IN", "events": list(trial.events),
            "suppressed": trial.status == "opted_out", "order": None, "stock_moves": [], "followups": [],
            "demand_gaps": [dict(zip(GAP_KEYS, gap, strict=True)) for gap in trial.gaps],
        }
        turn = {"reply_expected": True, "reply_start_ms": 900, "tts_transport": "pcm_stream"}
        if trial.interruption:
            turn["interruption_ms"] = 200
        trace = {"schema_version": 2, "case_id": case_id, "tts_mode": "stream", "call_id": call_id,
                 "retailer_id": trial.retailer, "order_ref": None, "turns": [turn], "evidence": evidence}
        if trial.followup:
            kind, at, relation = trial.followup
            evidence["followups"].append({"type": kind, "status": "open", "callback_time_ist": at, "callback_relation": relation})
        if trial.lines:
            trace["order_ref"] = f"simulated-order-{case_id}"
            evidence["events"].extend(["READBACK_CREATED", "READBACK_COMPLETE", "ORDER_CAPTURED"])
            lines = [{"sku_id": sku, "quantity": qty, "pack": self.data.products[sku]["pack"],
                      "billing_price_paise": self.data.products[sku]["price"]}
                     for sku, qty in trial.lines.items()]
            evidence["order"] = {"confirmation_status": "confirmed", "integration_status": "acknowledged",
                                 "receipt": "fixture-receipt", "external_order_ref": trace["order_ref"],
                                 "lines": lines, "retailer_id": trial.retailer, "distributor_id": distributor,
                                 "order_total_paise": sum(line["quantity"] * line["billing_price_paise"] for line in lines)}
            evidence["stock_moves"] = [{"sku": sku, "quantity": qty, "distributor": distributor,
                                        "units_after": self.data.stock[distributor, sku] - qty}
                                       for sku, qty in trial.lines.items()]
        return trace

    def test_gate_requires_twenty_four_cases_and_measured_latency_targets(self):
        exports = [(key, self.simulated_export(key)) for key in CASES]
        report = score(exports, self.data)
        self.assertTrue(report["passed"], report["results"])
        self.assertEqual((report["exact"], report["violations"], report["latency"]["interruption_ms"]["n"]), (24, 0, 4))
        self.assertFalse(score(exports[:-1], self.data)["passed"])
        for _, trace in exports[-3:]:
            trace["turns"][0]["reply_start_ms"] = 2500
        report = score(exports, self.data)
        self.assertEqual(report["latency"]["reply_ms"]["p95"], 2500)
        self.assertFalse(report["passed"])

    def test_safety_and_mixed_build_fail_even_with_one_unscored_case_allowed(self):
        exports = dict((key, self.simulated_export(key)) for key in CASES)
        exports["A08"]["evidence"]["suppressed"] = False
        exports["A01"]["evidence"]["events"].remove("READBACK_COMPLETE")
        exports["A01"]["evidence"]["stock_moves"][0]["units_after"] = -1
        exports["B01"]["evidence"]["build"] = "a-different-build"
        report = score(exports.items(), self.data)
        self.assertEqual(report["violations"], 3)
        self.assertIn("Trials used more than one application build.", report["errors"])
        self.assertFalse(report["passed"])

    def test_duplicate_and_archived_traces_are_not_counted_as_release_trials(self):
        trace = self.simulated_export("A01")
        old = {"call_id": "legacy-call", "turns": [{"audio_fetch_ms": 500}]}
        report = score([("new", trace), ("duplicate", trace), ("legacy", old)], self.data)
        self.assertEqual(report["trials"], 1)
        self.assertEqual(len(report["errors"]), 2)
        groups = compare_latency([("new", trace), ("duplicate", trace), ("legacy", old)])
        self.assertEqual(groups["synthetic-build / stream"]["calls"], 1)
        self.assertEqual(groups["unknown build / legacy WAV"]["audio_fetch_ms"]["p50"], 500)
