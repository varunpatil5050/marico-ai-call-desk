import re
import unicodedata
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr

from . import regional_speech as regional
from .locales import LANGUAGE_NAMES, LocaleCode


class LineIntent(BaseModel):
    sku: str = ""
    quantity: int | None = Field(default=None, ge=1, le=10000)
    unit: Literal["units", "boxes", "per_box", "litres", "unknown"] = "units"
    operation: Literal["set", "add", "remove", "repeat"] = "set"
    evidence: str = ""


class Turn(BaseModel):
    intent: Literal[
        "identity_yes", "wrong_person", "available", "decline", "opt_out", "repeat",
        "edit", "cart_summary", "review", "confirm", "reject", "recommend", "shelf_stock", "upsell", "accept_suggestion",
        "price", "stock", "stock_overview", "stock_more", "purchase_history", "offer_details", "discount", "acknowledge",
        "callback", "complaint", "human", "insight", "switch", "answer", "wait", "clarify", "fragment",
    ] = "clarify"
    language: LocaleCode | None = None
    lines: list[LineIntent] = Field(default_factory=list, max_length=12)
    spoken: str = Field(default="", max_length=180)
    _source: str | None = PrivateAttr(default=None)
    _model: str | None = PrivateAttr(default=None)


def normalize(text):
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in normalized).strip()


# Short Tamil replies as speech recognition returns them: honorific -ங்க forms, clipped ஆமா,
# repeated yes, and romanised output. "சாரி" (sorry) stays out: it is often a misheard சரி,
# so it is treated as unclear and re-asked, never as consent.
TAMIL_YES = (r"(?:ஆம்|ஆமா|ஆமாம்|ஆமாங்க|ஆம்ங்க|ஆமாம்ங்க|சரி|சரிங்க|ஓகே|ஓகேங்க|ஹாம்|ஆங்"
             r"|aam|aama|aamaa|aamam|sari|seri|saringa|seringa)")
TAMIL_NO = r"(?:இல்லை|இல்ல|இல்லைங்க|இல்லங்க|வேண்டாம்|வேணாம்|வேண்டாங்க|வேணாங்க|illa|illai|venam|vendam)"
TAMIL_ORDER_CONFIRMATION = re.compile(
    rf"(?:{TAMIL_YES} )*(?:(?:ஆர்டர்|ஆர்டரை|order) )?"
    r"(?:போடுங்க(?:ள்)?|பண்ணுங்க(?:ள்)?|உறுதி செய்யுங்க(?:ள்)?|அனுப்புங்க(?:ள்)?|கன்பார்ம் பண்ணுங்க)"
)
MARATHI_YES = r"(?:हो|होय|बरोबर)"
MARATHI_NO = r"(?:नाही|नको|नकोय)"
MARATHI_ORDER_CONFIRMATION = re.compile(
    rf"(?:{MARATHI_YES} )*(?:(?:ही|ती|माझी|आमची) )?"
    r"(?:(?:ऑर्डर|आर्डर|order) (?:करा|नोंदवा|(?:कन्फर्म|confirm) करा|पक्की करा|पाठवा)|पाठवा)"
)
MARATHI_STOCK_ACCEPT = re.compile(rf"(?:{MARATHI_YES} )*(?:(?:ते|तो|ती|तेवढे|तेवढंच) )?(?:द्या|पाठवा|टाका|चालेल)")


AFFIRMATIVE = re.compile(
    r"(?:yes|yeah|yep|correct|sure|ok(?:ay)?|yes please|yes confirm(?: the order)?|yes place (?:it|the order)"
    r"|confirm(?: (?:the|my) order)?|place (?:it|the order)|go ahead|ha+n(?:\s*ji)?|ji ha+n|haan confirm(?: kar dijiye)?"
    r"|haan kar dijiye|haan bhej do|bhej do|theek hai|ह[ाँां]+(?:\s*जी)?|जी ह[ाँां]+|जी बिल्कुल"
    r"|ह[ाँां]+ (?:कन्फर्म कर (?:दीजिए|दीजिये)|भेज (?:दो|दीजिए|दीजिये))"
    r"|ठीक है"
    rf"|{TAMIL_YES}(?: {TAMIL_YES})*(?: (?:உறுதி செய்யுங்க(?:ள்)?|போடுங்க(?:ள்)?))?"
    rf"|{MARATHI_YES}(?: {MARATHI_YES})*)"
)
ORDER_CONFIRMATION = re.compile(
    r"(?:(?:जी|ह[ाँां]+|ठीक है|yes|ok(?:ay)?|ha+n|ji) )*"
    r"(?:(?:ये|यही|यह|इस|इसे|मेरा|वही|yeh?|yahi) )?"
    r"(?:(?:ऑर्डर|आर्डर|order)(?: को)? )?"
    r"(?P<command>(?:(?:कर|लगा|भेज|बुक कर|प्लेस कर|कन्फर्म कर|कंफर्म कर|confirm कर) "
    r"(?:दो|दीजिए|दीजिये|दिजिए|दिजिये|दें)|(?:kar|laga|bhej|confirm kar) (?:do|dijiye|dijie)))"
    r"(?: (?P=command))*(?: (?:जी|ji|please))?"
)
AVAILABILITY = re.compile(
    r"(?:(?:जी |ह[ाँां]+(?:\s*जी)? )?(?:बोलिए|बोलिये|बताइए|बताइये|बात कर सकते हैं)"
    r"|(?:जी |ह[ाँां]+(?:\s*जी)? )?(?:अभी समय है|अभी टाइम है|मेरे पास समय है|मेरे पास टाइम है|अभी फ्री हूँ)"
    r"|(?:haan |ji )?(?:boliye|bataiye)|yes i can talk|i can talk|now is fine)"
)
AVAILABILITY_YES = rf"(?:yes|yeah|yep|sure|okay?|ha+n?(?:ji)?|ji|ह[ाँां]+|जी|बिल्कुल|ठीक है|{TAMIL_YES}|{MARATHI_YES})"
AVAILABILITY_NO = rf"(?:(?:अभी|बिल्कुल|abhi|bilkul|आत्ता|सध्या) )?(?:no|nope|na+h*|nah[ií]+|नहीं|नही|ना|{TAMIL_NO}|{MARATHI_NO})"
AVAILABILITY_ACCEPT = re.compile(
    rf"(?:{AVAILABILITY_YES} )*(?:{AVAILABILITY_YES}|(?:go ahead|बोलिए|बोलिये|बताइए|बताइये|boliye|bataiye)"
    r"|(?:अभी )?(?:बात )?कर सक(?:ते|ती|ता)(?: हैं| है| हूँ| हूं| हुँ| हो)?|करिए ना फिर"
    r"|(?:abhi )?baat kar sakte (?:hain|hai)|பேசலாம்|बोला|सांगा|(?:आत्ता )?(?:वेळ आहे|बोलू शकतो|बोलू शकते))"
)
STOCK_ACCEPT = re.compile(
    r"(?:(?:जी|ह[ाँां]+|ठीक है|yes|okay|ha+n|ji) )*"
    r"(?:ह[ाँां]+|yes|(?:(?:इतने|उतने|इतनी|उतनी)(?: (?:पीस|पैक|पैकेट|pieces?|packs?|packets?|units?))? |(?:इसे|उसे|यही|वही) )?"
    r"(?:दे|भेज|जोड़|डाल) (?:दो|दीजिए|दीजिये|दें)|(?:send|add) (?:it|them|that|those)|give me (?:that|those)|i(?:'ll| will) take (?:it|them))"
    r"(?: (?:जी|please))?"
)
QUANTITY_CORRECTION = re.compile(
    r"\b(?:make (?:it|that)|change (?:it|that) to|set (?:it|that) to)\b|बदल दीजिए|" + regional.CORRECTION
)
ORDER_DONE = (
    r"(?:(?:(?:my|our|the|this|that) )?order (?:is )?(?:all )?done"
    r"|(?:(?:मेरा|हमारा|ये|यह) )?(?:ऑर्डर|आर्डर|order) हो गया(?: है)?"
    r"|हो गया(?: है)? (?:ऑर्डर|आर्डर|order)(?: है)?"
    r"|(?:(?:mera|hamara) )?order ho gaya(?: hai)?|ho gaya(?: hai)? order(?: hai)?)"
)
ORDER_DONE_CONFIRMATION = re.compile(
    rf"(?:(?:yes|yeah|ठीक है|ह[ाँां]+|जी|haan|ji) )*{ORDER_DONE}"
    r"(?: (?:जी|ji))?(?: (?:thanks|thank you|धन्यवाद|शुक्रिया))?"
)
FINISHED_SHOPPING = re.compile(
    r"(?:(?:no|okay?|yes|yeah|ठीक है|हाँ|जी|नहीं|नही|ना|nahin?|haan|ji) )*"
    r"(?:this is fine|that(?:'s| is|s) (?:all|enough)(?: for now)?|nothing else|no more(?: items)?|all set"
    r"|(?:(?:i(?:'m| am|m)|we(?:'re| are|re)) )?(?:all )?done(?: (?:ordering|for now))?"
    r"|i (?:don't|do not|dont) (?:need|want) anything else"
    r"|(?:i (?:got|have(?: got)?)|i've got) (?:everything|all) i need"
    r"(?: (?:and )?i (?:don't|do not|dont) (?:need|want) anything else)?"
    rf"|{ORDER_DONE}|हो गया(?: है)?|ho gaya(?: hai)?"
    r"|बस(?: इतना(?: ही)?| हो गया)?|और कुछ(?: भी)? (?:नहीं|नही)(?: चाहिए)?"
    r"|aur (?:kuch|kuchh)(?: bhi)? nahin?(?: (?:chahiye|chahie|chaiye))?"
    r"|एवढंच|आणखी काही नको"
    r"|அவ்வளவுதான்|அவ்வளவு தான்|வேறு எதுவும் வேண்டாம்)"
    r"(?: (?:जी|ji))?(?: (?:thanks(?: a lot)?|thank you|धन्यवाद|शुक्रिया|நன்றி))?"
)
# Replies that end the order while the agent still waits on an item choice (which pack, how many).
# They mean "drop that item and read back what is already ordered", in every supported language.
_FILLER = (r"(?:अ|अं|उम|um+|uh+|hmm+|no|nope|ok(?:ay)?|अरे|ठीक है|ठीक आहे|नहीं|नही|ना|नाही|नको|बस|बस्स"
           r"|இல்லை|வேண்டாம்|સારું|ના|సరే|లేదు|ಸರಿ|ಇಲ್ಲ|ঠিক আছে|না)")
