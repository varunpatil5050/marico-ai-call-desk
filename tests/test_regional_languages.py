import unittest
from pathlib import Path
from string import Formatter
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marico.data import Dataset
from marico.engine import COPY, Engine, callback_slot
from marico.interpret import LineIntent, Turn, callback_preference, local_turn
from marico.providers import Providers
from marico.regional_copy import REGIONAL_COPY
from marico.store import Store


WORKBOOK = Path(__file__).resolve().parents[1] / "Marico_Synthetic_Data.xlsx"
# These are the workbook retailers' local calling windows, not arbitrary locale fixtures.
RETAILERS = (
    ("R005", "17:00", "gu-IN", "નમસ્તે", "હા", "તમારી પાસે પેરાશૂટ ૫૦૦ મિલી સ્ટોકમાં છે?",
     "પેરાશૂટ ૫૦૦ મિલી ભાવ કેટલો છે?", "પેરાશૂટ ૫૦૦ મિલી પાંચ નંગ આપો", "૫ નહીં ૭ નંગ આપો",
     "ઓર્ડર વાંચો", "હા ઓર્ડર મૂકો", "કાલે સાંજે છ વાગે ફોન કરો", "18:00"),
    ("R013", "15:00", "te-IN", "నమస్కారం", "అవును", "మీ దగ్గర పారాచూట్ ౫౦౦ మిల్లీలీటర్ స్టాక్ ఉందా?",
     "పారాచూట్ ౫౦౦ మిల్లీలీటర్ ధర ఎంత?", "పారాచూట్ ౫౦౦ మిల్లీలీటర్ ఐదు యూనిట్లు ఇవ్వండి",
     "౫ కాదు ౭ యూనిట్లు ఇవ్వండి", "ఆర్డర్ చదవండి", "అవును ఆర్డర్ పెట్టండి",
     "రేపు సాయంత్రం నాలుగు గంటలకు కాల్ చేయండి", "16:00"),
    ("R015", "10:00", "kn-IN", "ನಮಸ್ಕಾರ", "ಹೌದು", "ಪ್ಯಾರಾಚೂಟ್ ೫೦೦ ಎಂಎಲ್ ಸ್ಟಾಕ್ ಇದೆಯಾ?",
     "ಪ್ಯಾರಾಚೂಟ್ ೫೦೦ ಎಂಎಲ್ ಬೆಲೆ ಎಷ್ಟು?", "ಪ್ಯಾರಾಚೂಟ್ ೫೦೦ ಎಂಎಲ್ ಐದು ಪೀಸ್ ಕೊಡಿ",
     "೫ ಅಲ್ಲ ೭ ಪೀಸ್ ಕೊಡಿ", "ಆರ್ಡರ್ ಓದಿ", "ಹೌದು ಆರ್ಡರ್ ಮಾಡಿ",
     "ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಹನ್ನೊಂದು ಗಂಟೆಗೆ ಕರೆ ಮಾಡಿ", "11:00"),
    ("R017", "15:00", "bn-IN", "নমস্কার", "হ্যাঁ", "প্যারাশুট ৫০০ মিলি মজুত আছে?",
     "প্যারাশুট ৫০০ মিলি দাম কত?", "প্যারাশুট ৫০০ মিলি পাঁচটি দিন", "৫টি নয় ৭টি দিন",
     "অর্ডারটি পড়ে বলুন", "হ্যাঁ অর্ডার দিন", "আগামীকাল বিকেল চারটায় আবার ফোন করুন", "16:00"),
)


class RegionalLanguageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        data = Dataset(WORKBOOK)
        self.engine = Engine(data, Store(Path(directory.name) / "locales.sqlite3", data))
        self.providers = Providers()

    def fields(self, text):
        return {key for _, key, _, _ in Formatter().parse(text) if key}

    def test_every_reply_is_localized_with_unchanged_data_fields(self):
        for locale, messages in REGIONAL_COPY.items():
            with self.subTest(locale=locale):
                self.assertEqual(messages.keys(), COPY.keys())
                for key, text in messages.items():
                    self.assertEqual(self.fields(text), self.fields(COPY[key][0]), key)
                    self.assertNotEqual(text, COPY[key][0], key)

    async def say(self, call, words, completed_offer_id=None):
        turn = await self.providers.interpret(words, call, self.engine.data.products, call.language)
        self.engine.turn(call, words, turn, str(len(call.seen_turns)), completed_offer_id)
        return turn

    async def test_regional_voice_orders_bind_consent_to_the_revised_cart(self):
        for retailer, time, locale, greeting, yes, stock, price, add, edit, review, confirm, _, _ in RETAILERS:
            with self.subTest(retailer=retailer, locale=locale):
                call = self.engine.dial(retailer, "voice", time)
                self.assertEqual(call.language, locale)
                self.engine.answer(call)
                self.assertTrue(call.active_reply["text"].startswith(greeting))
                payload = self.providers._tts_payload(call.active_reply, "wav")
                self.assertEqual(payload["language_code"], locale)
                self.assertIn(f"_{locale[:2]}_", payload["speaker"])
                with patch.object(self.providers, "_post", side_effect=AssertionError("unexpected model call")):
                    await self.say(call, yes)
                    await self.say(call, yes)
                    self.assertEqual(call.phase, "shop")
                    self.assertEqual((await self.say(call, stock)).intent, "stock")
                    self.assertEqual((await self.say(call, price)).intent, "price")
                    self.assertEqual(call.cart, {})
                    await self.say(call, add)
                    self.assertEqual(call.cart, {"P001": 5})
                    await self.say(call, review)
                    initial_offer = call.offer
                    initial_offer["played"] = True
                    await self.say(call, edit)
                    self.assertEqual(call.cart, {"P001": 7})
                    self.assertIsNone(call.offer)
                    await self.say(call, confirm, initial_offer["id"])
                    self.assertIsNone(call.order_id)
                    self.assertNotEqual(call.offer["id"], initial_offer["id"])
                    call.offer["played"] = True
                    await self.say(call, confirm, call.offer["id"])
                self.engine.store.deliver_pending()
                order = self.engine.store.order(call.order_id)
                self.assertEqual(order["retailer_id"], retailer)
                self.assertEqual(order["lines"][0]["quantity"], 7)
                self.assertEqual(order["order_total_paise"], 123200)
                self.assertEqual(order["integration_status"], "acknowledged")

    async def test_regional_callback_times_respect_the_retailer_window(self):
        for retailer, time, locale, _, yes, *_, callback, expected in RETAILERS:
            with self.subTest(locale=locale):
                call = self.engine.dial(retailer, "voice", time)
                self.engine.answer(call)
                await self.say(call, yes)
                self.assertEqual((await self.say(call, callback)).intent, "callback")
                self.assertEqual(call.status, "callback")
                followup = self.engine.store.activity()["followups"][0]
                self.assertEqual(followup["callback_time_ist"], expected)
                self.assertTrue(followup["callback_start_ist"].endswith(f"{expected}:00"))

    async def test_language_switch_keeps_active_cart_and_requires_a_new_readback(self):
        call = self.engine.dial("R017", "text", "15:00")
        self.engine.answer(call)
        for words in ("হ্যাঁ", "হ্যাঁ", "প্যারাশুট ৫০০ মিলি পাঁচটি দিন", "অর্ডারটি পড়ে বলুন"):
            await self.say(call, words)
        self.assertIsNotNone(call.offer)
        await self.say(call, "switch to English")
        self.assertEqual(call.language, "en-IN")
        self.assertEqual(call.cart, {"P001": 5})
        self.assertIsNone(call.offer)

    def test_compound_counts_and_invalid_units(self):
        products = self.engine.data.products
        for phrase, expected in (("two dozen", 24), ("twenty five", 25), ("2.5", None), ("-5", None)):
            with self.subTest(phrase=phrase):
                turn = local_turn(f"send {phrase} Parachute 500 ml", "shop", products)
                self.assertEqual(turn.lines[0].quantity, expected)

    def test_hindi_callback_time_and_contextual_sku_validation(self):
        phrase = "कल शाम चार बजे कॉल करिए"
        self.assertEqual(callback_preference(phrase), ("16:00", "at"))
        call = self.engine.dial("R003", "text", "15:00")
        start, _ = callback_slot(phrase, "16:00", "at", call.simulated_at, call.retailer["window"])
        self.assertTrue(start.endswith("16:00:00"))
        text = "send ten of that"
        fallback = local_turn(text, "shop", self.engine.data.products, focus="P001", cart={"P001": 10})
        inaccurate = Turn(intent="edit", lines=[LineIntent(sku="P006", quantity=10, evidence=text)])
        result = self.providers._validate_model_turn(inaccurate, fallback, "simulated", text)
        self.assertEqual(result.lines[0].sku, "P001")


if __name__ == "__main__":
    unittest.main()
