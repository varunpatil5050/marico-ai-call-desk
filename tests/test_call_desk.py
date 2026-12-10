import asyncio
import base64
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from socket import gaierror
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

from marico.data import Dataset
from marico.engine import Engine
from marico.interpret import Turn, local_turn
from marico.providers import ProviderError, Providers
from marico.store import RuleViolation, Store
from marico.web import bridge_voice, create_app, stream_reply


WORKBOOK = Path(__file__).resolve().parents[1] / "Marico_Synthetic_Data.xlsx"


class SimulatedProviders:
    sarvam = ""
    gemini = ""
    voice_ready = False
    openai_configured = False
    conversation_configured = False


class DisconnectedSpeechProvider(SimulatedProviders):
    voice_ready = True

    def __init__(self, error=None):
        self.error = error or OSError("private upstream details")

    @asynccontextmanager
    async def connect_stt(self, language, retailer_name):
        raise self.error
        yield


class CallDeskTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        client = TestClient(create_app(self.path, WORKBOOK, SimulatedProviders(), allow_text_calls=True))
        self.client = client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        self.app = client.app
        self.turn_number = 0

    def test_voice_start_failure_is_reported_and_closes_the_call(self):
        self.app.state.providers = DisconnectedSpeechProvider()
        call = self.dial(mode="voice")
        self.answer()
        with self.client.websocket_connect(f"{self.route}/voice?token={call['token']}") as socket:
            self.assertEqual(socket.receive_json(), {
                "event": "voice_error", "message": "The server could not connect to speech recognition.",
            })
            self.assertEqual(socket.receive()["code"], 1011)
        saved = self.client.get(self.route, headers=self.headers).json()
        self.assertEqual(saved["status"], "interrupted")
        self.assertIn("VOICE_ERROR", {event["code"] for event in saved["trace"]})
        self.assertIsNone(saved["order"])

    def test_unresolvable_voice_host_explains_terminal_recovery(self):
        self.app.state.providers = DisconnectedSpeechProvider(gaierror(8, "private resolver details"))
        call = self.dial(mode="voice")
        self.answer()
        with self.client.websocket_connect(f"{self.route}/voice?token={call['token']}") as socket:
            event = socket.receive_json()
            self.assertEqual(event["event"], "voice_error")
            self.assertIn("cannot resolve the Sarvam speech service", event["message"])
            self.assertNotIn("resolver details", event["message"])
            self.assertEqual(socket.receive()["code"], 1011)
        saved = self.client.get(self.route, headers=self.headers).json()
        self.assertEqual(saved["status"], "interrupted")
        self.assertIn("VOICE_ERROR", {event["code"] for event in saved["trace"]})
        self.assertIsNone(saved["order"])

    def test_voice_reconnect_retains_cart_and_requires_a_new_readback(self):
        first, second = FakeSarvam(), FakeSarvam()
        self.app.state.providers = FakeVoiceProvider(first, second)
        session = self.dial(mode="voice")
        self.answer()
        engine = self.app.state.engine
        call = engine.get(session["id"], session["token"])
        for index, phrase in enumerate(("yes", "yes", "14 P001", "read back")):
            engine.turn(call, phrase, local_turn(phrase, call.phase, engine.data.products), f"fixture-{index}")
        old_generation = call.offer["generation"]
        call.provided_audio.add(old_generation)
        pcm = b"\xb0\x04\x50\xfb" * 800

        async def next_provider_input():
            return await asyncio.wait_for(second.outbound.get(), 2)

        with self.client.websocket_connect(f"{self.route}/voice?token={session['token']}") as socket:
            self.assertEqual(socket.receive_json()["event"], "ready")
            for kind in ("playing", "played"):
                socket.send_json({"event": kind, "generation": old_generation})
            self.assertTrue(socket.receive_json()["call"]["offer"]["played"])
            self.client.portal.call(first.inbound.put, {"event": "error", "is_fatal": True, "status_code": 500})
            self.assertEqual(socket.receive_json()["event"], "speech_reconnecting")
            socket.send_bytes(bytes(3200))
            socket.send_text("audio_paused")

            ready = socket.receive_json()
            self.assertEqual(ready["event"], "ready")
            self.assertEqual(ready["call"]["id"], session["id"])
            self.assertEqual(ready["call"]["status"], "active")
            self.assertEqual(ready["call"]["lines"][0]["quantity"], 14)
            self.assertIsNone(ready["call"]["order"])
            new_generation = ready["call"]["offer"]["generation"]
            self.assertNotEqual(new_generation, old_generation)
            self.assertFalse(ready["call"]["offer"]["played"])
            self.assertIn("VOICE_RECONNECTED", {entry["code"] for entry in ready["call"]["trace"]})

            for kind in ("playing", "played"):
                socket.send_json({"event": kind, "generation": old_generation})
            call.provided_audio.add(new_generation)
            for kind in ("playing", "played"):
                socket.send_json({"event": kind, "generation": new_generation})
            self.assertEqual(socket.receive_json()["call"]["offer"]["generation"], new_generation)
            for _ in range(3):
                socket.send_bytes(pcm)
                self.assertEqual(base64.b64decode(self.client.portal.call(next_provider_input)["audio"]), pcm)
            self.client.portal.call(second.inbound.put, {"event": "vad.speech_start"})
            self.client.portal.call(second.inbound.put, {
                "event": "transcript.final", "text": "My order is done.", "start_s": 0.1, "end_s": 0.3,
            })
            self.assertEqual(socket.receive_json()["event"], "interrupt")
            self.assertEqual(socket.receive_json()["event"], "transcript_final")
            confirmed = socket.receive_json()["call"]
            self.assertEqual(confirmed["status"], "confirmed")
            self.assertEqual(confirmed["order"]["order_total_paise"], 246400)
            socket.close()
            self.assertEqual(self.client.portal.call(next_provider_input)["event"], "end")

    def test_voice_reports_subscription_failure_without_reconnecting(self):
        stream = FakeSarvam()
        self.app.state.providers = FakeVoiceProvider(stream)
        session = self.dial(mode="voice")
        self.answer()
        with self.client.websocket_connect(f"{self.route}/voice?token={session['token']}") as socket:
            self.assertEqual(socket.receive_json()["event"], "ready")
            self.client.portal.call(stream.inbound.put, {
                "event": "error", "is_fatal": True, "code": "invalid_subscription_key", "message": "private value",
            })
            self.assertEqual(socket.receive_json(), {
                "event": "voice_error", "message": "Sarvam rejected the speech API key or account access.",
            })
            self.assertEqual(socket.receive()["code"], 1011)

    def dial(self, retailer="R003", local_time="15:00", mode="text", *, simulated_date=None):
        response = self.client.post("/api/calls", json={
            "retailer_id": retailer, "mode": mode, "simulated_time": local_time, "simulated_date": simulated_date,
        })
        self.assertEqual(response.status_code, 200, response.text)
        call = response.json()
        self.route = f"/api/calls/{call['id']}"
        self.headers = {"X-Call-Token": call["token"]}
        self.id = call["id"]
        return call

    def utter(self, text, turn_id=None):
        self.turn_number += 1
        response = self.client.post(self.route + "/turn", headers=self.headers, json={
            "text": text, "turn_id": turn_id or f"test-turn-{self.turn_number}",
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def answer(self):
        response = self.client.post(self.route + "/answer", headers=self.headers, json={})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def open_shop(self, retailer="R003", local_time="15:00"):
        self.dial(retailer, local_time)
        self.answer()
        self.utter("yes")
        self.utter("yes")

    def marker(self, summary):
        response = self.client.post(self.route + "/readback-shown", headers=self.headers, json={
            "generation": summary["offer"]["generation"],
        })
        self.assertEqual(response.status_code, 200)
        return response.json()["accepted"]

    def test_bootstrap_and_browser_assets(self):
        for url in ("/", "/assets/app.js", "/assets/style.css", "/assets/pcm.js"):
            self.assertEqual(self.client.get(url).status_code, 200)
        data = self.client.get("/api/bootstrap").json()
        self.assertEqual(data["snapshot"], "2026-11-20")
        self.assertEqual(data["counts"]["Distributor_Inventory"], 200)
        self.assertEqual(data["counts"]["Call_Scenarios"], 19)
        self.assertEqual(len(data["retailers"]), 100)
        self.assertFalse(data["providers"]["voice_configured"])

    def test_default_call_desk_has_only_microphone_calls(self):
        providers = SimulatedProviders()
        providers.voice_ready = True
        with TestClient(create_app(self.path.with_name("voice-only.sqlite3"), WORKBOOK, providers)) as client:
            dial = {"retailer_id": "R003", "simulated_time": "15:00"}
            for mode in ("text", "ai_text"):
                rejected = client.post("/api/calls", json={**dial, "mode": mode})
                self.assertEqual(rejected.status_code, 409)
            response = client.post("/api/calls", json=dial)
            self.assertEqual(response.status_code, 200, response.text)
            call = response.json()
            self.assertEqual((call["mode"], call["status"]), ("voice", "ringing"))
            text_turn = client.post(f"/api/calls/{call['id']}/turn", json={"text": "yes", "turn_id": "ignored-input"})
            self.assertEqual(text_turn.status_code, 404)
            page = client.get("/").text
            self.assertIn('id="transcript"', page)
            self.assertIn('id="voice-actions"', page)
            self.assertNotIn('id="typed"', page)
            self.assertNotIn('id="mode"', page)

    def test_no_more_items_starts_readback_and_requires_a_separate_confirmation(self):
        self.open_shop()
        added = self.utter("14 P001")
        self.assertTrue(added["reply"]["text"].endswith("और कुछ चाहिए?"))
        review = self.utter("नहीं।")
        self.assertEqual(review["offer"]["total"], 246400)
        self.assertIsNone(review["order"])
        self.assertTrue(self.marker(review))
        confirmed = self.utter("हाँ।")
        self.assertEqual(confirmed["order"]["order_total_paise"], 246400)

    def test_pack_selection_captures_quantity_in_the_same_reply(self):
        for quantity, unit in ((50, "pack"), (40, "packets"), (40, "units"), (40, "pieces"), (40, "पैकेट")):
            with self.subTest(unit=unit):
                self.open_shop()
                choice = self.utter("Saffola Oats.")
                self.assertIn("Saffola Oats 1 kg", choice["reply"]["text"])
                result = self.utter(f"1 kg के {quantity} {unit} दे दीजिए।")
                if quantity == 50:
                    self.assertIn("43", result["reply"]["text"])
                    result = self.utter("हाँ।")
                    quantity = 43
                self.assertEqual([(item["sku_id"], item["quantity"]) for item in result["lines"]], [("P010", quantity)])
                self.assertTrue(result["reply"]["text"].endswith("और कुछ चाहिए?"))
                self.client.post(self.route + "/hangup", headers=self.headers, json={})

    def test_done_with_open_stock_offer_reads_back_only_the_existing_cart(self):
        self.open_shop("R064", "10:00")
        self.utter("14 P001")
        offered = self.utter("10 P002")
        self.assertIn("Aloe Vera", offered["reply"]["text"])

        review = self.utter("I’m done, thanks.")
        self.assertEqual(review["offer"]["total"], 246400)
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in review["lines"]], [("P001", 14)])
        self.assertIsNone(review["order"])
        self.assertTrue(self.marker(review))
        confirmed = self.utter("हाँ।")
        self.assertEqual(confirmed["order"]["order_total_paise"], 246400)

    def test_done_with_empty_cart_ends_the_call(self):
        self.open_shop()
        finished = self.utter("I'm done. Thank you.")
        self.assertEqual(finished["status"], "declined")
        self.assertIsNone(finished["offer"])
        self.assertIsNone(finished["order"])

    def test_hindi_and_hinglish_wrap_up_with_an_unfinished_pack_choice(self):
        for phrase in ("नहीं धन्यवाद आपका।", "नहीं हो गया order.", "हो गया order.",
                       "मेरा order हो गया है जी।", "aur kuch nahi chahiye",
                       "I got everything I need, I don't need anything else."):
            with self.subTest(phrase=phrase):
                self.open_shop()
                self.utter("14 P001")
                pending = self.utter("10 Saffola Gold")
                self.assertIn("5 litre", pending["reply"]["text"])

                review = self.utter(phrase)
                self.assertEqual(review["offer"]["total"], 246400)
                self.assertIn("अधूरी जानकारी वाला सामान शामिल नहीं किया है", review["reply"]["text"])
                self.assertEqual([(line["sku_id"], line["quantity"]) for line in review["lines"]], [("P001", 14)])
                self.assertIsNone(review["order"])
                self.assertTrue(self.marker(review))
                reminder = self.utter("नहीं हो गया order.")
                self.assertEqual(reminder["offer"]["generation"], review["offer"]["generation"])
                self.assertEqual(reminder["reply"]["text"], "क्या यही ऑर्डर लगा दूँ? हाँ या नहीं बताइए।")
                self.assertIsNone(reminder["order"])
                confirmed = self.utter("हाँ ऑर्डर कर दीजिए।")
                order = confirmed["order"]
                self.assertEqual(order["order_total_paise"], 246400)
                self.assertIn("धन्यवाद", confirmed["reply"]["text"])
                bill = self.client.get(f"/orders/{order['external_order_ref']}/bill")
                self.assertEqual(bill.status_code, 200)
                self.assertIn("2,464", bill.text)
                self.assertFalse(self.client.get("/api/activity").json()["followups"])

    def test_unclear_request_with_a_draft_offers_to_read_back_existing_items(self):
        self.open_shop()
        self.utter("14 P001")
        self.utter("I already told you")
        recovery = self.utter("I already told you")
        self.assertIn("ऑर्डर सुनाऊँ?", recovery["reply"]["text"])
        self.assertIsNone(recovery["offer"])
        review = self.utter("हाँ।")
        self.assertEqual(review["offer"]["total"], 246400)
        self.assertIsNone(review["order"])
        self.assertFalse(self.client.get("/api/activity").json()["followups"])

    def test_polite_no_after_readback_ends_without_placing_the_order(self):
        self.open_shop()
        self.utter("14 P001")
        self.assertTrue(self.marker(self.utter("read back")))

        closed = self.utter("नहीं धन्यवाद आपका।")
        self.assertEqual(closed["status"], "declined")
        self.assertEqual(closed["reply"]["text"], "कोई बात नहीं। आपका धन्यवाद।")
        self.assertIsNone(closed["order"])

    def test_openai_only_rehearsal_uses_structured_responses(self):
        providers = Providers()
        providers.openai, providers.openai_model = "test-only-openai-key", "gpt-5.4-mini"
        providers.sarvam, providers.gemini = "", ""
        self.app.state.providers = providers
        flags = self.client.get("/api/bootstrap").json()["providers"]
        self.assertTrue(flags["openai_configured"])
        self.assertTrue(flags["conversation_configured"])
        self.assertFalse(flags["voice_configured"])
        self.assertNotIn(providers.openai, json.dumps(flags))
        url = "https://api.openai.com/v1/responses"
        model_turn = {"intent": "answer", "language": None, "lines": [], "spoken": "जी, Marico से बात कर रहा हूँ।"}
        response = httpx.Response(200, request=httpx.Request("POST", url), json={
            "status": "completed",
            "output": [{"type": "reasoning"}, {"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(model_turn)},
            ]}],
        })
        with patch("marico.providers.httpx.AsyncClient.post", return_value=response) as post:
            self.dial(mode="ai_text")
            self.answer()
            reply = self.utter("कौन बोल रहे हैं?")
            self.assertEqual(reply["reply"]["text"], model_turn["spoken"])
            self.assertEqual(reply["trace"][-1]["detail"], "gpt-5.4-mini · answer")
            self.utter("हाँ।")
            post.assert_awaited_once()
        (endpoint,), request = post.call_args
        self.assertEqual(endpoint, url)
        self.assertEqual(request["headers"]["Authorization"], f"Bearer {providers.openai}")
        self.assertFalse(request["json"]["store"])
        format_config = request["json"]["text"]["format"]
        self.assertTrue(format_config["strict"])
        schema = format_config["schema"]
        for shape in (schema, schema["$defs"]["LineIntent"]):
            self.assertFalse(shape["additionalProperties"])
            self.assertEqual(set(shape["required"]), set(shape["properties"]))
            self.assertFalse(any("default" in field for field in shape["properties"].values()))

    def test_contact_gates(self):
        self.assertEqual(self.dial("R001")["status"], "blocked")
        self.assertEqual(self.dial("R003", "17:00")["status"], "outside_window")
        self.assertEqual(self.dial("R003")["status"], "ringing")
        self.assertEqual(self.client.get(self.route, headers={"X-Call-Token": "invalid"}).status_code, 409)
        invalid_origin = self.client.post("/api/calls", headers={"Origin": "http://unrelated.example"}, json={
            "retailer_id": "R003", "simulated_time": "15:00",
        })
        self.assertEqual(invalid_origin.status_code, 403)

    def test_r003_order_after_summary_and_simulated_ack(self):
        self.open_shop()
        self.utter("15 P001 and 10 P006")
        first = self.utter("read back")
        earlier = self.utter("yes")
        self.assertIsNone(earlier["order"])
        self.assertFalse(self.marker(first))
        self.assertTrue(self.marker(earlier))
        with ThreadPoolExecutor(2) as pool:
            replays = list(pool.map(lambda _: self.client.post(self.route + "/turn", headers=self.headers, json={
                "text": "yes", "turn_id": "explicit-order-consent",
            }), range(2)))
        for replay in replays:
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json()["order"]["order_total_paise"], 432000)
        order_id = replays[0].json()["order"]["external_order_ref"]
        self.assertEqual(replays[1].json()["order"]["external_order_ref"], order_id)
        conflict = self.client.post(self.route + "/turn", headers=self.headers, json={
            "text": "no", "turn_id": "explicit-order-consent",
        })
        self.assertEqual(conflict.status_code, 409)
        store = self.app.state.engine.store
        store.deliver_pending()
        store.deliver_pending()
        self.assertEqual(self.client.get(f"/api/orders/{order_id}").json()["integration_status"], "acknowledged")
        self.assertEqual(store.balances("D001")["P006"], 3)
        with store.connection() as db:
            for table, count in (("orders", 1), ("outbox", 1), ("stock_movements", 2), ("distributor_receipts", 1)):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], count)

    def test_interrupted_summary_cannot_authorize_order(self):
        self.open_shop()
        self.utter("10 P001")
        first = self.utter("read back")
        engine = self.app.state.engine
        call = engine.get(self.id, self.headers["X-Call-Token"])
        eligible, _ = engine.speech_start(call)
        self.assertFalse(eligible)
        self.assertFalse(self.marker(first))
        self.assertIsNone(self.utter("yes")["order"])
        self.utter("15 P001")
        newest = self.utter("read back")
        self.assertTrue(self.marker(newest))
        self.assertEqual(self.utter("yes")["order"]["order_total_paise"], 264000)

    def test_past_orders_are_filterable_after_restart_and_have_printable_bills(self):
        order_ids = []
        for retailer, at in (("R003", "15:00"), ("R069", "10:00")):
            self.open_shop(retailer, at)
            self.utter("5 P001")
            self.assertTrue(self.marker(self.utter("read back")))
            order_ids.append(self.utter("yes")["order"]["external_order_ref"])
        self.app.state.engine.store.deliver_pending()

        with TestClient(create_app(self.path, WORKBOOK, SimulatedProviders())) as reopened:
            first = reopened.get("/api/orders", params={"limit": 1}).json()
            self.assertEqual([entry["id"] for entry in first["orders"]], [order_ids[1]])
            next_page = reopened.get("/api/orders", params={"limit": 1, "before": first["next_before"]}).json()
            self.assertEqual([entry["id"] for entry in next_page["orders"]], [order_ids[0]])
            self.assertIsNone(next_page["next_before"])
            retailer = reopened.get("/api/orders", params={"retailer": "R069"}).json()
            self.assertEqual([entry["id"] for entry in retailer["orders"]], [order_ids[1]])
            response = reopened.get(f"/orders/{order_ids[1]}/bill")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["content-type"].startswith("text/html"))
            for detail in ("City Kirana Store", "Parachute", "₹176.00", "₹880.00", "Distributor receipt", "Print or save PDF"):
                self.assertIn(detail, response.text)
            self.assertEqual(reopened.get("/orders/missing/bill").status_code, 404)

    def test_delayed_confirmation_cannot_use_a_new_offer_for_the_same_cart(self):
        self.open_shop()
        self.utter("10 P001")
        self.assertTrue(self.marker(self.utter("read back")))
        engine = self.app.state.engine
        call = engine.get(self.id, self.headers["X-Call-Token"])
        old_offer_id = call.offer["id"]
        replacement = self.utter("read back")
        self.assertTrue(self.marker(replacement))
        engine.turn(call, "yes", Turn(intent="confirm"), "delayed-consent", old_offer_id)
        blocked = engine.snapshot(call)
        self.assertIsNone(blocked["order"])
        self.assertFalse(self.marker(replacement))
        self.assertTrue(self.marker(blocked))
        self.assertIsNotNone(self.utter("yes")["order"])

    def test_expired_and_repriced_quotes_need_fresh_confirmation(self):
        self.open_shop()
        self.utter("10 P001")
        self.assertTrue(self.marker(self.utter("read back")))
        engine = self.app.state.engine
        call = engine.get(self.id, self.headers["X-Call-Token"])
        with patch("marico.store.monotonic", return_value=call.offer["expires_at"]):
            expired = self.utter("yes")
        self.assertIsNone(expired["order"])
        self.assertFalse(expired["offer"]["played"])
        self.assertTrue(self.marker(expired))
        with patch.dict(engine.data.products["P001"], {"price": 18000}):
            repriced = self.utter("yes")
            self.assertIsNone(repriced["order"])
            self.assertEqual(repriced["offer"]["total"], 180000)
            self.assertEqual(engine.store.balances("D001")["P001"], 134)
            self.assertTrue(self.marker(repriced))
            self.assertEqual(self.utter("yes")["order"]["order_total_paise"], 180000)

    def test_correction_and_negation_invalidate_review(self):
        self.open_shop()
        self.utter("10 P001")
        self.marker(self.utter("read back"))
        change = self.utter("yes but make it 15")
        self.assertIsNone(change["order"])
        self.assertEqual(change["lines"][0]["quantity"], 15)
        self.marker(self.utter("read back"))
        self.assertIsNone(self.utter("don't confirm this")["order"])
        self.assertIsNone(self.utter("yes")["order"])

    def test_r064_accepted_substitute_and_stock_gap(self):
        self.open_shop("R064", "10:00")
        for text in ("15 P001", "10 P002", "yes", "14 P009", "yes", "10 litres Saffola Gold", "1 litre"):
            state = self.utter(text)
        self.assertEqual({line["sku_id"]: line["quantity"] for line in state["lines"]},
                         {"P001": 15, "P005": 10, "P006": 10, "P009": 8})
        gaps = {gap["sku"]: gap for gap in state["gaps"]}
        self.assertEqual(gaps["P002"]["substitute_sku"], "P005")
        self.assertEqual((gaps["P002"]["requested"], gaps["P002"]["available"], gaps["P002"]["substitute_units"]), (10, 0, 10))
        self.assertEqual(gaps["P009"]["requested"] - gaps["P009"]["selected_original"], 6)
        self.marker(self.utter("read back"))
        self.assertEqual(self.utter("yes")["order"]["order_total_paise"], 653600)
        self.app.state.engine.store.deliver_pending()
        self.assertNotEqual(self.client.get(self.route + "/evidence").status_code, 200)
        evidence = self.client.get(self.route + "/evidence", headers=self.headers).json()
        self.assertEqual(evidence["mode"], "text")
        self.assertEqual(evidence["order"]["integration_status"], "acknowledged")
        self.assertEqual(evidence["events"].count("ORDER_CAPTURED"), 1)
        self.assertEqual(evidence["stock_moves"][-1], {"distributor": "D007", "sku": "P009", "quantity": 8, "units_after": 0})
        self.assertEqual(evidence["demand_gaps"][0]["substitute_units"], 10)
        self.assertEqual(evidence["workbook_sha256"], self.app.state.engine.data.digest)

    def test_r064_stock_gap_tracks_only_the_accepted_substitute_after_cart_edits(self):
        self.open_shop("R064", "10:00")
        self.utter("10 P002")
        state = self.utter("10 P006")
        self.assertIsNone(state["gaps"][0]["substitute_sku"])
        for text in ("2 P005", "10 P002", "yes", "10 P002", "yes"):
            state = self.utter(text)
        self.assertEqual({r["sku_id"]: r["quantity"] for r in state["lines"]}, {"P005": 12, "P006": 10})
        self.assertEqual(state["gaps"][0]["substitute_units"], 10)
        state = self.utter("6 P005")
        self.assertEqual(state["gaps"][0]["substitute_units"], 6)
        state = self.utter("remove P005")
        self.assertEqual(state["gaps"][0]["substitute_units"], 0)
        self.assertEqual(state["gaps"][0]["unfilled_original_units"], 10)

    def test_r064_live_repair_phrases_keep_substitute_attribution_and_confirm_once(self):
        self.dial("R064", "10:00")
        self.answer()
        self.utter("हाँ।")
        ready = self.utter("कर सकते हैं।")
        self.assertEqual(ready["reply"]["text"], "आपको कौन-सा स्टॉक चाहिए?")
        self.utter("14 Parachute 500 ml.")
        self.utter("10 Parachute 200 ml.")
        uncertain = self.utter("Parachute Advanced Aloe Vera 200 ml?")
        self.assertIsNone(uncertain["gaps"][0]["substitute_sku"])
        accepted = self.utter("हाँ हाँ दे दीजिए।")
        self.assertEqual(accepted["gaps"][0]["substitute_units"], 10)
        self.assertEqual(accepted["gaps"][0]["substitute_sku"], "P005")
        ack = self.utter("हाँ।")
        self.assertIsNone(ack["offer"])
        self.assertEqual(ack["reply"]["text"], "और कुछ चाहिए?")
        self.utter("Can we speak in English?")
        corrected = self.utter("Parachute coconut oil, we had ten right earlier, make it fifteen.")
        self.assertEqual({line["sku_id"]: line["quantity"] for line in corrected["lines"]}, {"P001": 15, "P005": 10})
        self.utter("Parachute Advanced Aloe Vera, 200 ml, 15 units.")
        draft = self.utter("Can you tell me my order?")
        self.assertIsNone(draft["offer"])
        self.assertEqual({line["sku_id"]: line["quantity"] for line in draft["lines"]}, {"P001": 15, "P005": 15})
        self.assertEqual(draft["gaps"][0]["substitute_units"], 10)
        review = self.utter("No, this is fine.")
        self.assertIsNone(review["order"])
        self.assertTrue(self.marker(review))
        self.assertEqual(self.utter("Yes.")["order"]["order_total_paise"], 414000)

    def test_correction_asks_which_pack_when_two_cart_lines_match(self):
        self.open_shop("R003", "15:00")
        self.utter("10 P001 and 10 P002")
        unclear = self.utter("Parachute Coconut Oil, make it fifteen")
        self.assertIn("500 ml", unclear["reply"]["text"])
        self.assertIn("200 ml", unclear["reply"]["text"])
        picked = self.utter("15 of 200 ml")
        self.assertEqual({line["sku_id"]: line["quantity"] for line in picked["lines"]}, {"P001": 10, "P002": 15})

    def test_substitute_acceptance_does_not_authorize_checkout(self):
        self.open_shop("R064", "10:00")
        self.utter("10 P002")
        self.utter("हाँ हाँ दे दीजिए।")
        self.assertTrue(self.marker(self.utter("read back")))
        self.assertIsNone(self.utter("हाँ हाँ दे दीजिए।")["order"])

    def test_price_and_purchase_history_follow_the_current_item(self):
        self.open_shop()
        self.utter("Can we speak in English?")
        first = self.utter("How much is it?")
        self.assertIn("Which product", first["reply"]["text"])
        price = self.utter("Parachute 500 ml")
        self.assertIn("176 rupees", price["reply"]["text"])
        self.assertFalse(price["lines"])
        self.utter("Do you have it in stock?")
        self.assertIn("176 rupees", self.utter("How much is it?")["reply"]["text"])
        history = self.utter("What did I order last time?")
        last_purchase = self.app.state.engine.data.history["R003"]["P001"]["last"]
        self.assertIn(f"{last_purchase} units", history["reply"]["text"])
        self.assertEqual(history["trace"][-1]["code"], "PURCHASE_HISTORY_QUERY")
        self.assertFalse(history["lines"])

    def test_stock_overview_reads_live_inventory_and_lists_more_without_repeating(self):
        self.dial("R064", "10:00")
        self.answer()
        self.utter("हाँ")
        store = self.app.state.engine.store
        with store.connection(write=True) as db:
            db.execute("UPDATE balance SET units=27 WHERE distributor='D007' AND sku='P001'")

        first = self.utter("आप बताइए आपके पास क्या stock है?")
        self.assertEqual(first["phase"], "shop")
        self.assertIn("Parachute Coconut Oil 500 ml के 27 पीस", first["reply"]["text"])
        self.assertNotIn("200 ml", first["reply"]["text"])
        more = self.utter("और क्या है?")
        self.assertNotIn("Parachute Coconut Oil 500 ml", more["reply"]["text"])
        self.assertEqual(more["trace"][-1]["code"], "STOCK_OVERVIEW")
        self.assertFalse(more["lines"])
        self.assertIsNone(more["offer"])
        brand = self.utter("Parachute")
        self.assertIn("Parachute Coconut Oil 500 ml के 27 पीस", brand["reply"]["text"])
        self.assertFalse(brand["lines"])

    def test_product_stock_lists_pack_availability_without_changing_an_open_offer(self):
        self.open_shop("R064", "10:00")
        self.utter("10 P002")
        state = self.utter("आपके पास Parachute है?")
        self.assertIn("500 ml", state["reply"]["text"])
        self.assertIn("स्टॉक में नहीं हैं। Parachute Coconut Oil 200 ml", state["reply"]["text"])
        self.assertFalse(state["lines"])
        self.assertIsNone(state["gaps"][0]["substitute_sku"])
        unavailable = self.utter("Do you have Parachute 200 ml?")
        self.assertIn("200 ml अभी स्टॉक में नहीं है", unavailable["reply"]["text"])
        self.assertFalse(unavailable["lines"])
        accepted = self.utter("yes")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in accepted["lines"]], [("P005", 10)])

    def test_intro_questions_answer_the_question_and_preserve_the_call_stage(self):
        self.dial()
        self.answer()
        self.utter("Switch to English")
        identity = self.utter("Who is this?")
        purpose = self.utter("Why did you call?")
        self.assertIn("automated sales assistant", identity["reply"]["text"])
        self.assertIn("restock", purpose["reply"]["text"])
        self.assertEqual(purpose["phase"], "identity")
        self.utter("yes")
        ai = self.utter("Are you human?")
        self.assertEqual(ai["phase"], "availability")
        self.assertIn("automated", ai["reply"]["text"])
        self.assertEqual(self.utter("yes")["phase"], "shop")

    def test_one_clarification_keeps_the_rest_of_the_same_order(self):
        self.open_shop()
        self.utter("Switch to English")
        self.utter("I need Parachute 500 ml and 10 Saffola Gold 1 litre")
        self.assertIn("Parachute", self.utter("Can you read my order back to me?")["reply"]["text"])
        self.assertIsNone(self.utter("what's in my order so far?")["offer"])
        resolved = self.utter("15")
        self.assertEqual({line["sku_id"]: line["quantity"] for line in resolved["lines"]}, {"P001": 15, "P006": 10})
        self.assertIn("176 rupees", self.utter("What is the rate per piece for Parachute 500 ml?")["reply"]["text"])
        unit_price = self.utter("What is the rate per piece?")
        self.assertIsNone(unit_price["offer"])
        self.assertIn("176 rupees", unit_price["reply"]["text"])
        summary = self.utter("Can you read my order back to me?")
        self.assertTrue(self.marker(summary))
        self.assertEqual(self.utter("yes")["order"]["order_total_paise"], 432000)

    def test_skipping_unresolved_pack_continues_the_other_item(self):
        self.open_shop()
        self.utter("Switch to English")
        first = self.utter("10 Parachute and 10 P006")
        repair = self.utter("yes")
        self.assertNotEqual(first["reply"]["text"], repair["reply"]["text"])
        self.assertIn("500 ml", repair["reply"]["text"])
        price = self.utter("How much is the 500 ml?")
        self.assertIn("176 rupees", price["reply"]["text"])
        self.assertFalse(price["lines"])
        resolved = self.utter("skip item")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in resolved["lines"]], [("P006", 10)])
        self.assertIsNone(resolved["offer"])

    def test_offer_questions_dont_accept_and_a_counteroffer_updates_the_gap(self):
        self.open_shop("R064", "10:00")
        self.utter("Switch to English")
        self.utter("15 P001")
        self.utter("10 P002")
        details = self.utter("Is that the Aloe Vera one?")
        self.assertIn("Aloe Vera", details["reply"]["text"])
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in details["lines"]], [("P001", 15)])
        self.assertIsNone(details["gaps"][0]["substitute_sku"])
        self.assertIn("1000 rupees", self.utter("How much is that?")["reply"]["text"])
        counteroffer = self.utter("Can I take five instead?")
        self.assertEqual({line["sku_id"]: line["quantity"] for line in counteroffer["lines"]}, {"P001": 15, "P005": 5})
        self.assertEqual(counteroffer["gaps"][0]["substitute_units"], 5)
        self.assertIsNone(counteroffer["order"])

    def test_honey_stock_limit_accepts_a_referenced_quantity_or_add_request(self):
        for acceptance in ("ठीक है, इतने दे दीजिए।", "जोड़ दीजिए।", "उतने pieces भेज दीजिए।"):
            with self.subTest(acceptance=acceptance):
                self.open_shop()
                self.utter("क्या है आपके पास?")
                limited = self.utter("Saffola Honey के 50 piece दीजिए।")
                self.assertIn("सिर्फ़ 49 पीस", limited["reply"]["text"])
                self.assertEqual(limited["lines"], [])

                accepted = self.utter(acceptance)
                self.assertEqual([(line["sku_id"], line["quantity"]) for line in accepted["lines"]], [("P019", 49)])
                self.assertIn("49 पीस Saffola Honey 500 g", accepted["reply"]["text"])
                self.assertTrue(accepted["reply"]["text"].endswith("और कुछ चाहिए?"))
                self.assertIsNone(accepted["order"])
                self.assertIsNone(accepted["offer"])
                self.client.post(self.route + "/hangup", headers=self.headers, json={})

    def test_declining_one_offer_keeps_the_call_and_draft(self):
        self.open_shop("R064", "10:00")
        self.utter("Can we speak in English?")
        self.utter("15 P001")
        self.utter("10 P002")
        self.assertIn("1000 rupees", self.utter("How much would that cost?")["reply"]["text"])
        declined = self.utter("No, thanks.")
        self.assertEqual(declined["status"], "active")
        self.assertEqual(declined["trace"][-1]["code"], "STOCK_OFFER_DECLINED")
        self.assertIsNone(declined["gaps"][0]["substitute_sku"])
        self.utter("14 P009")
        self.utter("no thanks")
        self.assertTrue(self.marker(self.utter("That's all")))
        completed = self.utter("yes")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in completed["lines"]], [("P001", 15)])
        self.assertEqual(completed["order"]["order_total_paise"], 264000)

    def test_quantity_clarification_keeps_add_operation_after_language_switch(self):
        self.open_shop()
        self.utter("10 P001")
        first = self.utter("Add more P001")
        repair = self.utter("I already told you")
        self.assertNotEqual(first["reply"]["text"], repair["reply"]["text"])
        switched = self.utter("Switch to English")
        self.assertIn("How many more", switched["reply"]["text"])
        updated = self.utter("three")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in updated["lines"]], [("P001", 13)])
        self.assertIsNone(updated["order"])

    def test_repeated_clarification_creates_one_followup_without_a_sale(self):
        self.open_shop()
        self.utter("10 P001")
        first, second, third = (self.utter("I already told you") for _ in range(3))
        self.assertNotEqual(first["reply"]["text"], second["reply"]["text"])
        self.assertEqual(third["status"], "human")
        self.assertIsNone(third["order"])
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in third["lines"]], [("P001", 10)])
        activity = self.client.get("/api/activity").json()
        self.assertEqual([task["type"] for task in activity["followups"]], ["human"])
        self.assertFalse(activity["orders"])

    def test_another_recommendation_uses_a_different_product(self):
        self.open_shop()
        first = self.utter("What should I restock?")["reply"]["text"]
        self.utter("no thanks")
        second = self.utter("Recommend something else")
        self.assertEqual(second["trace"][-1]["code"], "REPLENISHMENT")
        self.assertNotEqual(second["reply"]["text"], first)
        self.assertFalse(second["lines"])

    def test_recommendation_distinguishes_new_assortment_from_purchase_history(self):
        self.open_shop("R012", "17:00")
        self.utter("10 P002")
        state = self.utter("recommend something")
        self.assertIn("ASSORTMENT_SUGGESTION", {item["code"] for item in state["trace"]})
        self.assertIn("Saffola Oats", state["reply"]["text"])
        self.assertEqual(len(state["lines"]), 1)
        self.assertIsNone(state["order"])

    def test_replenishment_subtracts_reported_shelf_stock_and_existing_draft(self):
        self.open_shop("R003", "15:00")
        ambiguous = self.utter("I have 12 Parachute left")
        self.assertEqual(ambiguous["lines"], [])
        self.assertNotIn("SHELF_STOCK_REPORTED", {event["code"] for event in ambiguous["trace"]})
        suggested = self.utter("मेरे पास पैराशूट 500 एमएल के 3 पीस बचे हैं")
        self.assertEqual(suggested["lines"], [])
        self.assertIn("estimate 6 · shelf 3 · in draft 0 · distributor 134 · suggest 3", suggested["trace"][-1]["detail"])
        picked = self.utter("हाँ")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in picked["lines"]], [("P001", 3)])
        self.assertIsNone(picked["order"])
        suggested = self.utter("I have 2 left")
        self.assertIn("estimate 6 · shelf 2 · in draft 3 · distributor 134 · suggest 1", suggested["trace"][-1]["detail"])
        self.assertEqual(self.utter("yes")["lines"][0]["quantity"], 4)
        covered = self.utter("I have 20 Parachute 500 ml left")
        self.assertEqual(covered["lines"][0]["quantity"], 4)
        self.assertNotEqual(covered["trace"][-1]["code"], "REPLENISHMENT")
        evidence = self.client.get(self.route + "/evidence", headers=self.headers).json()
        self.assertEqual(evidence["reported_shelf_units"], {"P001": 20})

    def test_trade_up_shows_comparable_packs_and_requires_separate_checkout(self):
        self.open_shop("R041", "12:00")
        original = self.utter("5 P002")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in original["lines"]], [("P002", 5)])
        self.assertIn("420", original["reply"]["text"])
        self.assertIn("352", original["reply"]["text"])
        accepted = self.utter("yes")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in accepted["lines"]], [("P001", 2)])
        self.assertIsNone(accepted["order"])
        self.assertIsNone(accepted["offer"])
        self.assertTrue(self.marker(self.utter("read back")))
        self.assertEqual(self.utter("yes")["order"]["order_total_paise"], 35200)

    def test_trade_up_keeps_original_when_declined_or_larger_pack_sells_out(self):
        for reply in ("no thanks", "yes confirm the order", "yes"):
            with self.subTest(reply=reply):
                self.open_shop("R041", "12:00")
                initial = self.utter("5 P002")
                self.assertIn("UPSELL_OFFERED", {event["code"] for event in initial["trace"]})
                if reply == "yes":
                    with self.app.state.engine.store.connection(write=True) as database:
                        database.execute("UPDATE balance SET units=0 WHERE distributor='D005' AND sku='P001'")
                state = self.utter(reply)
                self.assertEqual([(line["sku_id"], line["quantity"]) for line in state["lines"]], [("P002", 5)])
                self.assertIsNone(state["order"])
                if reply == "yes confirm the order":
                    self.assertEqual(state["offer"]["total"], 42000)
                self.client.post(self.route + "/hangup", headers=self.headers, json={})

    def test_trade_up_skips_non_equivalent_quantity_and_unrelated_retailers(self):
        self.open_shop("R041", "12:00")
        state = self.utter("4 P002")
        self.assertNotIn("UPSELL_OFFERED", {event["code"] for event in state["trace"]})
        self.open_shop("R003", "15:00")
        state = self.utter("5 P002")
        self.assertNotIn("UPSELL_OFFERED", {event["code"] for event in state["trace"]})
        requested = self.utter("Is there a larger pack?")
        self.assertIn("UPSELL_OFFERED", {event["code"] for event in requested["trace"]})
        self.assertEqual(requested["lines"][0]["sku_id"], "P002")

    def test_tamil_fixture_can_choose_equivalent_smaller_packs(self):
        self.open_shop("R031", "12:00")
        self.assertEqual(self.utter("1 P003")["language"], "ta-IN")
        state = self.utter("yes")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in state["lines"]], [("P001", 2)])

    def test_box_clarification_and_language_switch(self):
        self.open_shop()
        self.utter("two boxes of P001")
        state = self.utter("read back")
        self.assertIsNone(state["offer"])
        self.assertEqual(state["lines"], [])
        self.utter("12 P001")
        self.marker(self.utter("read back"))
        changed = self.utter("switch to English")
        self.assertEqual(changed["language"], "en-IN")
        self.assertEqual(changed["lines"][0]["quantity"], 12)
        self.assertIsNone(changed["offer"])
        self.assertIsNone(self.utter("yes")["order"])

    def test_hindi_identity_basket_and_confirmation(self):
        self.dial()
        self.answer()
        self.assertEqual(self.utter("हाँ जी, मैं बोल रहा हूँ।")["phase"], "availability")
        self.assertEqual(self.utter("जी, बोलिए।")["phase"], "shop")
        draft = self.utter("पैराशूट 500 एमएल के पंद्रह पीस और सफोला गोल्ड 1 लीटर के दस पैक दीजिए।")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in draft["lines"]], [("P001", 15), ("P006", 10)])
        self.marker(self.utter("ऑर्डर सुनाओ।"))
        self.assertIsNone(self.utter("हाँ जी, लेकिन अभी कन्फर्म मत करना।")["order"])
        self.marker(self.utter("ऑर्डर सुनाओ।"))
        self.assertIsNone(self.utter("जी बोलिए।")["order"])
        self.marker(self.utter("ऑर्डर सुनाओ।"))
        self.assertEqual(self.utter("हाँ, कन्फर्म कर दीजिए।")["order"]["order_total_paise"], 432000)

    def test_hinglish_checkout_accepts_the_observed_phrases_after_readback(self):
        products = self.app.state.engine.data.products
        for phrase in ("कर दो।", "कर दो, कर दो।", "जी हाँ कर दीजिए।", "ये order कर दो।", "Haan, order kar do"):
            with self.subTest(phrase=phrase):
                self.assertEqual(local_turn(phrase, "review", products).intent, "confirm")
                self.assertNotEqual(local_turn(phrase, "shop", products).intent, "confirm")

        self.open_shop()
        self.utter("10 P006 and 10 P011")
        original = self.utter("read back")
        early = self.utter("कर दो।")
        self.assertIsNone(early["order"])
        self.assertFalse(self.marker(original))
        self.assertTrue(self.marker(early))
        accepted = self.utter("ये order कर दो।", "hinglish-order-confirmation")
        self.assertEqual(accepted["order"]["order_total_paise"], 184000)
        self.assertEqual(self.utter("ये order कर दो।", "hinglish-order-confirmation")["order"]["external_order_ref"],
                         accepted["order"]["external_order_ref"])

    def test_order_done_confirms_a_completed_readback_and_opens_the_bill(self):
        for phrase in ("My order is done.", "मेरा order हो गया है जी।", "हो गया order.", "Mera order ho gaya hai ji"):
            with self.subTest(phrase=phrase):
                self.open_shop()
                self.utter("14 P001")
                review = self.utter(phrase)
                self.assertEqual(review["phase"], "review")
                self.assertIsNone(review["order"])
                self.assertTrue(self.marker(review))

                confirmed = self.utter(phrase)
                self.assertEqual(confirmed["status"], "confirmed")
                self.assertEqual(confirmed["trace"][-1]["code"], "ORDER_CAPTURED")
                self.assertIn("धन्यवाद", confirmed["reply"]["text"])
                order = confirmed["order"]
                self.assertEqual(order["order_total_paise"], 246400)
                bill = self.client.get(f"/orders/{order['external_order_ref']}/bill")
                self.assertEqual(bill.status_code, 200)
                self.assertIn("2,464", bill.text)
                self.assertFalse(self.client.get("/api/activity").json()["followups"])

    def test_ambiguous_model_confirmation_asks_once_without_repeating_readback(self):
        self.open_shop()
        self.utter("10 P001")
        review = self.utter("read back")
        self.assertTrue(self.marker(review))
        engine = self.app.state.engine
        call = engine.get(self.id, self.headers["X-Call-Token"])
        for phrase in ("ये order कर दो?", "कर दो, लेकिन छह पीस", "अगर price कम है तो कर दो", "कर दो नहीं",
                       "My order is done?", "My order is done, but make it six", "नहीं हो गया order."):
            with self.subTest(phrase=phrase):
                engine.turn(call, phrase, Turn(intent="confirm"), phrase, call.offer["id"])
                snapshot = engine.snapshot(call)
                self.assertIsNone(snapshot["order"])
                self.assertTrue(snapshot["offer"]["played"])
                self.assertEqual(snapshot["offer"]["generation"], review["offer"]["generation"])
                self.assertEqual(snapshot["reply"]["text"], "क्या यही ऑर्डर लगा दूँ? हाँ या नहीं बताइए।")

    def test_named_hindi_identity_replies_advance_to_availability(self):
        replies = (
            "जी जी Friends Provisions से बात हो रही है।",
            "जी हाँ, Friends Provisions से बात हो रही है।",
        )
        for text in replies:
            with self.subTest(text=text):
                self.dial()
                greeting = self.answer()["reply"]["text"]
                confirmed = self.utter(text)
                self.assertEqual(confirmed["phase"], "availability")
                self.assertNotEqual(confirmed["reply"]["text"], greeting)
                self.assertEqual(confirmed["trace"][-1]["code"], "IDENTITY_VERIFIED")
                self.assertEqual(self.utter("जी, बोलिए।")["phase"], "shop")
                self.client.post(self.route + "/hangup", headers=self.headers, json={})

    def test_unclear_or_wrong_shop_does_not_loop_or_unlock_identity(self):
        self.dial()
        greeting = self.answer()["reply"]["text"]
        for text in ("हाँ, Ganesh Provision Store से बात हो रही है।", greeting):
            retry = self.utter(text)
            self.assertEqual(retry["phase"], "identity")
            self.assertNotIn("AI sales assistant", retry["reply"]["text"])
            self.assertEqual(retry["trace"][-1]["code"], "IDENTITY_RETRY")
        ended = self.utter("जी हाँ, Friends Provisions से बात नहीं हो रही है।")
        self.assertEqual(ended["status"], "identity_unconfirmed")
        self.assertIsNone(ended["order"])

    def test_availability_honors_yes_no_and_mixed_replies(self):
        for phrase, expected in (("haa", "shop"), ("हाँ, हाँ, बोलिए।", "shop"),
                                 ("naah", "declined"), ("नहीं कर सकते।", "declined"),
                                 ("नहीं, नहीं, बिल्कुल नहीं।", "declined"), ("हाँ, अभी नहीं।", "declined")):
            with self.subTest(phrase=phrase):
                self.dial()
                self.answer()
                question = self.utter("हाँ।")["reply"]["text"]
                result = self.utter(phrase)
                outcome = result["phase"] if result["status"] == "active" else result["status"]
                self.assertEqual(outcome, expected)
                self.assertNotEqual(result["reply"]["text"], question)
                self.assertIsNone(result["order"])
                self.client.post(self.route + "/hangup", headers=self.headers, json={})

    def test_availability_uses_one_repair_then_ends_and_preserves_callback(self):
        self.dial()
        self.answer()
        question = self.utter("हाँ।")["reply"]["text"]
        retry = self.utter(question)
        self.assertEqual(retry["trace"][-1]["code"], "AVAILABILITY_RETRY")
        self.assertNotEqual(retry["reply"]["text"], question)
        ended = self.utter("समझ नहीं आया।")
        self.assertEqual(ended["status"], "availability_unconfirmed")
        self.assertFalse(ended["lines"])

        self.dial()
        self.answer()
        self.utter("हाँ।")
        self.assertEqual(self.utter("अभी नहीं, बाद में कॉल करिए।")["status"], "callback")

    def test_hindi_correction_resolves_each_clause_and_keeps_quantity_context(self):
        self.open_shop()
        self.utter("20 P001 and 10 P006")
        ambiguous = self.utter("और Saffola Gold Oats के 10 packet.")
        self.assertIn("Saffola Oats चाहिए या Saffola Gold तेल", ambiguous["reply"]["text"])
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in ambiguous["lines"]], [("P001", 20), ("P006", 10)])
        changed = self.utter("Saffola Masala Oats 10 L और Saffola Gold निकाल दीजिए।")
        self.assertIn("हटा दिया", changed["reply"]["text"])
        self.assertIn("कितने पैकेट", changed["reply"]["text"])
        self.assertEqual([line["sku_id"] for line in changed["lines"]], ["P001"])
        added = self.utter("10 piece.")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in added["lines"]], [("P001", 20), ("P011", 10)])
        already_removed = self.utter("मैंने कहा कि Saffola Gold निकाल दीजिए। Do you not understand?")
        self.assertIn("Saffola Gold ऑर्डर में नहीं है", already_removed["reply"]["text"])
        summary = self.utter("Some of my order so far.")
        self.assertEqual(summary["trace"][-1]["code"], "CART_SUMMARY")
        self.assertIn("3680", summary["reply"]["text"])
        self.assertIsNone(summary["offer"])
        self.assertIsNone(self.utter("हाँ।")["order"])

    def test_cart_preview_works_while_pack_is_unresolved_and_preserves_checkout_gate(self):
        self.open_shop()
        self.utter("20 P001")
        ambiguous = self.utter("10 Saffola Gold")
        self.assertIn("5 litre", ambiguous["reply"]["text"])
        preview = self.utter("What's in my cart?")
        self.assertIn("3520", preview["reply"]["text"])
        self.assertIsNone(preview["offer"])
        selected = self.utter("1 litre")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in selected["lines"]], [("P001", 20), ("P006", 10)])
        readback = self.utter("read back")
        self.assertIsNotNone(readback["offer"])
        self.assertTrue(self.marker(readback))
        self.utter("What’s in my order so far?")
        self.assertIsNone(self.utter("yes")["order"])

    def test_spoken_pack_and_quantity_are_kept_separate(self):
        self.open_shop()
        choice = self.utter("Parachute")
        self.assertIn("500 ml", choice["reply"]["text"])
        self.assertFalse(choice["lines"])
        self.assertIn("कितने पीस", self.utter("500 ml")["reply"]["text"])
        added = self.utter("हाँ तो 20 piece दीजिए भाई।")
        self.assertEqual([(line["sku_id"], line["quantity"]) for line in added["lines"]], [("P001", 20)])
        self.assertFalse(self.utter("Take it out, please.")["lines"])

    def test_recognizer_starts_with_retailer_language_and_terms(self):
        with patch("marico.providers.connect") as connect:
            Providers().connect_stt("hi-IN", "Friends Provisions")
        config = parse_qs(urlsplit(connect.call_args.args[0]).query)
        self.assertEqual(config["language_code"], ["hi-IN"])
        self.assertEqual(config["mode"], ["codemix"])
        self.assertIn("Friends Provisions", json.loads(config["keyterms"][0]))
        self.assertLess(int(config["min_speech_duration_ms"][0]), 250)

    def test_callback_optout_and_persisted_suppression(self):
        self.open_shop()
        self.assertEqual(self.utter("call me back after 5")["status"], "callback")
        self.open_shop()
        self.assertEqual(self.utter("don't call again")["status"], "opted_out")
        self.assertEqual(self.dial()["status"], "blocked")
        followup = self.client.get("/api/activity").json()["followups"][0]
        self.assertEqual(followup["status"], "cancelled")
        with self.app.state.engine.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM suppressions").fetchone()[0], 1)

    def test_callback_slot_is_persisted_and_dispatch_claim_is_atomic(self):
        self.dial(simulated_date="2026-12-08")
        self.answer()
        self.utter("yes")
        scheduled = self.utter("I am busy. Call me back tomorrow at 4 p.m.")
        self.assertEqual(scheduled["status"], "callback")
        self.assertIn("CALLBACK_SCHEDULED", {event["code"] for event in scheduled["trace"]})
        task = self.client.get("/api/activity").json()["followups"][0]
        self.assertEqual((task["callback_start_ist"], task["callback_end_ist"]),
                         ("2026-12-09T16:00:00", "2026-12-09T16:01:00"))
        dial = {"callback_id": task["id"], "retailer_id": "R003", "mode": "text", "simulated_date": "2026-12-09"}
        for invalid in ({"simulated_time": "15:59"}, {"simulated_time": "16:01"},
                        {"retailer_id": "R064", "simulated_time": "16:00"}):
            self.assertEqual(self.client.post("/api/calls", json={**dial, **invalid}).status_code, 409)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.client.post("/api/calls", json={**dial, "simulated_time": "16:00"}), range(2)))
        self.assertEqual(sorted(response.status_code for response in results), [200, 409])
        accepted = next(response.json() for response in results if response.status_code == 200)
        self.assertEqual(accepted["status"], "ringing")
        updated = self.client.get("/api/activity").json()["followups"][0]
        self.assertEqual((updated["status"], updated["callback_call_id"], updated["callback_call_status"]),
                         ("dispatched", accepted["id"], "ringing"))

    def test_callback_intersection_and_optout_block_scheduled_dispatch(self):
        self.dial(simulated_date="2026-12-08")
        self.answer()
        self.utter("yes")
        self.utter("call me back tomorrow after 4 PM")
        task = self.client.get("/api/activity").json()["followups"][0]
        self.assertEqual((task["callback_start_ist"], task["callback_end_ist"]),
                         ("2026-12-09T16:00:00", "2026-12-09T17:00:00"))
        self.open_shop()
        self.utter("don't call again")
        response = self.client.post("/api/calls", json={"callback_id": task["id"], "retailer_id": "R003", "mode": "text",
                                                       "simulated_date": "2026-12-09", "simulated_time": "16:15"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get("/api/activity").json()["followups"][0]["status"], "cancelled")

    def test_missing_day_and_outside_window_remain_followups_for_review(self):
        for phrase in ("call me back after 4 PM", "call me back tomorrow after 5 PM", "call me back today before 3 PM",
                       "call me back tomorrow after 4:00"):
            with self.subTest(phrase=phrase):
                self.dial(simulated_date="2026-12-08")
                self.answer()
                self.utter("yes")
                self.assertEqual(self.utter(phrase)["status"], "callback")
                task = self.client.get("/api/activity").json()["followups"][0]
                self.assertEqual(task["status"], "open")
                self.assertIsNone(task["callback_start_ist"])

    def test_ranked_queue_prioritizes_due_callback_and_explains_eligibility(self):
        self.dial(simulated_date="2026-12-08")
        self.answer()
        self.utter("yes")
        self.utter("call me back tomorrow after 4 PM")
        task = self.client.get("/api/activity").json()["followups"][0]
        query = {"simulated_date": "2026-12-09", "simulated_time": "16:15", "mode": "text"}
        queue = self.client.get("/api/queue", params=query).json()
        retailers = {row["id"]: row for row in queue["retailers"]}
        self.assertEqual(queue["eligible_count"], sum(row["callable"] for row in retailers.values()))
        self.assertEqual(queue["next"]["id"], "R003")
        self.assertEqual(queue["next"]["callback_id"], task["id"])
        self.assertEqual(queue["next"]["reason"], "callback_due")
        self.assertEqual(retailers["R001"]["reason"], "do_not_call")
        self.assertEqual(retailers["R064"]["reason"], "outside_window")
        self.assertEqual(retailers["R003"]["score"], round(sum(retailers["R003"]["priority_points"].values())))
        self.dial()
        queued = self.client.get("/api/queue", params=query).json()
        self.assertEqual(next(row for row in queued["retailers"] if row["id"] == "R003")["reason"], "call_in_progress")

    def test_no_answer_persists_without_browser_polling_and_allows_later_dial(self):
        state = self.dial()
        self.assertEqual(state["status"], "ringing")
        self.assertGreater(state["ring_seconds_remaining"], 0)
        engine = self.app.state.engine
        call = engine.calls[state["id"]]
        with call.lock:
            call.ring_until = monotonic() - 1
        started = monotonic()
        while monotonic() - started < 2 and call.status == "ringing":
            sleep(0.025)
        self.assertEqual(call.status, "no_answer")
        response = self.client.post(self.route + "/answer", headers=self.headers, json={})
        self.assertEqual(response.status_code, 409)
        activity = self.client.get("/api/activity").json()
        self.assertEqual(activity["unanswered"], [{"id": call.id, "retailer": "R003"}])
        self.assertEqual(activity["orders"], [])
        self.assertEqual(self.dial()["status"], "ringing")

    def test_wrong_recipient_has_no_purchase_history(self):
        self.dial()
        self.answer()
        state = self.utter("wrong number")
        self.assertEqual(state["status"], "wrong_person")
        self.assertFalse(state["lines"])
        self.assertNotIn("Parachute", json.dumps(state["messages"]))

    def test_complaint_and_market_signal_are_persisted_without_an_order(self):
        self.open_shop()
        self.assertEqual(self.utter("wrong delivery last time")["status"], "complaint")
        self.open_shop("R064", "10:00")
        self.assertEqual(self.utter("a competitor is offering a scheme")["status"], "insight")
        activity = self.client.get("/api/activity").json()
        self.assertEqual({task["type"] for task in activity["followups"]}, {"complaint", "insight"})
        self.assertFalse(activity["orders"])

    def test_two_calls_cannot_sell_same_stock(self):
        engine = self.app.state.engine
        calls = [engine.dial(retailer, "text", clock) for retailer, clock in (("R061", "12:00"), ("R064", "10:00"))]
        for call in calls:
            engine.answer(call)
            for index, phrase in enumerate(["yes", "yes", "15 P001", "read back"]):
                decision = local_turn(phrase, call.phase, engine.data.products, call.focus, call.pending)
                engine.turn(call, phrase, decision, f"init-turn-{index}")
            engine.playback(call, call.offer["generation"])
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda call: engine.turn(call, "yes", Turn(intent="confirm"),
                                                   "concurrent-confirm", call.offer["id"]), calls))
        self.assertEqual(sum(call.status == "confirmed" for call in calls), 1)
        self.assertEqual(engine.store.balances("D007")["P001"], 11)
        lost = next(call for call in calls if call.status == "active")
        self.assertTrue(any(event["code"] == "CHECKOUT_REJECTED" for event in lost.trace))

    def test_transaction_rolls_back_all_lines_if_stock_changes(self):
        self.open_shop()
        self.utter("15 P001 and 10 P006")
        self.marker(self.utter("read back"))
        store = self.app.state.engine.store
        with store.connection(write=True) as db:
            db.execute("UPDATE balance SET units=9 WHERE distributor='D001' AND sku='P006'")
        state = self.utter("yes")
        self.assertIsNone(state["order"])
        self.assertEqual(store.balances("D001")["P001"], 134)
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)

    def test_order_and_outbox_recover_after_commit_before_response(self):
        data = self.app.state.engine.data
        path = self.path.with_name("restart.sqlite3")
        store = Store(path, data)
        engine = Engine(data, store)
        call = engine.dial("R003", "text", "15:00")
        engine.answer(call)
        for index, text in enumerate(("yes", "yes", "15 P001 and 10 P006", "read back")):
            engine.turn(call, text, local_turn(text, call.phase, data.products), f"fixture-{index}")
        engine.playback(call, call.offer["generation"])

        # Simulate the process losing the response after the transaction committed.
        record = store.confirm(call.id, call.retailer, call.offer, data.products)
        order_id = record["external_order_ref"]
        reopened = Store(path, data)
        self.assertEqual(reopened.order(order_id)["integration_status"], "captured")
        self.assertEqual(reopened.confirm(call.id, call.retailer, call.offer, data.products), record)
        with self.assertRaisesRegex(RuleViolation, "different quote"):
            reopened.confirm(call.id, call.retailer, {**call.offer, "total": 1}, data.products)
        self.assertEqual(reopened.balances("D001")["P001"], 119)
        self.assertEqual(reopened.balances("D001")["P006"], 3)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: reopened.deliver_pending(), range(2)))
        self.assertEqual(reopened.order(order_id)["receipt"], f"SIM-{order_id[:8].upper()}")
        with reopened.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM distributor_receipts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT status FROM outbox").fetchone()[0], "delivered")