_POLITE = r"(?:please|plz|प्लीज|धन्यवाद|thanks|thank you|मला|जी|ji)"
END_ORDER = re.compile(
    rf"(?:{_FILLER} )*(?:"
    # English
    r"enough(?: for (?:today|now))?|(?:that(?:'s| is)|it(?:'s| is)) enough(?: for (?:today|now))?|nothing(?: else)?|none"
    r"|none of (?:these|them|those)|i (?:don't|do not|dont) (?:want|need) (?:any of )?(?:these|them|those|this|it|that)"
    r"|(?:please )?(?:confirm|place|finali[sz]e|book|close) (?:the |my |this )?order|(?:the )?order (?:is )?(?:done|complete)"
    r"|(?:please )?(?:generate|make|send|give me|prepare) (?:the |my )?bill|bill(?: please)?|that(?:'s| is) it"
    # Hindi
    r"|बस इतना(?: ही)?|आज के लिए (?:इतना(?: ही)?|बस)(?: काफी है)?|कुछ (?:भी )?नहीं(?: चाहिए)?|इनमें से कुछ (?:भी )?नहीं(?: चाहिए)?"
    r"|(?:ऑर्डर|आर्डर|order) (?:कन्फर्म|कंफर्म|confirm|पक्का|फाइनल|final) (?:कर दो|करो|कीजिए|कीजिये|करें|करा)"
    r"|(?:बिल|bill) (?:बना दो|बनाओ|बनाइए|बनाइये|भेज दो|दे दो|(?:generate|जनरेट) (?:कर दो|करो|कीजिए|करा))"
    # Marathi
    r"|एवढंच|एवढेच|पुरे(?: झाले)?|आजसाठी (?:एवढंच|एवढेच|पुरे|बस्स?)|काहीच (?:नाही|नको)(?: (?:पाहिजे|हवं|हवे))?"
    r"|(?:यातलं|यातील|यातला|यातली|यापैकी) काहीच (?:नाही|नको)(?: (?:पाहिजे|हवं|हवे))?"
    r"|(?:(?:माझी|ही|आमची) )?(?:ऑर्डर|आर्डर|order) (?:झाली|झाला|पूर्ण झाली)(?: आहे)?"
    r"|(?:बिल|bill) (?:बनवा|काढा|द्या|करा|(?:generate|जनरेट) करा)|बिल्या"
    # Tamil
    r"|போதும்|இன்னைக்கு போதும்|இன்றைக்கு போதும்|எதுவும் வேண்டாம்|இதில் எதுவும் வேண்டாம்"
    r"|பில் (?:போடுங்க(?:ள்)?|அனுப்புங்க(?:ள்)?)"
    # Gujarati
    r"|બસ|આજે આટલું બસ|કંઈ નહીં(?: જોઈએ)?|આમાંથી કંઈ નહીં(?: જોઈએ)?|ઓર્ડર કન્ફર્મ કરો|બિલ (?:બનાવો|મોકલો)"
    # Telugu
    r"|చాలు|ఈరోజుకి చాలు|ఏమీ వద్దు|ఇందులో ఏమీ వద్దు|ఆర్డర్ కన్ఫర్మ్ చేయండి|బిల్ (?:చేయండి|పంపండి|ఇవ్వండి)"
    # Kannada
    r"|ಸಾಕು|ಇವತ್ತಿಗೆ ಸಾಕು|ಏನೂ ಬೇಡ|ಇದರಲ್ಲಿ ಏನೂ ಬೇಡ|ಆರ್ಡರ್ ಕನ್ಫರ್ಮ್ ಮಾಡಿ|ಬಿಲ್ (?:ಮಾಡಿ|ಕಳುಹಿಸಿ|ಕೊಡಿ)"
    # Bengali
    r"|যথেষ্ট|আজকের জন্য এটুকুই|কিছু না|কিছুই না|এর মধ্যে কিছুই (?:লাগবে না|চাই না)|অর্ডার কনফার্ম করুন"
    r"|বিল (?:করুন|পাঠান|দিন)"
    rf")(?: {_POLITE})*"
)
# A spoken preface such as "do one thing": the retailer is about to give an instruction.
PREFACE = re.compile(
    r"(?:(?:अच्छा|ठीक है|ठीक आहे|हां|हो|ok(?:ay)?|अरे) )?"
    r"(?:एक काम (?:करा|करो|कीजिए|कीजिये|करिए)|ek kaam (?:karo|kijiye|kara)|(?:do )?one thing|listen|सुनिए|सुनो|ऐका"
    r"|ஒன்னு பண்ணுங்க|ஒரு வேலை செய்யுங்க|એક કામ કરો|ఒక పని చేయండి|ಒಂದು ಕೆಲಸ ಮಾಡಿ|একটা কাজ করুন)"
)
POLITE_DECLINE = re.compile(
    r"(?:no (?:thanks(?: a lot)?|thank you)|(?:जी )?(?:नहीं|नही|ना) "
    r"(?:(?:धन्यवाद|शुक्रिया)(?: आपका)?|आपका (?:धन्यवाद|शुक्रिया)))"
)
LAST_PURCHASE_QUESTION = re.compile(
    r"\b(?:what|which|how many)\b.*\b(?:last time|last order|previous order)\b"
    r"|(?:पिछली बार|पिछला ऑर्डर).*(?:कितने|कितनी|क्या)|(?:கடைசியாக|போன முறை).*(?:என்ன|எத்தனை)"
    r"|मागच्या वेळी.*(?:किती|काय)"
)
SUGGESTION_KINDS = {"recommendation", "upsell"}
STOCK_OFFER_KINDS = {"limit", "alternative"}
OFFER_KINDS = SUGGESTION_KINDS | STOCK_OFFER_KINDS
INQUIRY_INTENTS = {"stock", "price", "purchase_history"}
STOCK_LIST_INTENTS = {"stock_overview", "stock_more"}
STOCK_MORE = re.compile(
    r"^what else[?.! ]*$|\bwhat else (?:do you (?:have|stock|carry)|is (?:in stock|available))\b"
    r"|\b(?:any|show me|tell me|list) more (?:stock|options|products|items)\b"
    r"|और क्या(?: क्या)? (?:है|हैं|मिलेगा|उपलब्ध)|வேறு என்ன (?:இருக்கு|இருக்கிறது|கிடைக்கும்)"
    r"|(?:आणखी|अजून) काय (?:आहे|आहेत|मिळेल)"
)
STOCK_OVERVIEW = re.compile(
    r"\b(?:what(?: all| stock| products)? (?:do you (?:currently )?(?:have|stock|carry)|have you got)"
    r"|what(?:'s| is| stock is) (?:currently )?(?:in stock|available)"
    r"|which (?:products|items|brands|packs) (?:do you (?:have|carry)|are (?:in stock|available))"
    r"|(?:show|list|tell) me (?:your (?:stock|inventory)|what you have|what(?:'s| is) (?:in stock|available)))\b"
    r"|(?:आपके पास|आप के पास|तुम्हारे पास|आपके यहाँ).*(?:क्या|कौन[- ]?से|कौन[- ]?कौन).*(?:है|हैं|उपलब्ध)"
    r"|(?:क्या[- ]क्या|कौन[- ]कौन).*(?:स्टॉक|stock|उपलब्ध).*(?:है|हैं)"
    r"|क्या(?:[- ]क्या)? (?:है|हैं) (?:आपके|आप के) पास"
    r"|(?:क्या (?:उपलब्ध|स्टॉक में)|(?:available|उपलब्ध) क्या) (?:है|हैं)"
    r"|(?:^|\s)में (?:क्या|कौन[- ]?से)(?:[- ]क्या)?(?: .{1,35})? (?:है|हैं|मिलेगा|मिलेंगे)"
    r"|\b(?:aapke paas|aap ke paas).*(?:kya|kaun).*(?:hai|hain)\b"
    r"|உங்களிடம்.*என்ன.*(?:இருக்கு|கிடைக்கும்)|என்னென்ன.*(?:கையிருப்பு|ஸ்டாக்)"
    r"|(?:तुमच्याकडे|आपल्याकडे).*(?:काय|कोणता|कोणते).*(?:आहे|आहेत|मिळेल)"
    r"|(?:स्टॉकमध्ये|साठ्यात) काय(?: काय)? (?:आहे|आहेत)|काय (?:आहे|आहेत) (?:तुमच्याकडे|आपल्याकडे)"
)
STOCK_QUESTION = re.compile(
    r"\b(?:do you (?:have|carry|stock)|(?:is|are) .+ (?:in stock|available)|how many .* (?:in stock|available))\b"
    r"|(?:आपके पास|आप के पास|तुम्हारे पास|आपके यहाँ|(?:distributor|डिस्ट्रिब्यूटर) के पास).+ (?:है|हैं|मिलेगा|मिलेगी|मिलेंगे)"
    r"|(?:स्टॉक|stock) (?:है क्या|में है|में हैं|कितना है)|कितने पीस (?:हैं|उपलब्ध)"
    r"|உங்களிடம்.+(?:இருக்கிறதா|கிடைக்குமா|இருக்கா)"
    r"|(?:तुमच्याकडे|आपल्याकडे|स्टॉकमध्ये).+(?:आहे|आहेत|मिळेल)|(?:आहे|आहेत|मिळेल) का[।.!? ]*$"
)
ITEM_DECLINE = re.compile(rf"(?:no(?: thanks| thank you)?|keep (?:the )?original|nahi|नहीं|नही|रहने दो|{TAMIL_NO}|{MARATHI_NO})")
SKIP_ITEM = re.compile(r"(?:no )?(?:skip (?:this |that )?item|skip (?:it|that)|leave (?:it|that)|इसे छोड़ो|हे सोडा|हा माल सोडा)")
PRODUCT_REFERENCE = re.compile(
    r"\b(?:it|that|those|them|the ones?|that pack|this pack)\b|(?:उसका|उसके|उसकी|उसी|इसका|इसके|वही)"
    r"|(?:அதன்|அது|இது)|(?:त्याचा|त्याची|त्याचे|त्याच्या|त्याचं|त्या पॅकचा)"
)
QUESTION_START = re.compile(r"^(?:(?:and|so) )?(?:what|which|who|why|how|is|are|do|does|can|could|would|will)\b")
PRICE_FOLLOWUP = re.compile(
    r"(?:(?:and|so) )?(?:how much|(?:(?:what(?:'s| is) )?(?:the )?(?:billing |unit )?(?:price|rate|cost|mrp)))"
    r"(?: (?:each|per (?:piece|unit|pack|packet|bottle)))?"
    r"|(?:बिलिंग )?रेट (?:क्या|कितना)(?: है)?|कितने का(?: है)?|விலை என்ன|(?:किंमत|दर|भाव|रेट) किती(?: आहे)?"
)
POLITE_ORDER = re.compile(
    r"^(?:(?:and|so|please) )?(?:can|could|may) (?:i (?:get|take|order)|you (?:send|add|give|remove|change))\b"
)
COUNT_REQUEST = re.compile(
    r"(?:(?:can|could|may) i (?:get|take|order)|(?:could|can) you (?:send|add|give me)|"
    r"i(?:'ll| will) take|i (?:want|need)|add|send|give me) (.+?)(?: instead| more| extra)?"
)
AVAILABILITY_DECLINE = re.compile(
    rf"(?:{AVAILABILITY_YES} )*(?:(?:{AVAILABILITY_NO} )*{AVAILABILITY_NO}"
    r"|(?:अभी )?(?:बात )?(?:नहीं|नही) (?:बात )?कर सक(?:ते|ती|ता)(?: हैं| हूँ| हूं)?"
    r"|(?:अभी )?(?:मेरे पास )?(?:समय|टाइम) (?:नहीं|नही) है"
    r"|(?:abhi )?(?:baat )?nah[ií]+ (?:baat )?kar sak(?:te|ti|ta)(?: hain| hai| hoon)?"
    r"|not now|not yet|no thanks|not interested|nothing today|stocked up|(?:i'm |i am )?busy(?: right now)?"
    r"|(?:no )?(?:i )?(?:can't|cannot) talk(?: right now)?|(?:இப்போது )?பேச முடியாது"
    r"|(?:पण )?(?:आत्ता |सध्या )?(?:वेळ नाही|बोलता येणार नाही|बोलू शकत नाही|काही नको))"
)
IDENTITY = re.compile(
    r"(?:(?:जी |ह[ाँां]+(?:\s*जी)? )?(?:मैं |हम )?(?:बोल रहा हूँ|बोल रही हूँ|बोल रहा हूं|बोल रही हूं|बोल रहे हैं)"
    r"|yes this is me|yes that's us|yes you're speaking to the store)"
)

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "twenty": 20, "thirty": 30, "fifty": 50, "seventy": 70, "dozen": 12, "darjan": 12, "दर्जन": 12,
    "paanch": 5, "aath": 8, "das": 10, "pandrah": 15, "pachaas": 50,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "छह": 6, "छः": 6, "सात": 7, "नौ": 9, "बारह": 12,
    "पाँच": 5, "पांच": 5, "आठ": 8, "दस": 10, "पंद्रह": 15, "पन्द्रह": 15,
    "बीस": 20, "तीस": 30, "पचास": 50, "सौ": 100,
    "दोन": 2, "पाच": 5, "सहा": 6, "नऊ": 9, "दहा": 10, "अकरा": 11, "बारा": 12, "तेरा": 13,
    "चौदा": 14, "पंधरा": 15, "सोळा": 16, "सतरा": 17, "अठरा": 18, "एकोणीस": 19, "वीस": 20,
    "पंचवीस": 25, "चाळीस": 40, "पन्नास": 50, "सत्तर": 70, "शंभर": 100,
    "ஒரு": 1, "ஒன்று": 1, "ஒன்னு": 1, "ஒண்ணு": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5,
    "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10, "பதினைந்து": 15, "இருபது": 20,
}
NUMBER_WORDS.update(regional.NUMBER_WORDS)
NUMBER_WORDS.update({"one dozen": 12, "two dozen": 24, "three dozen": 36})
for tens, base in (
    ("twenty", 20), ("thirty", 30), ("forty", 40), ("fifty", 50),
    ("sixty", 60), ("seventy", 70), ("eighty", 80), ("ninety", 90),
):
    NUMBER_WORDS[tens] = base
    for digit, word in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"), 1):
        NUMBER_WORDS[f"{tens} {word}"] = NUMBER_WORDS[f"{tens}-{word}"] = base + digit
