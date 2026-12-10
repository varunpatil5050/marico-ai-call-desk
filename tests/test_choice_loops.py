"""Regression tests for calls that got stuck re-asking an open item question.

A live Marathi call kept repeating "which pack do you want?" while the retailer said no,
"enough for today", "confirm the order" and "make the bill". The same loop happened in every
language, so the decline and finish phrases are checked for all eight supported locales.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from marico.data import Dataset
from marico.engine import MAX_CHOICE_REPEATS, Engine
from marico.interpret import Turn, ends_order, is_negative, local_turn, preface_only, quantity_replacement
from marico.store import Store


WORKBOOK = Path(__file__).resolve().parents[1] / "Marico_Synthetic_Data.xlsx"
HAIR_CREAM = "P016"

# locale: (plain no, finished, asks for the bill or to confirm)
ENDINGS = {
    "en-IN": ("No.", "That's enough for today.", "Generate the bill please."),
    "hi-IN": ("नहीं।", "बस इतना ही।", "बिल बना दो।"),
    "ta-IN": ("இல்லை.", "போதும்.", "பில் போடுங்க."),
    "mr-IN": ("नाही.", "काहीच नाही.", "Bill generate करा please."),
    "gu-IN": ("ના.", "બસ.", "બિલ બનાવો."),
    "te-IN": ("లేదు.", "చాలు.", "బిల్ చేయండి."),
    "kn-IN": ("ಇಲ್ಲ.", "ಸಾಕು.", "ಬಿಲ್ ಮಾಡಿ."),
    "bn-IN": ("না।", "যথেষ্ট।", "বিল দিন।"),
}


class ChoiceLoopTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.data = Dataset(WORKBOOK)

    def shop(self, locale, cart=None):
        # A fresh store per call: a retailer may have only one open call.
        self.store = Store(self.directory / f"loops-{len(list(self.directory.iterdir()))}.sqlite3", self.data)
        self.engine = Engine(self.data, self.store)
        call = self.engine.dial("R003", "voice", "15:00")
        self.engine.answer(call)
        call.language = locale
        call.phase = "shop"
        call.cart.update(cart if cart is not None else {HAIR_CREAM: 10})
        return call

    def say(self, call, text, turn=None, completed_offer_id=None):
        if turn is None:
            turn = local_turn(text, call.phase, self.data.products, call.focus, call.pending,
                              retailer_name=call.retailer["name"], cart=call.cart,
                              stock_browsing=call.stock_browsing, stock_scope=call.stock_scope)
        self.engine.turn(call, text, turn, str(len(call.seen_turns)), completed_offer_id)
        return call.messages[-1]["text"]

    def open_pack_choice(self, call):
        self.say(call, "Saffola Gold.")
        self.assertEqual(call.pending["kind"], "catalog_pack")
        self.assertEqual(call.pending["skus"], ["P006", "P007"])

    def assert_read_back(self, call, cart):
        self.assertIsNone(call.pending)
        self.assertEqual(call.phase, "review")
        self.assertEqual({line["sku_id"]: line["quantity"] for line in call.offer["lines"]}, cart)

    def test_marathi_transcript_reaches_read_back_and_confirms(self):
        call = self.shop("mr-IN", cart={})
        self.say(call, "Parachute Hair Cream 100 g चे 10 नग द्या.")
        self.say(call, "नाही.")
        self.assertEqual(call.phase, "review")
        self.assertEqual(self.say(call, "एक काम करा."), "हो, सांगा.")
        self.assertEqual((call.cart, call.offer, call.phase), ({HAIR_CREAM: 10}, None, "shop"))
        self.open_pack_choice(call)
        reply = self.say(call, "10-च्या जागी 9 करा, Parachute Oats.")
        self.assertEqual(call.cart, {HAIR_CREAM: 9})
        self.assertIn("9 नग", reply)
        self.assertNotIn("Saffola Oats", reply)
        self.open_pack_choice(call)
        reply = self.say(call, "अ नाही, enough for today.")
        self.assert_read_back(call, {HAIR_CREAM: 9})
        self.assertIn("684 रुपये", reply)
        self.assertIn("CHOICE_DROPPED", {event["code"] for event in call.trace})
        call.offer["played"] = True
        self.say(call, "Order confirm करा.", completed_offer_id=call.offer["id"])
        self.assertEqual(call.status, "confirmed")
        self.assertEqual(self.store.order(call.order_id)["order_total_paise"], 68400)

    def test_every_transcript_ending_drops_the_open_pack_choice(self):
        for text in ("अ नाही, enough for today.", "Order confirm करा.", "नाही, order झाली आहे.", "बिल्या.",
                     "Bill generate करा please.", "काहीच नाही.", "यातलं काहीच नाही पाहिजे मला.", "Nothing."):
            with self.subTest(text=text):
                call = self.shop("mr-IN")
                self.open_pack_choice(call)
                self.say(call, text)
                self.assert_read_back(call, {HAIR_CREAM: 10})

    def test_decline_or_finish_drops_the_open_choice_in_every_language(self):
        for locale, phrases in ENDINGS.items():
            for text in phrases:
                with self.subTest(locale=locale, text=text):
                    self.assertTrue(is_negative(text) if text == phrases[0] else ends_order(text))
                    call = self.shop(locale)
                    self.open_pack_choice(call)
                    self.say(call, text)
                    self.assertEqual(call.status, "active")
                    self.assert_read_back(call, {HAIR_CREAM: 10})
                    self.assertEqual(call.messages[-1]["language"], locale)

    def test_finish_without_open_choice_reads_back_in_every_language(self):
        for locale, (_, finished, bill) in ENDINGS.items():
            for text in (finished, bill):
                with self.subTest(locale=locale, text=text):
                    call = self.shop(locale)
                    self.say(call, text)
                    self.assert_read_back(call, {HAIR_CREAM: 10})

    def test_model_confirm_or_decline_intents_also_drop_the_choice(self):
        for locale in ENDINGS:
            for intent in ("confirm", "decline"):
                with self.subTest(locale=locale, intent=intent):
                    call = self.shop(locale)
                    self.open_pack_choice(call)
                    self.say(call, "garbled reply", Turn(intent=intent))
                    self.assertEqual(call.status, "active")
                    self.assert_read_back(call, {HAIR_CREAM: 10})

    def test_same_question_is_not_repeated_more_than_twice(self):
        for locale in ENDINGS:
            with self.subTest(locale=locale):
                call = self.shop(locale)
                self.open_pack_choice(call)
                for _ in range(MAX_CHOICE_REPEATS):
                    # A model that maps an unclear reply to "read back" re-asks the open choice.
                    self.assertIn("Saffola Gold 5", self.say(call, "hmm", Turn(intent="review")))
                    self.assertEqual(call.pending["kind"], "catalog_pack")
                self.say(call, "hmm", Turn(intent="review"))
                self.assert_read_back(call, {HAIR_CREAM: 10})
                self.assertIn("CHOICE_LOOP_STOPPED", {event["code"] for event in call.trace})
                agent = [message["text"] for message in call.messages if message["role"] == "agent"]
                self.assertLessEqual(agent.count(agent[-2]), MAX_CHOICE_REPEATS)

    def test_loop_with_empty_cart_hands_over_to_a_person(self):
        call = self.shop("hi-IN", cart={})
        self.open_pack_choice(call)
        for _ in range(MAX_CHOICE_REPEATS + 1):
            self.say(call, "hmm", Turn(intent="review"))
        self.assertEqual(call.status, "human")
        self.assertIsNone(call.order_id)

    def test_preface_keeps_the_cart_and_invites_the_change_in_every_language(self):
        prefaces = {"en-IN": "Do one thing.", "hi-IN": "एक काम कीजिए।", "mr-IN": "एक काम करा.",
                    "ta-IN": "ஒன்னு பண்ணுங்க.", "gu-IN": "એક કામ કરો.", "te-IN": "ఒక పని చేయండి.",
                    "kn-IN": "ಒಂದು ಕೆಲಸ ಮಾಡಿ.", "bn-IN": "একটা কাজ করুন।"}
        for locale, text in prefaces.items():
            with self.subTest(locale=locale):
                self.assertTrue(preface_only(text))
                call = self.shop(locale)
                self.say(call, ENDINGS[locale][1])
                self.assertEqual(call.phase, "review")
                self.say(call, text)
                self.assertEqual(call.messages[-1]["text"], self.engine._phrase(call, "go_ahead"))
                self.assertEqual((call.cart, call.phase, call.clarification_attempts), ({HAIR_CREAM: 10}, "shop", 0))

    def test_instead_of_count_corrections(self):
        for text in ("10-च्या जागी 9 करा", "10 च्या जागी 9 करा", "10 की जगह 9 कर दो", "एक काम करा 10 वरून 9 करा"):
            with self.subTest(text=text):
                self.assertEqual(quantity_replacement(text), (10, 9))
        call = self.shop("hi-IN")
        self.say(call, "10 की जगह 9 कर दो")
        self.assertEqual(call.cart, {HAIR_CREAM: 9})

    def test_read_back_finish_phrases_ask_for_a_clear_answer(self):
        call = self.shop("mr-IN")
        self.say(call, "काहीच नाही.")
        offer = call.offer
        offer["played"] = True
        for text in ("बिल्या.", "नाही, order झाली आहे."):
            with self.subTest(text=text):
                self.assertEqual(self.say(call, text), self.engine._phrase(call, "confirm_again"))
                self.assertIs(call.offer, offer)
                self.assertIsNone(call.order_id)


if __name__ == "__main__":
    unittest.main()