class FakeMedia:
    def __init__(self):
        self.inbound = asyncio.Queue()
        self.outbound = asyncio.Queue()

    async def receive(self):
        return await self.inbound.get()

    async def send_json(self, message):
        await self.outbound.put(message)


class FakeSarvam:
    def __init__(self):
        self.inbound = asyncio.Queue()
        self.outbound = asyncio.Queue()

    async def send(self, payload):
        await self.outbound.put(json.loads(payload))

    async def __aiter__(self):
        while True:
            yield json.dumps(await self.inbound.get())


class FakeVoiceProvider(SimulatedProviders):
    voice_ready = True

    def __init__(self, *streams):
        self.streams = iter(streams)

    @asynccontextmanager
    async def connect_stt(self, language, retailer_name):
        yield next(self.streams)

    async def interpret(self, text, call, products, detected):
        return local_turn(text, call.phase, products)


async def feed_mic(browser, sarvam, frames, level=1200):
    frame = level.to_bytes(2, "little", signed=True) + (-level).to_bytes(2, "little", signed=True)
    for _ in range(frames):
        await browser.inbound.put({"type": "websocket.receive", "bytes": frame * 800})
        event = await asyncio.wait_for(sarvam.outbound.get(), 2)
        if event["event"] != "audio_input":
            raise AssertionError(f"Expected microphone audio, got {event['event']}")


class VoiceBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_quantity_correction_uses_new_count_in_voice_mode(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "correction.sqlite3", data))
            call = engine.dial("R069", "voice", "10:00")
            engine.answer(call)
            providers = Providers()
            replies = (
                "चुकी झाली, 70 नाही, 7 नग पाहिजे Saffola Gold 5L-चे.",
                "Saffola Gold-चे 5 L-चे 7 नग पाहिजे, 70 नाही.",
                "हो तर ते 70 काढून 7 करा.",
                "Change cart units from 70 to 7 as 70 was a mistake.",
                "Make it seven, not seventy.",
            )
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                for index, text in enumerate(("हो", "हो बोला", "Saffola Gold 5 L-चे 7 नग करा order.")):
                    decision = await providers.interpret(text, call, data.products, "mr-IN")
                    engine.turn(call, text, decision, f"setup-{index}")
                self.assertEqual(call.cart, {"P007": 7})
                for index, correction in enumerate(replies):
                    with self.subTest(text=correction):
                        for step, text in enumerate(("Saffola Gold 5 L चे 70 नग.", "माझी ऑर्डर वाचून सांगा.")):
                            decision = await providers.interpret(text, call, data.products, "mr-IN")
                            engine.turn(call, text, decision, f"reset-{index}-{step}")
                        self.assertEqual(call.offer["total"], 5740000)
                        decision = await providers.interpret(correction, call, data.products, "mr-IN")
                        engine.turn(call, correction, decision, f"correct-{index}")
                        self.assertEqual(call.cart, {"P007": 7})
                        self.assertIsNone(call.pending)
                        self.assertIsNone(call.offer)
                        self.assertIsNone(call.order_id)

    async def test_tts_stream_yields_first_frame_before_upstream_finishes_and_caches_complete_pcm(self):
        first_frame = b"\x01\x02" * 1600
        tail = b"\x04\x05" * 40
        allow_finish = asyncio.Event()
        calls = []

        class SlowSpeech(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield first_frame[:511]
                yield first_frame[511:]
                await allow_finish.wait()
                yield tail

        def respond(request):
            calls.append(json.loads(request.content))
            self.assertEqual(request.url.path, "/text-to-speech/stream")
            return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, stream=SlowSpeech())

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            providers = Providers(client)
            reply = {"language": "hi-IN", "text": "क्या अभी बात कर सकते हैं?"}
            async with aclosing(providers.stream_speech(reply)) as frames:
                self.assertEqual(await asyncio.wait_for(anext(frames), timeout=1), first_frame)
                self.assertFalse(allow_finish.is_set())
                self.assertFalse(providers.audio_cache)
                allow_finish.set()
                self.assertEqual([frame async for frame in frames], [tail])
            self.assertEqual([frame async for frame in providers.stream_speech(reply)], [first_frame, tail])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["output_audio_codec"], "linear16")
        self.assertEqual(calls[0]["speech_sample_rate"], 16000)

    async def test_stream_failure_disconnect_and_success_have_distinct_completion(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "stream.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            call.voice_connected = True
            for index, phrase in enumerate(["yes", "yes", "15 P001", "read back"]):
                engine.turn(call, phrase, local_turn(phrase, call.phase, data.products), f"fixture-{index}")
            reply = call.active_reply
            generation = reply["id"]

            class Speech:
                def __init__(self, fail=False):
                    self.fail = fail
                    self.closed = False

                async def stream_speech(self, reply):
                    try:
                        yield b"\x10\x20"
                        if self.fail:
                            raise ProviderError("upstream reset")
                        yield b"\x30\x40"
                    finally:
                        self.closed = True

            broken = Speech(fail=True)
            self.assertEqual([packet async for packet in stream_reply(call, reply, broken)], [b"\x02\x00\x10\x20"])
            self.assertTrue(broken.closed)
            self.assertIn(generation, call.started_audio)
            self.assertFalse(engine.playback(call, generation))
            dropped = Speech()
            async with aclosing(stream_reply(call, reply, dropped)) as packets:
                await anext(packets)
                call.voice_connected = False
                self.assertEqual([packet async for packet in packets], [])
            self.assertTrue(dropped.closed)
            self.assertFalse(engine.playback(call, generation))
            call.voice_connected = True
            completed = Speech()
            self.assertEqual([packet async for packet in stream_reply(call, reply, completed)],
                             [b"\x02\x00\x10\x20", b"\x02\x00\x30\x40", b"\x00\x00"])
            self.assertTrue(engine.playback(call, generation))

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": ""}))

    async def test_tamil_voice_transcripts_keep_the_substitute_open_until_clear_consent(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "tamil.sqlite3", data))
            call = engine.dial("R031", "voice", "12:00")
            engine.answer(call)
            providers = Providers()
            phrases = ("ஆம்.", "ஆம்.", "Parachute Oru Litar Onnuvenam.", "சாரி.", "Order ஐ solve-ங்க.", "ஆம்.")
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                for index, text in enumerate(phrases):
                    decision = await providers.interpret(text, call, data.products, "ta-IN")
                    engine.turn(call, text, decision, f"tamil-turn-{index}")
                    self.assertIsNone(call.order_id)
                    if 2 <= index < 5:
                        self.assertEqual(call.cart, {})
                        self.assertEqual(call.pending["sku"], "P001")
                        self.assertIn("500 ml", call.active_reply["text"])
            self.assertEqual(call.cart, {"P001": 2})
            self.assertEqual(engine.snapshot(call)["gaps"][0]["substitute_units"], 2)

    async def _tamil_readback(self, directory):
        data = Dataset(WORKBOOK)
        engine = Engine(data, Store(Path(directory) / "tamil.sqlite3", data))
        call = engine.dial("R031", "voice", "12:00")
        engine.answer(call)
        providers = Providers()
        for index, text in enumerate(("ஆம்.", "ஆம்.", "Parachute Oru Litar Onnuvenam.", "ஆம்.", "Order ஐ solve-ங்க.")):
            engine.turn(call, text, await providers.interpret(text, call, data.products, "ta-IN"), f"setup-{index}")
        self.assertEqual(call.phase, "review")
        call.provided_audio.add(call.offer["generation"])
        self.assertTrue(engine.playback(call, call.offer["generation"]))
        return data, engine, call, providers

    async def test_tamil_short_yes_variants_confirm_the_readback(self):
        for phrase in ("ஆமா", "ஆமாங்க", "சரிங்க", "ஆம் ஆம்", "சரி சரி", "ஓகே", "aama", "ஆர்டர் போடுங்க"):
            with self.subTest(phrase=phrase), TemporaryDirectory() as directory:
                data, engine, call, providers = await self._tamil_readback(directory)
                with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                    decision = await providers.interpret(phrase, call, data.products, "ta-IN")
                engine.turn(call, phrase, decision, "confirm", call.offer["id"])
                self.assertEqual(call.status, "confirmed")
                self.assertEqual(engine.snapshot(call)["order"]["order_total_paise"], 35200)

    async def test_tamil_unclear_short_reply_reasks_and_keeps_the_readback(self):
        with TemporaryDirectory() as directory:
            data, engine, call, providers = await self._tamil_readback(directory)
            offer_id = call.offer["id"]
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                for index, phrase in enumerate(("சாரி.", "அம்மா")):
                    decision = await providers.interpret(phrase, call, data.products, "ta-IN")
                    engine.turn(call, phrase, decision, f"unclear-{index}", offer_id)
                    self.assertIsNone(call.order_id)
                    self.assertEqual(call.phase, "review")
                    self.assertEqual(call.offer["id"], offer_id)
                    self.assertEqual(call.active_reply["text"],
                                     "இந்த ஆர்டரை பதிவு செய்யலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.")
                decision = await providers.interpret("ஆம்", call, data.products, "ta-IN")
            engine.turn(call, "ஆம்", decision, "clear-yes", offer_id)
            self.assertEqual(call.status, "confirmed")

    def test_tamil_no_variants_do_not_confirm(self):
        data = Dataset(WORKBOOK)
        for phrase in ("இல்ல", "வேணாம்", "இல்லைங்க"):
            with self.subTest(phrase=phrase):
                self.assertEqual(local_turn(phrase, "review", data.products, cart={"P001": 2}).intent, "reject")

    async def test_audio_cache_keys_on_language_and_exact_text(self):
        def synthesize(request):
            body = json.loads(request.content)
            audio = f"RIFF:{body['language_code']}:{body['text']}".encode()
            return httpx.Response(200, json={"audios": [base64.b64encode(audio).decode()]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(synthesize)) as client:
            providers = Providers(client)
            with patch.object(client, "post", wraps=client.post) as post:
                reply = {"language": "hi-IN", "text": "Parachute 500 ml"}
                first = await providers.synthesize(reply)
                self.assertEqual(await providers.synthesize({**reply, "id": "new-generation"}), first)
                self.assertNotEqual(await providers.synthesize({**reply, "language": "en-IN"}), first)
                self.assertNotEqual(await providers.synthesize({**reply, "text": "Parachute 200 ml"}), first)
            self.assertEqual(post.await_count, 3)

    async def test_r064_code_mixed_voice_replay_reaches_acknowledged_order(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            store = Store(Path(directory) / "r064.sqlite3", data)
            engine = Engine(data, store)
            call = engine.dial("R064", "voice", "10:00")
            engine.answer(call)
            browser, sarvam = FakeMedia(), FakeSarvam()
            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, Providers()))

            async def state_event():
                while (event := await asyncio.wait_for(browser.outbound.get(), 2))["event"] != "state":
                    pass
                return event["call"]

            frame = 0

            async def speak(text, language="hi-IN"):
                nonlocal frame
                first = frame
                await feed_mic(browser, sarvam, 4)
                frame += 4
                await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": text, "language": language,
                                          "start_s": first / 10, "end_s": frame / 10})
                return await state_event()

            try:
                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "ready")
                with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                    await speak("हाँ हाँ, Mahalaxmi Agency से बात हो रही है।")
                    for text in ("आपके पास क्या है?", "आप बताइए आपके पास क्या stock है?", "आपके पास Parachute है?"):
                        availability = await speak(text)
                        self.assertIn("Parachute Coconut Oil 500 ml", availability["reply"]["text"])
                        self.assertFalse(availability["lines"])
                    for text in ("14 Parachute 500 ml.", "10 Parachute 200 ml."):
                        await speak(text)
                    offer_question = await speak("Is that the Aloe Vera one?")
                    self.assertIn("Aloe Vera", offer_question["reply"]["text"])
                    self.assertIsNone(offer_question["gaps"][0]["substitute_sku"])
                    self.assertEqual([line["sku_id"] for line in offer_question["lines"]], ["P001"])
                    for text in ("हाँ हाँ दे दीजिए।", "Saffola Oats 500 g के 14 पैकेट दीजिए।", "हाँ।"):
                        await speak(text)
                    switched = await speak("Can we speak in English?")
                    self.assertEqual(switched["language"], "en-IN")
                    self.assertEqual(await asyncio.wait_for(sarvam.outbound.get(), 2),
                                     {"event": "config.update", "language_code": "en-IN"})
                    await sarvam.inbound.put({"event": "config.updated", "config": {"language_code": "en-IN"}})
                    for text in ("Parachute coconut oil, we had fourteen right earlier, make it fifteen.",
                                 "Give me 10 litres of Saffola Gold", "1 litre"):
                        await speak(text, "en-IN")
                    reviewed = await speak("नहीं धन्यवाद आपका।", "hi-IN")
                    generation = reviewed["offer"]["generation"]
                    self.assertEqual(reviewed["offer"]["total"], 653600)
                    self.assertIn("The billing total is 6536 rupees.", reviewed["reply"]["text"])
                    self.assertIsNone(reviewed["order"])
                    call.provided_audio.add(generation)
                    for kind in ("playing", "played"):
                        await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                            "event": kind, "generation": generation,
                        })})
                    self.assertTrue((await state_event())["offer"]["played"])
                    await feed_mic(browser, sarvam, 2, level=0)
                    frame += 2
                    reminder = await speak("नहीं हो गया order.", "hi-IN")
                    self.assertEqual(reminder["offer"]["generation"], generation)
                    self.assertIsNone(reminder["order"])
                    self.assertEqual(reminder["reply"]["text"], "Should I place that order? Please say yes or no.")
                    final = await speak("yes", "en-IN")
                    self.assertEqual(final["status"], "confirmed")
                    self.assertIn("send it to your distributor", final["reply"]["text"])
                store.deliver_pending()
                acknowledged = store.order(final["order"]["external_order_ref"])
                self.assertEqual(acknowledged["integration_status"], "acknowledged")
                self.assertEqual({line["sku_id"]: line["quantity"] for line in acknowledged["lines"]},
                                 {"P001": 15, "P005": 10, "P006": 10, "P009": 8})
                self.assertEqual([(gap["sku"], gap["selected_original"], gap["substitute_units"])
                                  for gap in final["gaps"]], [("P002", 0, 10), ("P009", 8, None)])
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)

    async def test_openai_errors_switch_to_sarvam_without_repeating_failed_requests(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            openai_url = "https://api.openai.com/v1/responses"
            sarvam_url = "https://api.sarvam.ai/v1/chat/completions"
            refusal = {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]}
            incomplete = {"status": "incomplete", "output": []}
            sarvam_answer = httpx.Response(200, request=httpx.Request("POST", sarvam_url), json={
                "choices": [{"message": {"content": '{"intent":"answer","spoken":"मैं Marico से हूँ।"}'}}],
            })
            for status, body in ((429, {}), (200, refusal), (200, incomplete)):
                with self.subTest(status=status, body=body):
                    providers = Providers()
                    providers.openai, providers.sarvam = "test-openai-key", "test-sarvam-key"
                    failure = httpx.Response(status, request=httpx.Request("POST", openai_url), json=body)
                    with patch("marico.providers.httpx.AsyncClient.post", side_effect=[failure, sarvam_answer, sarvam_answer]) as post:
                        for phrase in ("आप कौन हैं?", "आपने क्यों फोन किया?"):
                            decision = await providers.interpret(phrase, call, data.products, "hi-IN")
                            self.assertEqual((decision._model, decision.intent), (providers.sarvam_chat, "answer"))
                    self.assertEqual([request.args[0] for request in post.call_args_list], [openai_url, sarvam_url, sarvam_url])

    async def test_marathi_voice_lists_stock_and_requires_completed_readback(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            store = Store(Path(directory) / "r069.sqlite3", data)
            engine = Engine(data, store)
            call = engine.dial("R069", "voice", "10:00")
            engine.answer(call)
            providers = Providers()
            self.assertEqual(providers._tts_payload(call.active_reply, "linear16")["speaker"], "ishita_mr_conversational")
            self.assertIn("नमस्कार", call.active_reply["text"])
            browser, sarvam = FakeMedia(), FakeSarvam()
            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, providers))
            frame = 0

            async def state():
                while (event := await asyncio.wait_for(browser.outbound.get(), 2))["event"] != "state":
                    pass
                return event["call"]

            async def speak(text):
                nonlocal frame
                start = frame
                await feed_mic(browser, sarvam, 4)
                frame += 4
                await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": text, "language": "mr-IN",
                                          "start_s": start / 10, "end_s": frame / 10})
                return await state()

            try:
                ready = await asyncio.wait_for(browser.outbound.get(), 2)
                self.assertEqual(ready["recognition_language"], "mr-IN")
                with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                    await speak("हो, City Kirana Store मधून बोलतोय.")
                    stock = await speak("तुमच्याकडे स्टॉकमध्ये काय आहे?")
                    self.assertIn("स्टॉकमध्ये आहेत", stock["reply"]["text"])
                    self.assertFalse(stock["lines"])
                    packs = await speak("तुमच्याकडे पॅराशूट आहे का?")
                    self.assertIn("500 ml चे 26 नग", packs["reply"]["text"])
                    self.assertIn("200 ml", packs["reply"]["text"])
                    await speak("पॅराशूट ५०० एमएलच्या पाच बाटल्या द्या.")
                    quote = await speak("माझी ऑर्डर वाचून सांगा.")
                    self.assertEqual(quote["offer"]["total"], 88000)
                    early = await speak("हो.")
                    self.assertIsNone(early["order"])
                    generation = early["offer"]["generation"]
                    call.provided_audio.add(generation)
                    for kind in ("playing", "played"):
                        await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                            "event": kind, "generation": generation,
                        })})
                    self.assertTrue((await state())["offer"]["played"])
                    await feed_mic(browser, sarvam, 2, level=0)
                    frame += 2
                    final = await speak("हो, ही ऑर्डर नोंदवा.")
                self.assertEqual(final["status"], "confirmed")
                store.deliver_pending()
                order = store.order(final["order"]["external_order_ref"])
                self.assertEqual(order["integration_status"], "acknowledged")
                self.assertEqual(order["order_total_paise"], 88000)
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)

    async def test_voice_provider_cannot_override_clear_cart_corrections(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            call.phase = "shop"
            call.cart.update({"P001": 20, "P006": 10})
            providers = Providers()
            utterances = (
                "और Saffola Gold Oats के 10 packet.",
                "Saffola Masala Oats 10 L और Saffola Gold निकाल दीजिए।",
                "10 piece.",
                "Some of my order so far.",
            )
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected API call")):
                for index, text in enumerate(utterances):
                    turn = await providers.interpret(text, call, data.products, "hi-IN")
                    engine.turn(call, text, turn, f"correction-{index}")
            self.assertEqual(call.cart, {"P001": 20, "P011": 10})
            self.assertIn("3680", call.active_reply["text"])
            self.assertIsNone(call.offer)

    async def test_real_transcript_finals_transition_or_decline_without_model_call(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            for reply, phase, status in (("हाँ, हाँ।", "shop", "active"),
                                         ("हाँ, कर सकता है।", "shop", "active"),
                                         ("नहीं कर सकते।", "availability", "declined"),
                                         ("नहीं, नहीं, बिल्कुल नहीं।", "availability", "declined")):
                with self.subTest(reply=reply):
                    call = engine.dial("R003", "voice", "15:00")
                    engine.answer(call)
                    browser, sarvam = FakeMedia(), FakeSarvam()
                    with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected API call")):
                        task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, Providers()))
                        try:
                            self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "ready")
                            for start, phrase in enumerate(("जी हाँ, Friends Provisions से बात हो रही है।", reply)):
                                await feed_mic(browser, sarvam, 10)
                                await sarvam.inbound.put({"event": "vad.speech_start"})
                                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "interrupt")
                                await sarvam.inbound.put({"event": "transcript.final", "text": phrase,
                                                          "start_s": start, "end_s": start + 0.7})
                                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["text"], phrase)
                                update = await asyncio.wait_for(browser.outbound.get(), 2)
                            self.assertEqual(update["call"]["phase"], phase)
                            self.assertEqual(update["call"]["status"], status)
                            if status == "declined":
                                self.assertEqual(engine.speech_start(call), (False, None))
                                self.assertEqual(call.active_reply["text"], "कोई बात नहीं। आपका धन्यवाद।")
                        finally:
                            await browser.inbound.put({"type": "websocket.disconnect"})
                            await asyncio.wait_for(task, 2)
                            engine.hangup(call)

    async def test_r003_narrows_stock_after_cart_edit_and_reads_back_the_finished_basket(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "r003.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            providers = Providers()

            async def speak(text):
                turn = await providers.interpret(text, call, data.products, "hi-IN")
                engine.turn(call, text, turn, f"r003-{len(call.seen_turns)}")
                return call.active_reply["text"]

            with patch.object(providers, "_post", side_effect=AssertionError("unexpected model call")):
                await speak("हाँ, Friends Provisions से बात हो रही है।")
                self.assertIn("कौन-सा स्टॉक", await speak("हाँ, कर सकता है।"))
                self.assertEqual(call.phase, "shop")
                await speak("Available क्या है?")
                self.assertIn("और कुछ चाहिए?", await speak("Set Wet Hair Gel 250g के 21 piece कर दीजिए।"))
                self.assertIn("20 पीस", await speak("एक काम कीजिए, 21 नहीं, 20 कर दीजिए।"))
                reply = await speak("Parachute में क्या है distributor के पास?")
                self.assertIn("Parachute Coconut Oil 200 ml", reply)
                self.assertNotIn("Saffola", reply)
                self.assertNotIn("Set Wet", reply)
                self.assertEqual(call.cart, {"P014": 20})
                reply = await speak("ठीक है 500 ml के 14 piece कर दीजिए।")
                self.assertIn("14 पीस Parachute Coconut Oil 500 ml", reply)
                self.assertTrue(reply.endswith("और कुछ चाहिए?"))
                self.assertIsNone(call.offer)
                await speak("ठीक है, that's enough.")
                self.assertEqual(call.offer["total"], 446400)
                self.assertIsNone(call.order_id)
                await speak("नहीं।")
                self.assertIsNone(call.order_id)

    async def test_voice_readback_accepts_local_and_model_interpretations_of_done(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "wrap-up.sqlite3", data))
            providers = Providers()
            providers.openai, providers.openai_model = "test-key", "gpt-6.2-sol"
            for phrase, needs_model in (("मेरा order हो गया है जी।", False), ("aur kuch nahi chahiye", False),
                                        ("The basket has everything I came for.", True)):
                with self.subTest(phrase=phrase):
                    call = engine.dial("R003", "voice", "15:00")
                    engine.answer(call)
                    with patch.object(providers, "_openai_turn", return_value=Turn(intent="review")) as model:
                        for index, text in enumerate(("हाँ।", "हाँ।", "14 P001", phrase)):
                            turn = await providers.interpret(text, call, data.products, "hi-IN")
                            engine.turn(call, text, turn, f"wrap-up-{index}")
                    self.assertEqual(model.await_count, int(needs_model))
                    self.assertEqual(call.offer["total"], 246400)
                    self.assertIsNone(call.order_id)
                    engine.hangup(call)

    async def test_model_stock_overview_keeps_the_explicit_brand_and_receives_earlier_turns(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "scope.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            call.phase = "shop"
            greeting = call.messages[0]
            call.messages.extend({"role": "retailer", "language": "hi-IN", "text": f"Turn {i}"} for i in range(10))
            providers = Providers()
            text = "Tell me about Parachute at the depot"
            with patch.object(providers, "_route_model", return_value=Turn(intent="stock_overview")) as model:
                turn = await providers.interpret(text, call, data.products, "hi-IN")
            self.assertEqual(model.call_args.args[0]["conversation"][0], greeting)
            engine.turn(call, text, turn, "scope-model-reply")
            self.assertIn("Parachute Coconut Oil", call.active_reply["text"])
            self.assertNotIn("Saffola", call.active_reply["text"])
            self.assertEqual(call.cart, {})

    async def test_voice_model_answers_context_and_ground_stock_without_mutating_cart(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            providers = Providers()
            providers.sarvam_chat = ""
            question = "आप किस बारे में फोन कर रहे हैं?"
            natural = "जी, आपके स्टोर में कौन-सा सामान फिर से मँगवाना है, उसी बारे में कॉल किया।"
            stock_question = "आपके पास पैराशूट 500 एमएल के पंद्रह पीस हैं क्या?"

            def candidate(turn):
                return httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"), json={
                    "candidates": [{"content": {"parts": [{"text": json.dumps(turn)}]}}],
                })

            with patch("marico.providers.httpx.AsyncClient.post", side_effect=[
                candidate({"intent": "answer", "spoken": natural}),
                candidate({"intent": "stock"}),
                candidate({"intent": "clarify"}),
            ]) as post:
                for index, phrase in enumerate((question, "हाँ।", stock_question, "उसी के पंद्रह भेज दो")):
                    decision = await providers.interpret(phrase, call, data.products, "hi-IN")
                    engine.turn(call, phrase, decision, f"turn-{index}")
                    if phrase == question:
                        self.assertEqual(call.phase, "identity")
                        self.assertEqual(call.active_reply["text"], natural)
                    if phrase == stock_question:
                        self.assertEqual(call.phase, "shop")
                        self.assertIn("134 पीस", call.active_reply["text"])
                        self.assertEqual(call.cart, {})
                last_request = post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
                self.assertIn(stock_question, last_request)
                self.assertIn('"focus": "P001"', last_request)
            self.assertEqual(call.cart, {"P001": 15})
            self.assertIsNone(call.order_id)

    async def test_voice_model_failure_cannot_turn_a_stock_question_into_an_edit(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            call.phase = "shop"
            providers = Providers()
            providers.sarvam_chat = ""
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=httpx.ConnectError("test outage")):
                decision = await providers.interpret("Do you have 15 P001?", call, data.products, "en-IN")
            self.assertEqual(decision.intent, "stock")
            self.assertEqual(decision._source, "fallback (Gemini connection)")
            engine.turn(call, "Do you have 15 P001?", decision, "offline-stock")
            self.assertEqual(call.cart, {})
            self.assertIn("134 पीस", call.active_reply["text"])

    async def test_voice_model_cannot_read_the_word_one_as_order_consent(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            call.phase = "shop"
            providers = Providers()
            providers.openai, providers.sarvam, providers.gemini = "test-key", "", ""
            question = "Is the Parachute 500 ml one the same as usual?"
            mistake = Turn.model_validate({
                "intent": "edit", "lines": [{"sku": "P001", "quantity": 1, "evidence": question}],
            })
            with patch.object(providers, "_openai_turn", return_value=mistake) as model:
                decision = await providers.interpret(question, call, data.products, "en-IN")
                model.assert_awaited_once()
            engine.turn(call, question, decision, "question")
            self.assertEqual(decision.intent, "clarify")
            self.assertFalse(call.cart)

    async def test_voice_price_followup_uses_the_open_offer(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "offer.sqlite3", data))
            call = engine.dial("R064", "voice", "10:00")
            engine.answer(call)
            providers = Providers()
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=AssertionError("unexpected model call")):
                phrases = ("हाँ", "हाँ", "10 P002", "How much would that cost?")
                for index, phrase in enumerate(phrases):
                    turn = await providers.interpret(phrase, call, data.products, "hi-IN")
                    engine.turn(call, phrase, turn, f"turn-{index}")
                self.assertIn("1000 रुपये", call.active_reply["text"])
                self.assertEqual(call.pending["sku"], "P005")
                self.assertFalse(call.cart)
                turn = await providers.interpret("हाँ", call, data.products, "hi-IN")
                engine.turn(call, "हाँ", turn, "accept-offer")
            self.assertEqual(call.cart, {"P005": 10})
            self.assertIsNone(call.order_id)

    async def test_voice_model_switches_on_overload_without_retrying_primary_next_turn(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            providers = Providers()
            providers.sarvam_chat = ""
            providers.model, providers.fallback_model = "primary", "backup"
            request = httpx.Request("POST", "https://example.invalid")
            overload = httpx.Response(503, request=request)
            answer = httpx.Response(200, request=request, json={
                "candidates": [{"content": {"parts": [{"text": '{"intent":"answer","spoken":"मैं Marico से हूँ।"}'}]}}],
            })
            with patch("marico.providers.httpx.AsyncClient.post", side_effect=[overload, answer, answer]) as post:
                for phrase in ("आप कौन हैं?", "आपने क्यों फोन किया?"):
                    result = await providers.interpret(phrase, call, data.products, "hi-IN")
                    self.assertEqual((result._model, result.intent), ("backup", "answer"))
                routes = [c.args[0].rsplit("/", 1)[-1] for c in post.call_args_list]
                self.assertEqual(routes, ["primary:generateContent", "backup:generateContent", "backup:generateContent"])

    async def test_sarvam_conversation_without_gemini_access(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "intents.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            providers = Providers()
            providers.sarvam, providers.gemini = "test-only", ""
            self.assertTrue(providers.voice_ready)
            content = '{"intent":"answer","spoken":"जी, मैं ऑर्डर में मदद करने के लिए Marico से कॉल कर रहा हूँ।"}'
            url = "https://api.sarvam.ai/v1/chat/completions"
            answer = httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [{"message": {"content": content}}]})
            with patch("marico.providers.httpx.AsyncClient.post", return_value=answer) as post:
                decision = await providers.interpret("आप किस काम के लिए बात कर रहे हैं?", call, data.products, "hi-IN")
                self.assertEqual(post.call_args.args[0], url)
            self.assertEqual((decision._model, decision.intent), (providers.sarvam_chat, "answer"))
            engine.turn(call, "आप किस काम के लिए बात कर रहे हैं?", decision, "sarvam-turn")
            self.assertEqual(call.active_reply["text"], json.loads(content)["spoken"])

    async def test_recognition_language_switch_and_visible_final_on_interpretation_error(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "voice.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            browser = FakeMedia()
            sarvam = FakeSarvam()

            class UnavailableTurns:
                async def interpret(self, text, call, products, detected):
                    raise ProviderError("Turn interpretation timed out.")

            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, UnavailableTurns()))
            try:
                async def next_event():
                    return await asyncio.wait_for(browser.outbound.get(), timeout=2)

                self.assertEqual((await next_event())["recognition_language"], "hi-IN")
                await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                    "event": "recognition_language", "language": "en-IN",
                })})
                sent = await asyncio.wait_for(sarvam.outbound.get(), timeout=2)
                self.assertEqual(sent, {"event": "config.update", "language_code": "en-IN"})
                await sarvam.inbound.put({"event": "config.updated", "config": {"language_code": "en-IN"}})
                self.assertEqual(await next_event(), {"event": "recognition_language", "language": "en-IN"})
                await feed_mic(browser, sarvam, 10)
                await sarvam.inbound.put({"event": "vad.speech_start"})
                self.assertEqual((await next_event())["event"], "interrupt")
                await sarvam.inbound.put({"event": "transcript.final", "text": "Please repeat", "start_s": 0, "end_s": 1})
                self.assertEqual(await next_event(), {"event": "transcript_final", "text": "Please repeat"})
                self.assertEqual((await next_event())["event"], "error")
                self.assertIn("Please repeat", [message["text"] for message in (await next_event())["call"]["messages"]])
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, timeout=2)

    async def test_voice_marker_needs_audio_and_post_playback_start(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            store = Store(Path(directory) / "voice.sqlite3", data)
            engine = Engine(data, store)
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            for index, phrase in enumerate(["yes", "yes", "15 P001", "read back"]):
                engine.turn(call, phrase, local_turn(phrase, call.phase, data.products), f"fixture-{index}")
            browser = FakeMedia()
            sarvam = FakeSarvam()

            class FakeTurns:
                async def interpret(self, text, call, products, detected):
                    return local_turn(text, call.phase, products)

            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, FakeTurns()))

            async def next_event(name):
                while True:
                    result = await asyncio.wait_for(browser.outbound.get(), timeout=2)
                    if result["event"] == name:
                        return result

            async def marker(kind, generation):
                await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                    "event": kind, "generation": generation,
                })})

            await next_event("ready")
            first = call.offer["generation"]
            self.assertFalse(engine.playback(call, first))
            call.started_audio.add(first)
            await marker("playing", first)
            await marker("played", first)
            await feed_mic(browser, sarvam, 1)
            self.assertFalse(call.offer["played"])
            call.provided_audio.add(first)
            await marker("played", first)
            await feed_mic(browser, sarvam, 1)
            self.assertFalse(call.offer["played"])
            await marker("playing", first)
            await marker("played", first)
            await next_event("state")
            await feed_mic(browser, sarvam, 2)
            await sarvam.inbound.put({"event": "vad.speech_start"})
            await sarvam.inbound.put({"event": "transcript.final", "text": "My order is done.", "start_s": 0.25, "end_s": 0.4})
            blocked = await next_event("state")
            self.assertIsNone(blocked["call"]["order"])
            self.assertEqual(blocked["call"]["offer"]["generation"], first)
            self.assertEqual(blocked["call"]["reply"]["text"], "क्या यही ऑर्डर लगा दूँ? हाँ या नहीं बताइए।")
            await feed_mic(browser, sarvam, 3)
            await sarvam.inbound.put({"event": "vad.speech_start"})
            await sarvam.inbound.put({"event": "transcript.final", "text": "My order is done.", "start_s": 0.5, "end_s": 0.7})
            captured = await next_event("state")
            self.assertEqual(captured["call"]["status"], "confirmed")
            self.assertEqual(captured["call"]["order"]["order_total_paise"], 264000)
            await browser.inbound.put({"type": "websocket.disconnect"})
            await asyncio.wait_for(task, timeout=2)

    async def test_voice_confirmation_uses_the_playback_boundary_within_one_microphone_frame(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "voice.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            for index, phrase in enumerate(("हाँ।", "हाँ।", "Saffola Oats.", "1 kg के 40 pack दे दीजिए।", "नहीं।")):
                turn = local_turn(phrase, call.phase, data.products, call.focus, call.pending, cart=call.cart)
                engine.turn(call, phrase, turn, f"fixture-{index}")
            generation = call.offer["generation"]
            call.provided_audio.add(generation)
            browser, sarvam = FakeMedia(), FakeSarvam()
            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, FakeVoiceProvider()))

            async def status(name):
                while True:
                    result = await asyncio.wait_for(browser.outbound.get(), 2)
                    if result["event"] == name:
                        return result["call"]

            async def control(event, **fields):
                await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                    "event": event, "generation": generation, **fields,
                })})

            async def say(text, start, end):
                await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": text, "start_s": start, "end_s": end})
                return await status("state")

            try:
                await status("ready")
                await control("playing")
                await feed_mic(browser, sarvam, 1)
                early = await say("कर दीजिए।", 0.01, 0.1)
                self.assertIsNone(early["order"])
                self.assertEqual(early["offer"]["generation"], generation)
                self.assertFalse(early["offer"]["played"])

                await feed_mic(browser, sarvam, 1, level=0)
                await control("played", next_frame_offset_s=0.035)
                self.assertTrue((await status("state"))["offer"]["played"])
                voiced = b"\xb0\x04\x50\xfb"
                await browser.inbound.put({"type": "websocket.receive", "bytes": bytes(1280) + voiced * 480})
                await asyncio.wait_for(sarvam.outbound.get(), 2)
                await feed_mic(browser, sarvam, 1)
                result = await say("हाँ, कर दीजिए।", 0.19, 0.39)
                self.assertEqual(result["status"], "confirmed")
                self.assertEqual(result["order"]["order_total_paise"], 1120000)
                self.assertEqual(sum(event["code"] == "READBACK_CREATED" for event in result["trace"]), 1)
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)

    async def test_voice_drops_unvoiced_finals_and_overlapping_assistant_echo(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "voice.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            original_reply = call.active_reply
            call.provided_audio.add(original_reply["id"])
            browser, sarvam = FakeMedia(), FakeSarvam()
            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, Providers()))

            async def next_event():
                return await asyncio.wait_for(browser.outbound.get(), 2)

            async def final(text, start, end, *, vad=True):
                if vad:
                    await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": text, "start_s": start, "end_s": end})

            try:
                self.assertEqual((await next_event())["event"], "ready")
                await feed_mic(browser, sarvam, 2, level=0)
                await final("Thank you for watching", 0.0, 0.2)
                self.assertEqual(await next_event(), {"event": "speech_ignored"})
                self.assertEqual(call.active_reply, original_reply)

                await feed_mic(browser, sarvam, 2)
                await final("Please place the order", 0.2, 0.4, vad=False)
                self.assertEqual(await next_event(), {"event": "speech_ignored"})

                await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                    "event": "playing", "generation": original_reply["id"],
                })})
                await feed_mic(browser, sarvam, 2)
                await final(original_reply["text"], 0.4, 0.6)
                self.assertEqual((await next_event())["event"], "interrupt")
                self.assertEqual(await next_event(), {"event": "speech_ignored"})
                self.assertEqual([message["role"] for message in call.messages], ["agent"])

                await feed_mic(browser, sarvam, 2)
                await final("हाँ।", 0.6, 0.8)
                self.assertEqual((await next_event())["event"], "transcript_final")
                snapshot = (await next_event())["call"]
                self.assertEqual(snapshot["phase"], "availability")
                self.assertIsNone(snapshot["order"])
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)

    async def test_voice_timing_links_one_word_interruption_to_the_final_turn(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            engine = Engine(data, Store(Path(directory) / "voice.sqlite3", data))
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            for index, phrase in enumerate(("yes", "yes", "10 P001", "read back")):
                engine.turn(call, phrase, local_turn(phrase, call.phase, data.products), f"fixture-{index}")
            generation = call.offer["generation"]
            call.provided_audio.add(generation)
            browser, sarvam = FakeMedia(), FakeSarvam()
            providers = Providers()
            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, providers))
            try:
                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "ready")
                await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                    "event": "playing", "generation": generation,
                })})
                await feed_mic(browser, sarvam, 1, level=0)
                await feed_mic(browser, sarvam, 2)
                await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": "रुको।", "start_s": 0.1, "end_s": 0.3})
                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "transcript_final")
                interrupt = await asyncio.wait_for(browser.outbound.get(), 2)
                self.assertEqual(interrupt["generation"], generation)
                self.assertAlmostEqual(interrupt["estimated_onset_s"], 0.1)
                result = await asyncio.wait_for(browser.outbound.get(), 2)
                timing = result["turn_timing"]
                self.assertEqual(timing["turn_id"], interrupt["turn_id"])
                self.assertEqual((timing["intent"], timing["words"], timing["speech_end_s"]), ("wait", 1, 0.3))
                self.assertGreaterEqual(timing["processing_ms"], 0)
                self.assertIsNone(result["call"]["offer"])
                self.assertIsNone(result["call"]["order"])
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)

    async def test_voice_disconnect_during_confirmation_leaves_no_order(self):
        with TemporaryDirectory() as directory:
            data = Dataset(WORKBOOK)
            store = Store(Path(directory) / "voice.sqlite3", data)
            engine = Engine(data, store)
            call = engine.dial("R003", "voice", "15:00")
            engine.answer(call)
            for index, text in enumerate(("yes", "yes", "10 P001", "read back")):
                engine.turn(call, text, local_turn(text, call.phase, data.products), f"fixture-{index}")
            generation = call.offer["generation"]
            call.provided_audio.add(generation)
            browser, sarvam = FakeMedia(), FakeSarvam()
            interpreting = asyncio.Event()

            class SlowTurns:
                async def interpret(self, text, call, products, detected):
                    interpreting.set()
                    await asyncio.Future()

            task = asyncio.create_task(bridge_voice(browser, sarvam, engine, call, SlowTurns()))
            try:
                self.assertEqual((await asyncio.wait_for(browser.outbound.get(), 2))["event"], "ready")
                for kind in ("playing", "played"):
                    await browser.inbound.put({"type": "websocket.receive", "text": json.dumps({
                        "event": kind, "generation": generation,
                    })})
                self.assertTrue((await asyncio.wait_for(browser.outbound.get(), 2))["call"]["offer"]["played"])
                await feed_mic(browser, sarvam, 3)
                await sarvam.inbound.put({"event": "vad.speech_start"})
                await sarvam.inbound.put({"event": "transcript.final", "text": "हाँ।", "start_s": 0.1, "end_s": 0.3})
                await asyncio.wait_for(interpreting.wait(), 2)
            finally:
                await browser.inbound.put({"type": "websocket.disconnect"})
                await asyncio.wait_for(task, 2)
            self.assertEqual(call.status, "interrupted")
            self.assertIsNone(call.offer)
            self.assertFalse(store.activity()["orders"])
            self.assertEqual(store.balances("D001")["P001"], 134)