NUMBER_PATTERN = "|".join(re.escape(word) for word in sorted(NUMBER_WORDS, key=len, reverse=True))
PACK_RE = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*(ml|litres?|liters?|l|kg|g)\b")
SPOKEN_TERMS = {
    "पैराशूट": "parachute", "पैराशुट": "parachute", "सफोला": "saffola", "सफ़ोला": "saffola",
    "गोल्ड": "gold", "मसाला": "masala", "ओट्स": "oats", "एलोवेरा": "aloe", "एलो वेरा": "aloe",
    "निहार": "nihar", "लिवॉन": "livon", "लिवोन": "livon", "सेट वेट": "set wet",
    "पॅराशूट": "parachute", "पॅराशुट": "parachute", "सॅफोला": "saffola", "साफोला": "saffola",
    "ॲलो व्हेरा": "aloe", "अॅलो व्हेरा": "aloe", "अलो व्हेरा": "aloe",
    "मिलीलीटर": " ml", "एम एल": " ml", "एम.एल.": " ml", "एमएल": " ml", "लीटर": " litre",
    "ग्राम": " g", "किलो": " kg",
    "पाँच सौ": "500", "पांच सौ": "500", "दो सौ": "200", "आधा लीटर": "500 ml", "एक लीटर": "1 litre",
    "पाचशे": "500", "दोनशे": "200", "अर्धा लिटर": "500 ml", "एक लिटर": "1 litre", "लिटर": " litre",
    "பாராசூட்": "parachute", "பேராசூட்": "parachute", "சஃபோலா": "saffola", "சபோலா": "saffola",
    "மில்லி லிட்டர்": " ml", "மில்லிலிட்டர்": " ml", "மில்லி": " ml", "ஒரு லிட்டர்": "1 litre",
    "லிட்டர்": " litre", "கிராம்": " g", "ஐநூறு": "500", "இருநூறு": "200",
}
SPOKEN_TERMS.update(regional.TERMS)
SPOKEN_TERM_RE = re.compile("|".join(re.escape(term) for term in sorted(SPOKEN_TERMS, key=len, reverse=True)))
TAMIL_ROMAN_LITRE = re.compile(r"\boru\s+lit(?:er|re|ar)\b")
TAMIL_ROMAN_ONE = re.compile(r"\b(?:onnu|ondru)\s*ve(?:n|ṇ)(?:am|um)\b")
UNCLEAR_STOCK_REPLY = {"சாரி", "சோரி", "sorry"}
QUANTITY_RE = re.compile(r"(?<![\w+.-])(?<!\d,)(?:\d+|" + NUMBER_PATTERN + r")(?!\w|[.,]\d)")
INVALID_COUNT = re.compile(r"(?<!\w)(?:[+-]\s*\d+|(?:\d+[.,]\d+)|[.]\d+)")
HINDI_COMMAND_DO = re.compile(r"(?<!\S)(?:भेज|दे|कर|करवा|बढ़ा|हटा) दो(?!\w)")
BOX_RE = re.compile(r"\b(?:box(?:es)?|cartons?|peti|cases?)\b|डिब्ब|बॉक्स|पेटी|பெட்டி")
REMOVE_RE = re.compile(r"\b(?:remove|delete|take (?:it |that )?out|drop|leave out)\b|निकाल|हटा|मत डाल|काढून टाका|ऑर्डरमधून काढा")
KEEP_RE = re.compile(r"(?:don't|do not|मत)\s+(?:remove|delete|take (?:it |that )?out|drop|leave out|निकाल|हटा)"
                     r"|(?:निकालना|हटाना) मत|काढू नका")
COUNT_UNIT = rf"(?:pieces?|pc|pcs|units?|packets?|packs?|bottles?|पीस|पैक|पैकेट|பீஸ்|பேக்|नग|पॅक|पाकिटे|बाटल्या|{regional.COUNT_SUFFIX})"
COUNT_ONLY = re.compile(
    rf"(?:(?:जी|हाँ|हां|yes|okay|ठीक है|हो|होय)(?: तो)? )?(?:एक काम कीजिए )?"
    rf"(\d+|{NUMBER_PATTERN})"
    rf"(?:\s*{COUNT_UNIT})?"
    rf"(?: (?:दीजिए|दीजिये|(?:दे|भेज|कर) (?:दीजिए|दीजिये|दो)|please|द्या|पाठवा|टाका|{regional.COUNT_VERB}))?(?: (?:जी|भाई))?"
)
FROM_TO_QUANTITY = re.compile(
    rf"\b(?:change|correct|update|set|revise|replace)\b.*?(?P<old>{QUANTITY_RE.pattern})"
    rf"(?: {COUNT_UNIT})? (?:to|with) (?P<new>{QUANTITY_RE.pattern})"
    rf"|(?P<previous>{QUANTITY_RE.pattern})(?: {COUNT_UNIT})?(?: |-| ?-?(?=च्या))(?:वरून|बदलून|काढून|च्या जागी|च्याऐवजी|ऐवजी"
    r"|की जगह|के बदले) "
    rf"(?P<requested>{QUANTITY_RE.pattern})(?: {COUNT_UNIT})? (?:करा|टाका|द्या|पाठवा|कर दो|करो|कीजिए|कीजिये|दे दो|दीजिए|भेज दो)"
)
NEGATED_COUNT = re.compile(rf"^(?:{COUNT_UNIT} )?(?:नाही|नको|नहीं|नही|{regional.NEGATED_COUNTS})(?: |$)")
PER_BOX = re.compile(r"(.+?) (?:per (?:box|carton)|in each (?:box|carton)|each)")
AMBIGUOUS_QUANTITY = re.compile(r"\b(?:a few|several|some more|a couple more)\b|कुछ और|கொஞ்சம்")
SHELF_REPORT = re.compile(
    r"(?:(?:i|we)(?: (?:still|already))? have |(?:i|we)'ve got )(.+?) (?:left(?: in (?:my|our) (?:shop|store))?|on (?:the|my|our) shelf)"
    r"|(?:मेरे पास|हमारे पास|दुकान में) (.+?) (?:बचा है|बची है|बचे हैं|बचे है|बाकी है|बाकी हैं)"
    r"|(?:என்னிடம்|கடையில்) (.+?) (?:மீதம் உள்ளது|மீதி உள்ளது|மீதம் உள்ளன)"
    r"|(?:माझ्याकडे|आमच्याकडे|दुकानात) (.+?) (?:शिल्लक (?:आहे|आहेत)|उरले (?:आहे|आहेत))"
)
LARGER_PACK = re.compile(r"\b(?:larger|bigger) packs?\b|बड़ा पैक|बड़े पैक|பெரிய பேக்|मोठा पॅक|मोठ्या पॅक")


def speech_text(text):
    value = TAMIL_ROMAN_LITRE.sub("1 litre", normalize(text))
    value = TAMIL_ROMAN_ONE.sub("ஒன்று வேண்டும்", value)
    value = regional.ATTACHED_COUNT.sub(r"\1 units ", value)
    value = SPOKEN_TERM_RE.sub(lambda match: SPOKEN_TERMS[match[0]], value)
    return re.sub(r"(?<=[a-z])(?=(?:च्या|चे|ची|चा)(?:\s|[।.,!?]|$))", " ", value)


def acknowledgement(text):
    return " ".join(re.sub(r"[,।.…!?]+", " ", normalize(text)).split())


def finished_shopping(text):
    if "?" in normalize(text):
        return False
    phrase = acknowledgement(text)
    return bool(FINISHED_SHOPPING.fullmatch(phrase) or regional.FINISHED.fullmatch(phrase))


def politely_declines(text):
    return "?" not in normalize(text) and bool(POLITE_DECLINE.fullmatch(acknowledgement(text)))


def ends_order(text):
    """True when the reply ends the order: finished, a request for the bill, or "confirm the order"."""
    value = normalize(text)
    if any(mark in value for mark in ("?", "？")):
        return False
    phrase = acknowledgement(value)
    return bool(finished_shopping(value) or politely_declines(value) or END_ORDER.fullmatch(phrase)
                or any(pattern.fullmatch(phrase) for pattern in (
                    ORDER_CONFIRMATION, TAMIL_ORDER_CONFIRMATION, MARATHI_ORDER_CONFIRMATION, regional.CONFIRM_ORDER))
                or ORDER_DONE_CONFIRMATION.fullmatch(phrase))


def preface_only(text):
    """True for a spoken preface such as "do one thing" with no instruction yet."""
    value = normalize(text)
    return "?" not in value and bool(PREFACE.fullmatch(acknowledgement(value)))


def contains_number(text, quantity):
    if INVALID_COUNT.search(text):
        return False
    return any(token[0] == str(quantity) or NUMBER_WORDS.get(token[0]) == quantity
               for token in QUANTITY_RE.finditer(HINDI_COMMAND_DO.sub("", speech_text(text))))


def carton_quantity(text):
    if "?" in normalize(text):
        return None
    phrase = acknowledgement(text)
    per_box = PER_BOX.fullmatch(phrase)
    if per_box:
        units, unit = per_box[1], "per_box"
    elif re.search(r"\b(?:pieces?|units?|pcs|packets?)\b", phrase):
        units, unit = re.sub(r"^total (?:of )?| in total$", "", phrase), "units"
    else:
        return None
    if count := COUNT_ONLY.fullmatch(units):
        token = count[1]
        quantity = int(token) if token.isdecimal() else NUMBER_WORDS[token]
        if 0 < quantity <= 10000:
            return quantity, unit
    return None


def callback_preference(text):
    value = acknowledgement(re.sub(r"\b([ap])\.\s*(m)\.", r"\1\2", normalize(text)))
    local_time = regional.LOCAL_CLOCK_RE.search(value)
    if local_time and not regional.AMBIGUOUS_CALLBACK.search(value):
        hour_word = local_time["hour"]
        hour = int(hour_word) if hour_word.isdecimal() else NUMBER_WORDS.get(hour_word)
        minute = int(local_time["minute"] or 0)
        if hour is not None and 1 <= hour <= 12 and 0 <= minute < 60:
            hour = hour % 12 + (12 if regional.CLOCK_PERIOD[local_time["period"]] == "pm" else 0)
            return f"{hour:02d}:{minute:02d}", "at"
    match = re.search(r"\b(after|at|before)\s+(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
                      r"(?::(\d\d))?\s*(am|pm)?\b", value)
    if match:
        relation, spoken_hour, minute, period = match.groups()
        if not minute and not period:
            return None, None
        hour = int(spoken_hour) if spoken_hour.isdecimal() else NUMBER_WORDS[spoken_hour]
        minute = int(minute or 0)
        if period:
            if not 1 <= hour <= 12:
                return None, None
            hour = hour % 12 + (12 if period == "pm" else 0)
        if 0 <= hour < 24 and 0 <= minute < 60:
            return f"{hour:02d}:{minute:02d}", relation
    return None, None


def callback_days(text):
    value = normalize(text)
    return (re.findall(r"\b(today|tomorrow)\b", value) +
            [regional.DAY_WORDS[match[0]] for match in regional.DAY_RE.finditer(value)])


def is_affirmative(text):
    phrase = acknowledgement(text)
    return not normalize(text).endswith(("?", "？")) and bool(
        AFFIRMATIVE.fullmatch(phrase) or regional.YES.fullmatch(phrase)
    )


def is_order_confirmation(text, *, allow_order_done=False):
    value = normalize(text)
    if any(mark in value for mark in ("?", "？")):
        return False
    phrase = acknowledgement(value)
    return is_affirmative(value) or any(pattern.fullmatch(phrase) for pattern in (
        ORDER_CONFIRMATION, TAMIL_ORDER_CONFIRMATION, MARATHI_ORDER_CONFIRMATION, regional.CONFIRM_ORDER,
    )) or (allow_order_done and bool(ORDER_DONE_CONFIRMATION.fullmatch(phrase)))


def is_negative(text):
    phrase = acknowledgement(text)
    return not any(mark in normalize(text) for mark in ("?", "？")) and bool(
        re.fullmatch(rf"(?:{AVAILABILITY_NO} )*{AVAILABILITY_NO}", phrase) or regional.NO.fullmatch(phrase)
    )


def unclear_confirmation_reply(text):
    """A short reply to the order read-back that is neither a clear yes nor a clear no.

    Such replies are usually a misheard yes or no, so the agent asks the yes/no question again
    instead of leaving the read-back. They never count as consent."""
    value = normalize(text)
    words = acknowledgement(value).split()
    if not words or len(words) > 2 or "?" in value or any(c.isdecimal() for c in value):
        return False
    return not (is_order_confirmation(value) or is_negative(value))


def accepts_stock_offer(text):
    phrase = acknowledgement(text)
    return "?" not in normalize(text) and (is_affirmative(text) or bool(STOCK_ACCEPT.fullmatch(phrase))
                                           or bool(MARATHI_STOCK_ACCEPT.fullmatch(phrase))
                                           or bool(regional.STOCK_ACCEPT.fullmatch(phrase)))


def accepts_suggestion(text):
    return accepts_stock_offer(text) and not re.search(r"\b(?:order|confirm)\b|ऑर्डर|कन्फर्म|ஆர்டர்|உறுதி", normalize(text))


def explicit_order_request(text):
    value = speech_text(text)
    if re.search(r"\b(?:don't|do not|not)\b|नहीं|नही|मत|வேண்டாம்|नाही|नको|" + regional.NEGATED_COUNTS, value):
        return False
    return bool(POLITE_ORDER.search(value) or re.search(
        r"\b(?:send|add|make it|remove|change it|give me|i need|i want|i(?:'ll| will) take)\b"
        r"|भेज (?:दो|दीजिए|दीजिये)|दीजिए|दीजिये|बढ़ा|बदल|கொடுங்க|கொடுங்கள்|வேண்டும்|வேணும்|அனுப்புங்கள்"
        r"|(?<!\S)(?:द्या|पाठवा|हवेत|हव्या|पाहिजे|टाका)(?!\w)"
        r"|(?:नग|बाटल्या|पॅक) करा|करा (?:ऑर्डर|order)|(?:ऑर्डर|order) करा", value
    ))


def is_read_only_question(text):
    value = normalize(text)
    if POLITE_ORDER.search(value):
        return False
    first_sentence = re.split(r"(?<=[.!।])\s+", value, maxsplit=1)[0]
    if first_sentence != value and not QUESTION_START.search(first_sentence) and explicit_order_request(first_sentence):
        return False
    return bool(QUESTION_START.search(value)
                or re.search(r"(?:है|हैं|चाहिए) क्या[।.!? ]*$|(?:இருக்கிறதா|கிடைக்குமா)[.!? ]*$"
                             r"|(?:आहे|आहेत|मिळेल) का[।.!? ]*$", value)
                or value.endswith(("?", "？")) and not explicit_order_request(value))


def call_question(text):
    value = normalize(text)
    if regional.CALL_REASON.search(value):
        return "call_reason"
    if regional.CALLER_IDENTITY.search(value):
        return "caller_identity"
    if re.search(r"\bare you (?:an? )?(?:human|real person|ai|bot|robot)\b|(?:आप|तुम).*(?:इंसान|एआई|रोबोट).*\bक्या"
                 r"|क्या (?:आप|तुम).*(?:इंसान|एआई|रोबोट)|நீங்கள் (?:மனிதரா|தானியங்கியா)"
                 r"|तुम्ही (?:माणूस|एआय|रोबोट) आहात का", value):
        return "automated"
    if re.search(r"\b(?:why (?:are you calling|did you call)|what is this call about|what's this (?:call )?about)\b"
                 r"|किस (?:काम|बारे) (?:के लिए|में).*(?:कॉल|फोन|फ़ोन|बात)|(?:फोन|फ़ोन|कॉल) क्यों"
                 r"|क्यों (?:कॉल|फोन|फ़ोन)|எதற்காக அழைத்தீர்கள்|(?:कशासाठी|का) (?:फोन|कॉल)|(?:फोन|कॉल) का केला", value):
        return "call_reason"
    if re.search(r"\b(?:who is this|who are you|who(?:'s| is) (?:calling|speaking))\b"
                 r"|कौन बोल रहे|आप कौन हैं|யார் பேசுகிறீர்கள்|कोण बोलत(?:ंय|ा|ा आहात)|तुम्ही कोण", value):
        return "caller_identity"
    return None


def conflicting_product(text):
    value = speech_text(text)
    return bool(re.search(r"\bgold\b", value) and re.search(r"\boats\b", value))


def removal_requested(text):
    value = speech_text(text)
    return bool(REMOVE_RE.search(value) and not KEEP_RE.search(value))


def confirms_named_retailer(text, retailer_name):
    if not retailer_name or text.rstrip().endswith(("?", "？")):
        return False
    name = re.escape(acknowledgement(retailer_name))
    phrase = acknowledgement(text)
    hindi_prefix = r"(?:(?:जी|ह[ाँां]+|ha+n(?:ji)?|ji) )*"
    named_hindi = (
        rf"{hindi_prefix}(?:मैं |हम )?{name} से "
        r"(?:बात हो रही है|बात कर रहा हूँ|बात कर रही हूँ|बोल रहा हूँ|बोल रही हूँ|"
        r"बोल रहा हूं|बोल रही हूं|बोल रहे हैं)"
    )
    named_roman = rf"{hindi_prefix}{name} se (?:baat ho rahi hai|bol raha hoon|bol rahi hoon)"
    named_english = rf"(?:(?:yes )?(?:this is|you're speaking (?:with|to)|you are speaking (?:with|to))|yes) {name}"
    named_marathi = (rf"(?:{MARATHI_YES} )*(?:मी )?{name}\s*(?:मधून|कडून|दुकानातून) "
                     r"(?:बोलतोय|बोलतेय|बोलत आहे|बोलतो आहे|बोलते आहे)")
    return bool(re.fullmatch(rf"(?:{named_hindi}|{named_roman}|{named_english}|{named_marathi})", phrase))


def explicit_control(text, phase, retailer_name=None):
    value = normalize(text)
    if re.search(r"\b(stop calling|never call|do not call|don't call|unsubscribe|dobara call mat)\b"
                 r"|कॉल मत करना|மீண்டும் அழைக்க வேண்டாம்|(?:फोन|कॉल) (?:करू|करु) नका", value):
        return "opt_out"
    if re.search(r"\b(wrong number|wrong store|not the owner|not this shop|not (?:the|your) (?:right|named) (?:shop|retailer)|galat number)\b"
                 r"|गलत नंबर|चुकीचा (?:नंबर|क्रमांक)|हे ते दुकान नाही", value):
        return "wrong_person"
    if intent := regional.regional_control(value, acknowledgement(value), phase):
        return intent
    if re.search(r"\b(?:call (?:me |us )?back|callback|baad mein (?:call|phone|baat))\b"
                 r"|बाद में (?:कॉल|फोन|फ़ोन|बात)|பிறகு அழை|(?:नंतर|उद्या|परत|पुन्हा).*?(?:कॉल|फोन) करा"
                 r"|(?:कल|आज).*?(?:कॉल|फोन|फ़ोन) (?:करिए|करिये|कीजिए|कीजिये|करना)", value):
        return "callback"
    if re.search(r"\b(?:end|hang up|disconnect) (?:the|this) call\b|(?:कॉल|फोन) (?:बंद करा|ठेवा)", value):
        return "decline"
    prior_order = re.search(r"\b(?:last|previous|arrived|delivery|delivered|received)\b", value)
    if (re.search(r"\b(complaint|short delivery|wrong delivery|ordered .* received|didn't receive)\b|शिकायत|புகார்|तक्रार", value)
            or prior_order and re.search(r"\b(?:wrong|incorrect) (?:quantity|order|delivery)\b", value)):
        return "complaint"
    if call_question(value):
        return "answer"
    if re.search(r"\b(human|representative|salesman|speak to someone)\b|इंसान|மனிதர்|प्रतिनिधीशी|प्रतिनिधीला", value):
        return "human"
    if re.search(r"\b(competitor|market insight)\b", value):
        return "insight"
    if re.search(r"\b(discount|credit terms)\b|छूट|தள்ளுபடி|सवलत|उधारी", value):
        return "discount"
    if phase in {"availability", "shop", "review"} and politely_declines(value):
        return "review" if phase == "shop" else "decline"
    if phase == "availability":
        if value.endswith(("?", "？")):
            return None
        phrase = acknowledgement(value)
        if AVAILABILITY_DECLINE.fullmatch(phrase):
            return "decline"
        if AVAILABILITY_ACCEPT.fullmatch(phrase) or AVAILABILITY.fullmatch(phrase) or is_affirmative(phrase):
            return "available"
        return None
    if re.search(r"\b(do not confirm|don't confirm|not yet|do not order|don't order)\b|कन्फर्म मत|ऑर्डर (?:करू|नोंदवू) नका"
                 r"|\b(?:do not|don't|never) (?:change|correct|update|set|revise|replace)\b|बदलू नका", value):
        return "reject"
    if phase == "review" and is_order_confirmation(value, allow_order_done=True):
        return "confirm"
    if phase in {"shop", "review"} and finished_shopping(value):
        return "review"
    if phase in {"shop", "review"} and not LAST_PURCHASE_QUESTION.search(value) and re.search(
        r"\b(?:what(?:'s| is) in (?:my |the )?(?:order|cart)|(?:sum up|sum of|some of) (?:my |the )?order|"
        r"(?:order|cart) so far|what (?:have i|did i) (?:ordered|order|add)|(?:tell|show) me my order|mera order bata(?:o)?)\b"
        r"|(?:अभी तक|ऑर्डर में|कार्ट में).*(?:क्या|बताइए|बताइये)|कुल कितना|ऑर्डरमध्ये काय आहे|आत्तापर्यंत काय घेतलं", value,
    ):
        return "cart_summary"
    if phase == "identity" and is_affirmative(value):
        return "identity_yes"
    if phase == "identity" and (
        IDENTITY.fullmatch(acknowledgement(value)) or confirms_named_retailer(value, retailer_name)
    ):
        return "identity_yes"
    if AVAILABILITY.fullmatch(acknowledgement(value)):
        return "review" if phase == "review" else None
    if "?" not in value and re.fullmatch(rf"(?:no|no thanks|not interested|nothing today|stocked up|nahi|नहीं|{TAMIL_NO}|{MARATHI_NO}"
                                         r"|(?:no thanks )?(?:i'm|we're|we are) stocked up)", acknowledgement(value)):
        return {"identity": "wrong_person", "review": "reject"}.get(phase, "decline")
    if re.search(r"\bread(?:[- ]back| (?:it|(?:(?:my|the|this|that|our) )?(?:order|cart)) back)\b"
                 r"|\b(summari[sz]e|review|finish)\b"
                 r"|(?:ऑर्डर|आर्डर|order) (?:सुनाओ|सुनाइए|सुनाइये|पढ़ो)|பட்டியலை படி"
                 r"|(?:ஆர்டரைச்?|order\s+ஐ) (?:சொல்லுங்(?:கள்|க)|சோலுங்கா|solve-ங்க)"
                 r"|(?:ऑर्डर|order)(?: पुन्हा|ची यादी)? (?:वाचून (?:सांगा|दाखवा)|ऐकवा|सांगा)", value):
        return "review"
    return None


def pack_key(amount, unit):
    amount = Decimal(amount)
    if unit in {"ml", "g"}:
        return amount, unit
    return (amount * 1000, "g") if unit == "kg" else (amount * 1000, "ml")


def quantity_replacement(text):
    """Return the old and desired unit counts when explicitly contrasted."""
    wording = speech_text(text)
    if BOX_RE.search(wording) or len(set(re.findall(r"\bp\d{3}\b", wording))) > 1:
        return None
    wording = acknowledgement(re.sub(r"\bp\d{3}\b", " ", PACK_RE.sub(" ", wording)))
    if INVALID_COUNT.search(wording):
        return None
    wording = re.sub(r"^(?:(?:जी|ठीक है|ठीक आहे|हो) )?एक काम (?:कीजिए|कीजिये|करा|करो) ", "", wording)
    if change := FROM_TO_QUANTITY.search(wording):
        old = change["old"] or change["previous"]
        new = change["new"] or change["requested"]
    else:
        counts = list(QUANTITY_RE.finditer(wording))
        if len(counts) == 3 and counts[1][0] == "নয়":
            # In a count correction this Bengali word can mean "not" between
            # two quantities. It remains the number nine in a normal order.
            unit = wording[counts[0].end():counts[1].start()].strip()
            if not unit or re.fullmatch(COUNT_UNIT, unit):
                counts = [counts[0], counts[2]]
        if len(counts) != 2:
            return None
        first, second = counts
        before = wording[:first.start()].strip()
        between = wording[first.end():second.start()].strip()
        after = wording[second.end():].strip()
        first_negated = bool(re.search(r"\bnot$", before) or NEGATED_COUNT.match(between))
        second_negated = bool(re.search(r"\bnot$", between) or NEGATED_COUNT.match(after))
        if first_negated == second_negated:
            return None
        old, new = (first[0], second[0]) if first_negated else (second[0], first[0])
    previous = int(old) if old.isdecimal() else NUMBER_WORDS[old]
    requested = int(new) if new.isdecimal() else NUMBER_WORDS[new]
    return (previous, requested) if previous != requested and 1 <= requested <= 10000 else None


def catalog_candidates(text, products, *, match_pack=True):
    value = speech_text(text)
    if conflicting_product(value):
        return []
    ids = set(re.findall(r"\bp\d{3}\b", value))
    if ids:
        return [p for sku, p in products.items() if sku.casefold() in ids]
    names = [p for p in products.values() if p["name"].casefold() in value]
    specific = {
        "masala oats": "saffola masala oats", "gold": "saffola gold", "aloe": "parachute advansed aloe vera",
        "jasmine": "parachute advansed jasmine", "oats": "saffola oats",
    }
    if not names:
        for keyword, product_name in specific.items():
            if re.search(rf"\b{keyword}\b", value):
                names = [p for p in products.values() if p["name"].casefold() == product_name]
                break
    if not names:
        names = [p for p in products.values() if re.search(rf"\b{re.escape(p['brand'].casefold())}\b", value)]
        if re.search(r"\bparachute\b", value):
            if re.search(r"\b(?:advansed|advanced)\b", value):
                names = [p for p in names if "Advansed" in p["name"]]
            elif not re.search(r"\b(?:hair|cream)\b", value):
                names = [p for p in names if p["name"] == "Parachute Coconut Oil"]
    pack = PACK_RE.search(value) if match_pack else None
    if pack:
        key = pack_key(*pack.groups())
        matches = [p for p in names if (m := PACK_RE.fullmatch(p["pack"].casefold())) and pack_key(*m.groups()) == key]
        if matches:
            names = matches
        elif key[0] > 5000 and "gold" in value and key[1] == "ml":
            return names
        else:
            return []
    return names


def stock_pack_candidates(text, products, stock_scope):
    """Resolve a bare pack size against the last named inventory answer."""
    if not stock_scope or catalog_candidates(text, products, match_pack=False):
        return []
    pack = PACK_RE.search(speech_text(text))
    if not pack:
        return []
    size = pack_key(*pack.groups())
    return [products[sku] for sku in stock_scope
            if (match := PACK_RE.fullmatch(products[sku]["pack"].casefold())) and pack_key(*match.groups()) == size]


def mismatched_brand(text, named):
    """True when the words name a brand that none of the matched products carries, e.g. "Parachute Oats"."""
    value = speech_text(text)
    spoken = {brand for brand in ("parachute", "saffola", "livon", "set wet", "nihar") if re.search(rf"\b{brand}\b", value)}
    return bool(spoken) and not any(product["brand"].casefold() in spoken for product in named)


def replacement_candidates(text, products, cart, previous):
    named = catalog_candidates(text, products)
    if named and mismatched_brand(text, named) and not any(product["id"] in cart for product in named):
        # A garbled product name next to a count correction: correct the cart line with the old count.
        return [products[sku] for sku, quantity in cart.items() if quantity == previous]
    if len(named) == 1:
        return named
    if named:
        existing = [product for product in named if product["id"] in cart]
        return [product for product in existing if cart[product["id"]] == previous] or existing or named
    if (PACK_RE.search(speech_text(text)) or catalog_candidates(text, products, match_pack=False)
            or re.search(r"\bp\d{3}\b", normalize(text))):
        return []
    return [products[sku] for sku, quantity in cart.items() if quantity == previous]


def shelf_report(text, products, focus=None):
    """Parse an explicit retailer-owned stock statement, with no catalogue guesses."""
    wording = acknowledgement(speech_text(text))
    report = SHELF_REPORT.fullmatch(wording) or regional.SHELF_REPORT.fullmatch(wording)
    if "?" in normalize(text) or not report:
        return None
    details = next(value for value in report.groups() if value is not None)
    candidates = catalog_candidates(details, products)
    if len(candidates) == 1:
        sku = candidates[0]["id"]
    elif (focus and not candidates
          and COUNT_ONLY.fullmatch(re.sub(r"^zero(?=\s|$)", "0", details))):
        sku = focus
    else:
        sku = None
    rest = re.sub(r"\bp\d{3}\b", "", PACK_RE.sub("", details))
    counts = QUANTITY_RE.findall(re.sub(r"\bzero\b", "0", rest))
    if len(counts) != 1 or INVALID_COUNT.search(rest):
        return sku, None
    token = counts[0]
    quantity = int(token) if token.isdecimal() else NUMBER_WORDS[token]
    return sku, quantity if 0 <= quantity <= 10000 else None


def local_turn(text, phase, products, focus=None, pending=None, *, retailer_name=None, cart=None,
               stock_browsing=False, stock_scope=()):
    turn = _local_turn(text, phase, products, focus, pending, retailer_name=retailer_name, cart=cart,
                       stock_browsing=stock_browsing, stock_scope=stock_scope)
    unresolved = turn.intent == "clarify" or turn.intent == "edit" and not any(line.sku for line in turn.lines)
    if phase == "review" and unresolved and unclear_confirmation_reply(text):
        # Stay on the read-back: the engine re-asks "place this order? yes or no" because the
        # reply is not a clear confirmation, and keeps the read-back valid for a clear answer.
        return Turn(intent="confirm")
    return turn


def _local_turn(text, phase, products, focus=None, pending=None, *, retailer_name=None, cart=None,
                stock_browsing=False, stock_scope=()):
    value = normalize(text)
    control = explicit_control(value, phase, retailer_name)
    phrase = acknowledgement(text)
    if (phase in {"shop", "review"} and "?" not in value and
            (SKIP_ITEM.fullmatch(phrase) or pending and pending["kind"] in OFFER_KINDS
             and (ITEM_DECLINE.fullmatch(phrase) or regional.NO.fullmatch(phrase)))):
        return Turn(intent="reject")
    if control:
        return Turn(intent=control)
    for keyword, code in LANGUAGE_NAMES.items():
        if re.search(rf"\b(?:speak|switch|in)\s+(?:to\s+)?{re.escape(keyword)}(?!\w)", value):
            return Turn(intent="switch", language=code)
    if switch := regional.SWITCH_REQUEST.search(value):
        return Turn(intent="switch", language=regional.SWITCH_LOCALE[switch[0].split()[0]])
    for keyword, code in (("इंग्लिश|अंग्रेज़ी|अंग्रेजी|english", "en-IN"), ("हिंदी|हिन्दी|hindi", "hi-IN"),
                          ("तमिल|tamil", "ta-IN")):
        if re.search(rf"(?:{keyword})\s+(?:में|mein|me)\s+(?:बात|बोल|कह|बताइ|baat|bol)", value):
            return Turn(intent="switch", language=code)
    for name, code in (("मराठी", "mr-IN"), ("हिंदी", "hi-IN"), ("इंग्रजी", "en-IN"), ("तमिळ", "ta-IN")):
        if re.search(rf"{name}त\s+(?:बोल|सांग)", value):
            return Turn(intent="switch", language=code)
    if re.fullmatch(r"(?:please )?(?:repeat(?: (?:that|it))?|(?:can|could) you (?:repeat(?: (?:that|it))?|say (?:that|it) again)"
                    r"|say (?:it|that) again|फिर से (?:बोलिए|बताइए)|दोबारा (?:बोलिए|बताइए)|மறுபடியும் சொல்லுங்கள்"
                    r"|(?:पुन्हा|परत|पुन्हा एकदा) (?:सांगा|बोला))", phrase):
        return Turn(intent="repeat")
    if phase != "identity" and re.fullmatch(
        r"(?:(?:no|नहीं|ना) )*(?:wait(?: a (?:second|moment))?|hold on|(?:just |give me )?(?:a|one) (?:second|moment|minute)"
        r"|रुको(?: रुको)?|रुकिए|एक मिनट|एक सेकंड|கொஞ்சம் இருங்க|थांबा|एक मिनिट(?: थांबा)?)",
        acknowledgement(text),
    ):
        return Turn(intent="wait")
    if phase in {"shop", "review"} and shelf_report(text, products, focus) is not None:
        return Turn(intent="shelf_stock")
    if (phase in {"shop", "review"} and (LARGER_PACK.search(value) or regional.LARGER_PACK.search(value))
            and not explicit_order_request(text)):
        return Turn(intent="upsell")
    if re.search(r"\b(recommend|suggest|refill|replenish|what should i (?:stock|restock|order))\b"
                 r"|क्या मंगवाऊँ|क्या मंगवाएं|क्या लेना चाहिए|என்ன வாங்கலாம்|काय मागवू|काय सुचवाल", value):
        return Turn(intent="recommend")
    last_purchase = bool(LAST_PURCHASE_QUESTION.search(value) or regional.LAST_PURCHASE.search(value))
    price = bool(re.search(r"\b(price|cost|how much|rate|mrp)\b|(?:बिलिंग|कितने) रेट|रेट क्या|कितने का|விலை"
                           r"|किंमत|कितीला|किती रुपयांना|(?:भाव|दर|रेट) किती", value)
                 or regional.PRICE_QUESTION.search(value))
    if phase == "identity":
        return Turn()
    stock_list = None
    if STOCK_MORE.search(value) or regional.MORE_STOCK.search(value):
        stock_list = "stock_more"
    elif STOCK_OVERVIEW.search(value) or regional.STOCK_QUESTION.search(value):
        stock_list = "stock_overview"
    if stock_list and not (price or last_purchase or catalog_candidates(text, products, match_pack=False)):
        return Turn(intent=stock_list)
    stock = stock_list or STOCK_QUESTION.search(value)
    inquiry = "purchase_history" if last_purchase else "price" if price else "stock" if stock else None
    question = is_read_only_question(text)
    if pending and pending["kind"] in {"limit", "alternative"} and acknowledgement(text) in UNCLEAR_STOCK_REPLY:
        return Turn()
    if phase in {"shop", "review"} and phrase in {"और", "आणि", "and", "i mean", "uh", "um", "मतलब"}:
        return Turn(intent="fragment")
    if pending and pending["kind"] in SUGGESTION_KINDS:
        if accepts_suggestion(text):
            return Turn(intent="accept_suggestion")
        if is_order_confirmation(text):
            return Turn(intent="review")
    if phase == "shop" and (not pending or pending["kind"] in OFFER_KINDS):
        if cart and (re.fullmatch(
                r"(?:please )?(?:confirm|place|submit) (?:my|the|this) order", phrase)
                or "ऑर्डर" in phrase and MARATHI_ORDER_CONFIRMATION.fullmatch(phrase) and is_order_confirmation(text)):
            return Turn(intent="review")
        if not pending and is_affirmative(text):
            return Turn(intent="acknowledge")
    if pending and pending["kind"] == "quantity" and not question:
        count = COUNT_ONLY.fullmatch(acknowledgement(text))
        if count:
            token = count[1]
            quantity = int(token) if token.isdecimal() else NUMBER_WORDS[token]
            if 0 < quantity <= 10000:
                return Turn(intent="edit", lines=[LineIntent(sku=pending["sku"], quantity=quantity,
                                                            operation=pending.get("operation", "set"), evidence=text)])
    if pending and pending["kind"] == "carton":
        if resolved := carton_quantity(text):
            quantity, unit = resolved
            return Turn(intent="edit", lines=[LineIntent(sku=pending["sku"], quantity=quantity, unit=unit,
                                                        operation=pending["operation"], evidence=text)])
        if COUNT_ONLY.fullmatch(acknowledgement(text)) or PER_BOX.fullmatch(acknowledgement(text)):
            return Turn()
    if pending and pending["kind"] in {"quantity", "catalog_pack", "product_conflict"} and is_affirmative(text):
        return Turn()
    if pending and pending["kind"] == "catalog_pack" and (inquiry or not question) and not quantity_replacement(text):
        pack = PACK_RE.search(speech_text(text))
        if pack:
            key = pack_key(*pack.groups())
            mentioned = catalog_candidates(text, products, match_pack=False)
            matches = [sku for sku in pending["skus"] if (not mentioned or products[sku] in mentioned)
                       and pack_key(*PACK_RE.fullmatch(products[sku]["pack"].casefold()).groups()) == key]
            if len(matches) == 1:
                if inquiry:
                    return Turn(intent=inquiry, lines=[LineIntent(sku=matches[0], evidence=text)])
                remainder = acknowledgement(PACK_RE.sub("", speech_text(text)))
                remainder = re.sub(r"^के\s+|(?:\s+of(?: the)?|\s+के)$", "", remainder)
                count = COUNT_ONLY.fullmatch(remainder)
                quantity = pending.get("quantity")
                if count:
                    token = count[1]
                    quantity = int(token) if token.isdecimal() else NUMBER_WORDS[token]
                return Turn(intent=pending["intent"], lines=[LineIntent(
                    sku=matches[0], quantity=quantity if quantity and 0 < quantity <= 10000 else None,
                    operation=pending["operation"], evidence=text,
                )])
    previous_inquiry = pending.get("intent") if pending else "stock" if stock_browsing else None
    if (not inquiry and previous_inquiry in INQUIRY_INTENTS
            and not explicit_order_request(text) and catalog_candidates(text, products, match_pack=False)
            and not QUANTITY_RE.search(PACK_RE.sub("", re.sub(r"\bp\d{3}\b", "", speech_text(text))))):
        inquiry = previous_inquiry
    if inquiry:
        matches = catalog_candidates(text, products) or stock_pack_candidates(text, products, stock_scope)
        if len(matches) == 1:
            sku = matches[0]["id"]
        else:
            reference = PRODUCT_REFERENCE.search(value) or last_purchase or (price and PRICE_FOLLOWUP.fullmatch(phrase))
            sku = None
            if reference and not matches and not catalog_candidates(text, products, match_pack=False):
                sku = (pending or {}).get("sku") or focus
                if sku and (pack := PACK_RE.search(speech_text(text))):
                    current = products[sku]
                    size = pack_key(*pack.groups())
                    sku = next((p["id"] for p in products.values() if p["name"] == current["name"]
                                and pack_key(*PACK_RE.fullmatch(p["pack"].casefold()).groups()) == size), None)
        return Turn(intent=inquiry, lines=[LineIntent(sku=sku, evidence=text)] if sku else [])
    if pending and pending["kind"] in OFFER_KINDS and question:
        mentioned = catalog_candidates(text, products, match_pack=False)
        if (products[pending["sku"]] in mentioned or not mentioned and (
                PRODUCT_REFERENCE.search(value) or re.search(r"\b(?:offering|alternative|substitute|instead)\b", value)
        )):
            return Turn(intent="offer_details")
    if question:
        return Turn()
    if phase == "availability" and not (conflicting_product(text) or catalog_candidates(text, products)):
        return Turn()
    if pending and pending["kind"] in {"limit", "alternative"} and accepts_stock_offer(text):
        return Turn(intent="edit", lines=[LineIntent(
            sku=pending["sku"], quantity=pending["quantity"], evidence=text,
        )])
    chunks = re.split(r"\band\b|(?<!\S)(?:और|आणि|અને|మరియు|ಮತ್ತು|এবং)(?!\S)|,(?=\s*(?:\d+\s+)?[Pp]\d{3}\b)",
                      text, flags=re.IGNORECASE)
    lines = []
    for chunk in filter(str.strip, chunks):
        normalized = speech_text(chunk)
        matches = catalog_candidates(chunk, products)
        if not pending and not removal_requested(chunk):
            matches = matches or stock_pack_candidates(chunk, products, stock_scope)
        if conflicting_product(chunk):
            lines.append(LineIntent(evidence=chunk))
            continue
        if change := quantity_replacement(chunk):
            previous, requested = change
            options = replacement_candidates(chunk, products, cart or {}, previous)
            lines.append(LineIntent(sku=options[0]["id"] if len(options) == 1 else "",
                                    quantity=requested, evidence=chunk))
            continue
        if removal_requested(chunk):
            named = catalog_candidates(chunk, products, match_pack=False)
            in_cart = [product for product in named if cart and product["id"] in cart]
            if not PACK_RE.search(normalized):
                matches = in_cart or matches
            if not named and focus and cart and focus in cart and re.search(r"\b(?:it|that)\b|उसे|वो|वह", normalized):
                matches = [products[focus]]
            lines.append(LineIntent(sku=matches[0]["id"] if len(matches) == 1 else "",
                                    operation="remove", evidence=chunk))
            continue
        current_sku = (pending or {}).get("sku") or focus
        if not matches and current_sku and not PACK_RE.search(normalized) and not catalog_candidates(chunk, products, match_pack=False):
            count_request = COUNT_REQUEST.fullmatch(acknowledgement(chunk))
            if (QUANTITY_CORRECTION.search(normalized)
                    or re.search(r"\b(?:change it|of (?:that|it)|repeat|same as last time)\b|उसी|उसके|वही|और पीस|त्याचे|त्याच्या|आणखी",
                                 normalized)
                    or re.search(regional.RETAILER_REFERENCE, normalized)
                    or count_request and COUNT_ONLY.fullmatch(count_request[1])):
                matches = [products[current_sku]]
        if len(matches) > 1 and cart and QUANTITY_CORRECTION.search(normalized) and not PACK_RE.search(normalized):
            existing_packs = [product for product in matches if product["id"] in cart]
            matches = existing_packs or matches
        if pending and pending["kind"] == "pack_choices":
            pack = PACK_RE.search(normalized)
            if pack and not QUANTITY_RE.search(PACK_RE.sub("", normalized)):
                key = pack_key(*pack.groups())
                mentioned = catalog_candidates(chunk, products, match_pack=False)
                match = next((item for item in pending["choices"] if
                              (not mentioned or products[item["sku"]] in mentioned) and
                              pack_key(*PACK_RE.fullmatch(products[item["sku"]]["pack"].casefold()).groups()) == key), None)
                if match:
                    return Turn(intent="edit", lines=[LineIntent(
                        sku=match["sku"], quantity=match["quantity"], evidence=chunk,
                    )])
        unit = "boxes" if BOX_RE.search(normalized) else "units"
        qty_text = re.sub(r"\bp\d{3}\b", "", PACK_RE.sub("", normalized))
        if correction := QUANTITY_CORRECTION.search(qty_text):
            qty_text = qty_text[correction.end():]
        quantities = QUANTITY_RE.findall(HINDI_COMMAND_DO.sub("", qty_text))
        qty = None
        if len(quantities) == 1 and not INVALID_COUNT.search(qty_text):
            count = quantities[0]
            value = int(count) if count.isdecimal() else NUMBER_WORDS[count]
            qty = value if 0 < value <= 10000 else None
        pack = PACK_RE.search(normalized)
        if not matches and pack and pack_key(*pack.groups())[1] == "ml":
            named = catalog_candidates(chunk, products, match_pack=False)
            if len(named) == 1 and PACK_RE.fullmatch(named[0]["pack"].casefold())[2] in {"kg", "g"}:
                lines.append(LineIntent(sku=named[0]["id"], unit="litres", evidence=chunk))
                continue
        if len(matches) > 1 and pack and "gold" in normalized and pack[2] in {"l", "liter", "liters", "litre", "litres"}:
            if float(pack[1]).is_integer() and float(pack[1]) > 5:
                lines.append(LineIntent(sku=matches[0]["id"], quantity=int(float(pack[1])),
                                        unit="litres", evidence=chunk))
                continue
        if len(matches) != 1:
            if matches or explicit_order_request(chunk):
                lines.append(LineIntent(quantity=qty, unit=unit, evidence=chunk))
            continue
        operation = "set"
        if AMBIGUOUS_QUANTITY.search(normalized):
            qty = None
        elif re.search(r"\b(remove|delete|cancel)\b", normalized):
            operation = "remove"
        elif re.search(r"\b(repeat|same as last|last time)\b", normalized) and qty is None:
            operation = "repeat"
        elif re.search(r"\b(add|more|extra)\b|आणखी|जास्त", normalized):
            operation = "add"
        lines.append(LineIntent(sku=matches[0]["id"], quantity=qty, unit=unit, operation=operation, evidence=chunk))
    if lines:
        return Turn(intent="edit", lines=lines[:12])
    return Turn()
