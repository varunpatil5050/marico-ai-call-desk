import hmac
import re
from asyncio import Lock
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import ceil
from threading import RLock
from time import monotonic
from zoneinfo import ZoneInfo

from .interpret import (
    BOX_RE, INQUIRY_INTENTS, OFFER_KINDS, PACK_RE, QUANTITY_CORRECTION, STOCK_LIST_INTENTS, STOCK_OFFER_KINDS,
    SUGGESTION_KINDS, LineIntent, Turn, accepts_stock_offer, accepts_suggestion, acknowledgement,
    call_question, callback_days, callback_preference, carton_quantity,
    catalog_candidates, conflicting_product, contains_number, ends_order, explicit_control, finished_shopping, is_affirmative,
    is_negative,
    is_order_confirmation, normalize, pack_key, politely_declines, preface_only, quantity_replacement, removal_requested, replacement_candidates,
    shelf_report, speech_text, stock_pack_candidates,
)
from .marathi import MARATHI_COPY
from .locales import LANGUAGES, REGIONAL_UNIT
from .regional_copy import REGIONAL_COPY
from .store import PriceChanged, QuoteExpired, RuleViolation, identifier


IST = ZoneInfo("Asia/Kolkata")
CALLBACK_OPERATING_HOURS = (time(10), time(19))
RING_TIMEOUT_SECONDS = 45
QUOTE_LIFETIME_SECONDS = 120
STOCK_PAGE_SIZE = 3
# Open questions about an item the retailer is still adding. Ending the order drops that item.
CHOICE_KINDS = {"quantity", "catalog_pack", "pack_choices", "carton", "product_conflict", "unresolved"}
CONTROL_INTENTS = {"opt_out", "wrong_person", "callback", "complaint", "human", "insight", "switch"}
# The same open item question is asked at most this many times again before the item is dropped.
MAX_CHOICE_REPEATS = 2
COPY = {
    "greeting": ("Hello, this is Marico’s AI sales assistant. Am I speaking with {name}?",
                 "नमस्ते, मैं Marico का AI sales assistant हूँ। क्या {name} से बात हो रही है?",
                 "வணக்கம், நான் Marico AI விற்பனை உதவியாளர். {name} கடையிலிருந்து பேசுகிறீர்களா?"),
    "identity_retry": ("Are you with {name}? A simple yes or no is fine.",
                       "क्या आप {name} से हैं? बस हाँ या नहीं बताइए।",
                       "நீங்கள் {name} கடையிலிருந்து பேசுகிறீர்களா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்."),
    "identity_close": ("I couldn’t confirm the shop, so I’ll end the call here. Thank you.",
                       "दुकान की पुष्टि नहीं हो पाई। मैं कॉल यहीं समाप्त करता हूँ। धन्यवाद।",
                       "கடையை உறுதி செய்ய முடியவில்லை. இத்துடன் அழைப்பை முடிக்கிறேன். நன்றி."),
    "available": ("Is now a good time to talk about replenishment?",
                  "क्या अभी स्टॉक और ऑर्डर के बारे में बात कर सकते हैं?",
                  "சரக்கு நிரப்புவது பற்றி இப்போது பேசலாமா?"),
    "availability_retry": ("Can we talk now? Just say yes or no.",
                           "क्या अभी बात कर सकते हैं? बस हाँ या नहीं बताइए।",
                           "இப்போது பேசலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்."),
    "availability_close": ("I’ll let you get back to your day. Thank you.",
                           "मैं कॉल यहीं समाप्त करता हूँ। धन्यवाद।",
                           "இத்துடன் அழைப்பை முடிக்கிறேன். நன்றி."),
    "open": ("What would you like to restock?", "आपको कौन-सा स्टॉक चाहिए?", "எந்தப் பொருள் வேண்டும்?"),
    "anything_else": ("Anything else to add?", "और कुछ चाहिए?", "வேறு ஏதாவது வேண்டுமா?"),
    "review": ("Your order is {lines}. The billing total is {total} rupees. Should I place this order?",
               "आपका ऑर्डर है {lines}। कुल बिल {total} रुपये है। क्या मैं यही ऑर्डर कर दूँ?",
               "உங்கள் ஆர்டர் {lines}. மொத்தம் {total} ரூபாய். இந்த ஆர்டரை பதிவு செய்யலாமா?"),
    "unfinished_skipped": ("I’ve left out the items we didn’t finish adding.",
                           "अधूरी जानकारी वाला सामान शामिल नहीं किया है।",
                           "சேர்த்து முடிக்காத பொருட்களை விட்டுவிட்டேன்."),
    "added": ("I’ve noted {lines}.", "ठीक है, {lines} लिख लिया।", "{lines} சேர்த்துவிட்டேன்."),
    "cart_summary": ("So far, you have {lines}. The total is {total} rupees.",
                     "अभी तक {lines}। कुल {total} रुपये हैं।",
                     "இதுவரை {lines}. மொத்தம் {total} ரூபாய்."),
    "cart_empty": ("The order is empty so far.", "अभी तक ऑर्डर में कुछ नहीं है।", "இதுவரை ஆர்டரில் எதுவும் இல்லை."),
    "removed": ("I’ve removed {item}.", "ठीक है, {item} हटा दिया।", "{item} நீக்கப்பட்டது."),
    "not_in_cart": ("{item} is already out of the order.", "{item} ऑर्डर में नहीं है।", "{item} ஆர்டரில் இல்லை."),
    "which_remove": ("Which item should I remove?", "कौन-सा सामान हटाऊँ?", "எந்தப் பொருளை நீக்க வேண்டும்?"),
    "which_cart_pack": ("Which pack should I remove? {choices}", "कौन-सा पैक हटाऊँ? {choices}",
                        "எந்தப் பேக்கை நீக்க வேண்டும்? {choices}"),
    "gold_oats": ("Do you mean Saffola Oats or Saffola Gold cooking oil?",
                  "आपको Saffola Oats चाहिए या Saffola Gold तेल?",
                  "Saffola Oats வேண்டுமா, Saffola Gold சமையல் எண்ணெய் வேண்டுமா?"),
    "confirm_again": ("Should I place that order? Please say yes or no.",
                      "क्या यही ऑर्डर लगा दूँ? हाँ या नहीं बताइए।",
                      "இந்த ஆர்டரை பதிவு செய்யலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்."),
    "confirmed": ("Your order is confirmed. We’ll send it to your distributor. Your reference ends in {reference}. Thank you.",
                  "ऑर्डर पक्का हो गया है। अब इसे आपके डिस्ट्रिब्यूटर को भेजा जाएगा। ऑर्डर नंबर के आख़िरी अक्षर {reference} हैं। धन्यवाद।",
                  "ஆர்டர் உறுதியானது. உங்கள் விநியோகஸ்தருக்கு அனுப்பப்படும். ஆர்டர் எண் {reference} என முடிகிறது. நன்றி."),
    "repeat_summary": ("I need to read the complete order again before taking your confirmation.",
                       "पुष्टि लेने से पहले मैं पूरा ऑर्डर फिर से पढ़ूँगा।",
                       "உறுதிப்படுத்துவதற்கு முன் முழு ஆர்டரையும் மீண்டும் படிக்க வேண்டும்."),
    "clarify": ("Could you say the product, pack size, and exact quantity?",
                "कौन-सा प्रोडक्ट, कौन-सा पैक और कितने पीस चाहिए?",
                "பொருள், பேக் அளவு, எண்ணிக்கை சொல்ல முடியுமா?"),
    "quantity": ("How many units of {item} do you need?",
                 "{item} के कितने पीस चाहिए?", "{item} எத்தனை பீஸ் வேண்டும்?"),
    "pack_quantity": ("How many packets of {item} do you need?",
                      "{item} के कितने पैकेट चाहिए?", "{item} எத்தனை பாக்கெட் வேண்டும்?"),
    "more_quantity": ("How many more units of {item} should I add?",
                      "{item} के कितने पीस और जोड़ दूँ?", "{item} இன்னும் எத்தனை சேர்க்கலாம்?"),
    "quantity_retry": ("I have {item}. Just say the number of units you want, or say ‘skip item.’",
                       "{item} समझ आ गया। बस पीस की संख्या बताइए या कहिए ‘इसे छोड़ो’।",
                       "{item} புரிந்தது. எண்ணிக்கையை மட்டும் சொல்லுங்கள், அல்லது இதைத் தவிர்க்கச் சொல்லுங்கள்."),
    "more_quantity_retry": ("I have {item}. Just say how many extra units to add, or say ‘skip item.’",
                            "{item} समझ आ गया। बस बताइए कितने पीस और जोड़ूँ, या कहिए ‘इसे छोड़ो’।",
                            "{item} புரிந்தது. கூடுதலாக எத்தனை என்று மட்டும் சொல்லுங்கள், அல்லது இதைத் தவிர்க்கச் சொல்லுங்கள்."),
    "which_product": ("Which product are you asking about?", "आप किस प्रोडक्ट के बारे में पूछ रहे हैं?",
                      "எந்தப் பொருளைப் பற்றிக் கேட்கிறீர்கள்?"),
    "repair_options": ("Let’s take one item at a time. Which item do you need?",
                       "एक बार में एक प्रोडक्ट बता दीजिए। कौन-सा चाहिए?",
                       "ஒரு பொருளாகச் சொல்லுங்கள். எந்தப் பொருள் வேண்டும்?"),
    "review_existing": ("Would you like me to read back the items already in your order?",
                        "अभी तक जो सामान लिखा है, उसका ऑर्डर सुनाऊँ?",
                        "இதுவரை சேர்த்த பொருட்களின் பட்டியலை வாசிக்கவா?"),
    "purpose": ("I’m Marico’s automated sales assistant. I can check stock, look up prices, or help with an order.",
                "मैं Marico का AI सेल्स असिस्टेंट हूँ। स्टॉक, रेट या ऑर्डर में मदद कर सकता हूँ।",
                "நான் Marico நிறுவனத்தின் தானியங்கி விற்பனை உதவியாளர். இருப்பு, விலை, ஆர்டருக்கு உதவ முடியும்."),
    "caller_identity": ("This is Marico’s automated sales assistant.", "मैं Marico का AI सेल्स असिस्टेंट हूँ।",
                        "நான் Marico நிறுவனத்தின் தானியங்கி விற்பனை உதவியாளர்."),
    "call_reason": ("I’m calling to see what your shop needs to restock.",
                    "मैं यह पूछने के लिए कॉल कर रहा हूँ कि आपकी दुकान के लिए कौन-सा स्टॉक चाहिए।",
                    "உங்கள் கடைக்கு எந்தப் பொருட்களை மீண்டும் வாங்க வேண்டும் என்று கேட்க அழைத்தேன்."),
    "automated": ("I’m an automated assistant from Marico. I can ask a sales representative to follow up.",
                  "मैं Marico का AI असिस्टेंट हूँ। चाहें तो सेल्स प्रतिनिधि से आपसे बात करने को कह सकता हूँ।",
                  "நான் Marico நிறுவனத்தின் தானியங்கி உதவியாளர். விற்பனைப் பிரதிநிதி உங்களைத் தொடர்புகொள்ளக் கோரலாம்."),
    "wait": ("Sure, take your time.", "जी, आराम से देख लीजिए।", "சரி, நிதானமாகப் பாருங்கள்."),
    "go_ahead": ("Sure, go ahead.", "जी, बताइए।", "சரி, சொல்லுங்கள்."),
    "boxes": ("How many individual units are in each box? You can also give me the total number of pieces.",
              "एक बॉक्स में कितने पीस हैं? आप कुल पीस भी बता सकते हैं।",
              "ஒரு பெட்டியில் எத்தனை பீஸ்? மொத்த எண்ணிக்கையையும் சொல்லலாம்."),
    "boxes_total": ("Please tell me the exact product, pack size, and total number of pieces.",
                    "कृपया प्रोडक्ट, पैक और कुल पीस बताइए।",
                    "பொருள், பேக் அளவு, மொத்த எண்ணிக்கையைச் சொல்லுங்கள்."),
    "pack": ("Which pack would you like? {choices}.", "कौन-सा पैक चाहिए? {choices}।",
             "எந்த பேக் வேண்டும்? {choices}."),
    "pack_retry": ("Just tell me which of these you want: {choices}.",
                   "इनमें से जो पैक चाहिए, उसका साइज़ बता दीजिए। {choices}।",
                   "இந்த அளவுகளில் எது வேண்டும் என்று சொல்லுங்கள். {choices}."),
    "pack_skip": ("Say the pack size you want, or say ‘skip item.’",
                  "पैक का साइज़ बताइए, या कहिए ‘इसे छोड़ो’।",
                  "பேக் அளவைச் சொல்லுங்கள், அல்லது இதைத் தவிர்க்கச் சொல்லுங்கள்."),
    "offer_alt": ("{item} is out of stock. Would you like {qty} of {alternative} at {price} rupees per unit?",
                  "{item} स्टॉक में नहीं है। क्या {alternative} के {qty} पीस चाहिए? एक पीस {price} रुपये का है।",
                  "{item} கையிருப்பில் இல்லை. {alternative} {qty} பீஸ் வேண்டுமா? ஒரு பீஸ் {price} ரூபாய்."),
    "out": ("{item} is unavailable. Would you like to ask for another item?",
            "{item} स्टॉक में नहीं है। कोई दूसरा प्रोडक्ट चाहिए?",
            "{item} கையிருப்பில் இல்லை. வேறு பொருள் வேண்டுமா?"),
    "limit": ("Only {available} units of {item} are available. Would you like that quantity?",
              "{item} के सिर्फ़ {available} पीस उपलब्ध हैं। क्या इतने पीस चाहिए?",
              "{item} {available} பீஸ் மட்டுமே உள்ளது. அந்த எண்ணிக்கை வேண்டுமா?"),
    "accept_quantity": ("Should I add {quantity} units of {item}?", "क्या {item} के {quantity} पीस जोड़ दूँ?",
                        "{item} {quantity} பீஸ் சேர்க்கலாமா?"),
    "price": ("{item} bills at {price} rupees per {unit}. Its listed MRP is {mrp} rupees.",
              "{item} का बिलिंग रेट {price} रुपये प्रति {unit} है। MRP {mrp} रुपये है।",
              "{item} பில்லிங் விலை {price} ரூபாய் ஒரு {unit}. MRP {mrp} ரூபாய்."),
    "offer_price": ("That’s {total} rupees for {quantity} units of {item}, at {price} each.",
                    "{item} के {quantity} पीस का बिल {total} रुपये होगा। एक पीस {price} रुपये का है।",
                    "{item} {quantity} பீஸ் மொத்தம் {total} ரூபாய். ஒரு பீஸ் {price} ரூபாய்."),
    "offered_item": ("The pack I offered is {item}.", "मैंने {item} का पैक सुझाया था।", "நான் பரிந்துரைத்த பேக் {item}."),
    "stock": ("The distributor has {available} units of {item} in stock.",
              "डिस्ट्रिब्यूटर के पास {item} के {available} पीस हैं।",
              "விநியோகஸ்தரிடம் {item} {available} பீஸ் கையிருப்பில் உள்ளது."),
    "stock_list": ("Your distributor has {lines} in stock.",
                   "आपके डिस्ट्रिब्यूटर के पास अभी {lines} स्टॉक में हैं।",
                   "உங்கள் விநியோகஸ்தரிடம் {lines} கையிருப்பில் உள்ளது."),
    "stock_line": ("{available} units of {item}", "{item} के {available} पीस", "{item} {available} பீஸ்"),
    "stock_more_options": ("There are more options. I can also check a particular brand or pack.",
                           "और भी विकल्प हैं। आप किसी ब्रांड या पैक के बारे में पूछ सकते हैं।",
                           "மேலும் பொருட்கள் உள்ளன. குறிப்பிட்ட பிராண்ட் அல்லது பேக் பற்றி கேட்கலாம்."),
    "stock_list_end": ("I’ve listed everything currently in stock.",
                       "अभी जो स्टॉक में है, उसकी पूरी सूची बता दी है।",
                       "தற்போது கையிருப்பில் உள்ள அனைத்தையும் சொல்லிவிட்டேன்."),
    "stock_none": ("Your distributor has no stock available right now.",
                   "आपके डिस्ट्रिब्यूटर के पास अभी कोई स्टॉक उपलब्ध नहीं है।",
                   "உங்கள் விநியோகஸ்தரிடம் இப்போது கையிருப்பு கிடைக்கவில்லை."),
    "stock_unavailable": ("{items} is out of stock.", "{items} अभी स्टॉक में नहीं है।",
                          "{items} தற்போது கையிருப்பில் இல்லை."),
    "stock_missing_packs": ("Out of stock right now: {items}.", "ये पैक अभी स्टॉक में नहीं हैं। {items}।",
                            "தற்போது கையிருப்பில் இல்லாத பேக்குகள். {items}."),
    "history": ("You last bought {last} of {item}. Would you like to add {quantity} units now?",
                "पिछली बार आपने {item} के {last} पीस लिए थे। क्या अभी {quantity} पीस जोड़ दूँ?",
                "கடைசியாக {item} {last} பீஸ் வாங்கினீர்கள். இப்போது {quantity} பீஸ் சேர்க்கலாமா?"),
    "last_purchase": ("Your last purchase of {item} was {last} units.",
                      "पिछली बार आपने {item} के {last} पीस लिए थे।", "கடைசியாக {item} {last} பீஸ் வாங்கினீர்கள்."),
    "no_purchase_history": ("I don’t have a previous purchase on record for {item}.",
                             "{item} की पिछली खरीद का रिकॉर्ड मेरे पास नहीं है।",
                             "{item} முன்பு வாங்கியதாக என்னிடம் பதிவு இல்லை."),
    "shelf_history": ("With {shelf} units on your shelf, I’d suggest adding {quantity} of {item}. Shall I add them?",
                      "आपके पास {shelf} पीस हैं। क्या {item} के {quantity} पीस और जोड़ दूँ?",
                      "உங்கள் கடையில் {shelf} பீஸ் இருக்கின்றன. {item} {quantity} பீஸ் கூடுதலாக சேர்க்கலாமா?"),
    "shelf_covers": ("Your shelf stock and draft cover the estimated refill for {item}.",
                     "{item} के लिए दुकान का स्टॉक और कार्ट मिलाकर अनुमानित ज़रूरत पूरी है।",
                     "{item} நிரப்பக் கணித்த அளவுக்கு கடை இருப்பும் வரைவில் உள்ள அளவும் போதும்."),
    "shelf_noted": ("I’ve noted your shelf stock. How many units of {item} would you like?",
                    "आपकी दुकान का स्टॉक लिख लिया। {item} के कितने पीस चाहिए?",
                    "உங்கள் கடை இருப்பைக் குறித்துக்கொண்டேன். {item} எத்தனை பீஸ் வேண்டும்?"),
    "shelf_clarify": ("Which product and pack do you have on the shelf, and how many units?",
                      "दुकान में किस प्रोडक्ट का कौन-सा पैक है, और कितने पीस बचे हैं?",
                      "உங்கள் கடையில் எந்தப் பொருள், எந்தப் பேக், எத்தனை பீஸ் இருக்கின்றன?"),
    "upsell": ("For {product}, {old_qty} {old_pack} packs cost {old_value} rupees. {new_qty} {new_pack} packs give the same "
               "amount for {new_value} rupees. Would you like to switch?",
               "{product} के {old_pack} वाले {old_qty} पैक {old_value} रुपये के हैं। उतनी ही मात्रा {new_pack} के {new_qty} पैक में "
               "{new_value} रुपये की है। क्या बदल दूँ?",
               "{product}, {old_pack} அளவில் {old_qty} பேக்குகள் {old_value} ரூபாய். அதே அளவு {new_pack} பேக்குகள் {new_qty}, "
               "{new_value} ரூபாய். மாற்றலாமா?"),
    "upsell_unavailable": ("I don’t have a matching larger-pack offer. I’ve kept your current draft.",
                           "उतनी मात्रा वाला बड़ा पैक अभी नहीं दे सकता। आपका कार्ट वैसा ही है।",
                           "அதே அளவுக்கு பொருந்தும் பெரிய பேக் இல்லை. உங்கள் வரைவு அப்படியே உள்ளது."),
    "upsell_changed": ("I’ve switched to {lines}. Anything else?", "अब {lines} कर दिया। और कुछ चाहिए?",
                       "{lines} என மாற்றிவிட்டேன். வேறு ஏதாவது வேண்டுமா?"),
    "assortment": ("Would you like to try {item}? Your distributor has {available} units at {price} rupees each.",
                   "क्या आप {item} रखना चाहेंगे? डिस्ट्रिब्यूटर के पास {available} पीस हैं। हर पीस का रेट {price} रुपये है।",
                   "{item} சேர்க்க விரும்புகிறீர்களா? ஒரு பீஸ் {price} ரூபாய். {available} பீஸ் கையிருப்பில் உள்ளது."),
    "empty": ("There are no items in the cart yet. What would you like?",
              "ऑर्डर में अभी कोई सामान नहीं है। क्या चाहिए?",
              "ஆர்டரில் இன்னும் பொருட்கள் இல்லை. என்ன வேண்டும்?"),
    "pending": ("One item still needs a choice. Give me the exact pack and units, or say ‘skip item.’",
                "एक सामान की जानकारी बाकी है। पैक और पीस बताइए, या कहिए ‘इसे छोड़ो’।",
                "ஒரு பொருளைத் தேர்வு செய்ய வேண்டும். பேக் மற்றும் எண்ணிக்கை சொல்லுங்கள்."),
    "left": ("I skipped that item. What else do you need?", "मैंने उसे छोड़ दिया। और क्या चाहिए?",
             "அந்தப் பொருளை நீக்கிவிட்டேன். வேறு என்ன வேண்டும்?"),
    "wrong": ("Thanks for letting me know. I’ll end the call.", "बताने के लिए धन्यवाद। मैं कॉल बंद करता हूँ।",
              "தெரிவித்ததற்கு நன்றி. அழைப்பை முடிக்கிறேன்."),
    "decline": ("No problem. Thank you for your time.", "कोई बात नहीं। आपका धन्यवाद।",
                "பரவாயில்லை. உங்கள் நேரத்திற்கு நன்றி."),
    "opt_out": ("I’ve recorded your request to stop these calls.", "आपका दोबारा कॉल न करने का अनुरोध दर्ज है।",
                 "மீண்டும் அழைக்க வேண்டாம் என்ற உங்கள் கோரிக்கை பதிவு செய்யப்பட்டது."),
    "callback": ("I’ve noted your callback request for the team to arrange.", "आपका कॉलबैक अनुरोध टीम के लिए दर्ज है।",
                 "மீண்டும் அழைக்குமாறு உங்கள் கோரிக்கை பதிவு செய்யப்பட்டது."),
    "callback_scheduled": ("I’ve scheduled your callback for {day}, between {start} and {end} India time.",
                           "आपका कॉलबैक {day} को {start} से {end} के बीच, भारतीय समय के अनुसार दर्ज है।",
                           "{day} அன்று இந்திய நேரம் {start} முதல் {end} வரை மீண்டும் அழைக்கப் பதிவு செய்துள்ளேன்."),
    "complaint": ("I’m sorry that happened. I’ve logged this for the distributor team.",
                  "इस परेशानी के लिए खेद है। मैंने distributor की टीम के लिए शिकायत दर्ज कर दी है।",
                  "நடந்ததற்கு வருந்துகிறேன். விநியோகஸ்தர் குழுவிடம் பதிவு செய்துள்ளேன்."),
    "human": ("I’ve logged a request for the sales team to follow up.",
              "मैंने सेल्स टीम के लिए आपसे संपर्क करने का अनुरोध दर्ज किया है।",
              "விற்பனைப் பிரதிநிதி உங்களைத் தொடர்புகொள்ள கோரிக்கை பதிவு செய்தேன்."),
    "insight": ("I’ve noted that feedback. Thank you.", "मैंने आपकी बात दर्ज कर ली है। धन्यवाद।",
                "உங்கள் கருத்தை பதிவு செய்தேன். நன்றி."),
    "discount": ("I can quote the listed billing price. A representative can review discount requests.",
                 "मैं सूची वाला बिलिंग रेट बता सकता हूँ। छूट के लिए प्रतिनिधि मदद कर सकते हैं।",
                 "பட்டியல் விலையைச் சொல்லலாம். தள்ளுபடி கோரிக்கையை பிரதிநிதி பார்க்கலாம்."),
    "switch": ("Of course. What would you like to order?", "ज़रूर। आप क्या ऑर्डर करना चाहेंगे?",
               "சரி. உங்களுக்கு என்ன ஆர்டர் வேண்டும்?"),
    "switch_continue": ("Of course, we can continue in English.", "ज़रूर, हम हिंदी में बात जारी रख सकते हैं।",
                        "சரி, தமிழில் தொடர்ந்து பேசலாம்."),
    "stock_changed": ("Availability changed. Tell me how you want to revise those items.",
                      "स्टॉक बदल गया है। बताइए आप ऑर्डर कैसे बदलना चाहेंगे।",
                      "கையிருப்பு மாறிவிட்டது. ஆர்டரை எப்படி மாற்ற வேண்டும்?"),
}


def amount(paise):
    return f"{paise // 100}.{paise % 100:02d}" if paise % 100 else str(paise // 100)


def replenishment_target(history, cadence):
    monthly = Decimal(str(history["average"]))
    weighted = Decimal("0.6") * history["last"] + Decimal("0.4") * monthly * cadence / 30
    return int(weighted.to_integral_value(rounding=ROUND_HALF_UP))


def callback_slot(text, callback_time, relation, simulated_at, preferred_window):
    value = normalize(text)
    days = callback_days(value)
    ambiguous_clock = re.search(r"\b(?:at|after|before) (?:[1-9]|1[0-2]):\d\d\b(?!\s*[ap]\.?\s*m\b)", value)
    if (not callback_time or simulated_at is None or len(days) != 1 or ambiguous_clock
            or re.search(r"\b(or|if|unless|maybe|next)\b", value)
            or explicit_control(value, "shop") != "callback"):
        return None, None
    try:
        day = simulated_at.date() + timedelta(days=int(days[0] == "tomorrow"))
    except OverflowError:
        return None, None
    window_start, window_end = map(time.fromisoformat, preferred_window.split("-"))
    start = datetime.combine(day, max(window_start, CALLBACK_OPERATING_HOURS[0]))
    end = datetime.combine(day, min(window_end, CALLBACK_OPERATING_HOURS[1]))
    requested = datetime.combine(day, time.fromisoformat(callback_time))
    if relation == "at":
        start, end = max(start, requested), min(end, requested + timedelta(minutes=1))
    elif relation == "before":
        end = min(end, requested)
    else:
        start = max(start, requested)
    start = max(start, simulated_at)
    if start >= end:
        return None, None
    return start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")


@dataclass
class Call:
    id: str
    token: str
    retailer: dict
    mode: str
    language: str
    status: str
    simulated_at: datetime | None = None
    ring_until: float | None = None
    lock: RLock = field(default_factory=RLock, repr=False)
    typed_turn_lock: Lock = field(default_factory=Lock, repr=False)
    phase: str = "identity"
    identity_retries: int = 0
    availability_retries: int = 0
    clarification_attempts: int = 0
    cart: dict = field(default_factory=dict)
    revision: int = 0
    focus: str | None = None
    pending: dict | None = None
    remaining_edits: list[tuple[LineIntent, str]] = field(default_factory=list)
    offer: dict | None = None
    order_id: str | None = None
    messages: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    active_reply: dict | None = None
    voice_connected: bool = False
    started_audio: set = field(default_factory=set)
    provided_audio: set = field(default_factory=set)
    seen_turns: dict = field(default_factory=dict)
    cross_sell_offered: bool = False
    upsell_offered: bool = False
    shelf_units: dict = field(default_factory=dict)
    recommended_skus: set = field(default_factory=set)
    shown_stock: set[str] = field(default_factory=set)
    stock_browsing: bool = False
    stock_scope: tuple[str, ...] = ()
    guarded_choice: dict | None = None
    choice_repeats: int = 0


class Engine:
    def __init__(self, data, store, *, ring_seconds=RING_TIMEOUT_SECONDS):
        self.data = data
        self.store = store
        self.calls = {}
        self.ring_seconds = ring_seconds

    def retailers(self, simulated_at=None, mode="text"):
        self.expire_ringing()
        simulated_iso = simulated_at.isoformat(timespec="seconds") if simulated_at else None
        suppressed, busy, attempts, callbacks = self.store.queue_state(simulated_iso)
        distributors = {retailer["distributor"] for retailer in self.data.retailers.values()}
        stock_by_distributor = {distributor: self.store.balances(distributor) for distributor in distributors}
        result = []
        value_by_store = {}
        for retailer in self.data.retailers.values():
            stock = stock_by_distributor[retailer["distributor"]]
            eligible = [
                (sku, info) for sku, info in self.data.history[retailer["id"]].items()
                if info["days"] >= retailer["cadence"]
            ]
            due = available = value = 0
            urgency = []
            for sku, info in eligible:
                product = self.data.products[sku]
                target = replenishment_target(info, retailer["cadence"])
                if target < product["minimum"]:
                    continue
                due += target
                cap = min(stock.get(sku, 0), target)
                if cap < product["minimum"]:
                    continue
                available += cap
                value += cap * product["price"]
                urgency.append(min(info["days"] / (1.5 * retailer["cadence"]), 1))
            best = sorted(urgency, reverse=True)[:2]
            is_blocked = retailer["dnc"] or retailer["id"] in suppressed
            if not is_blocked:
                value_by_store[retailer["id"]] = value
            start, end = map(time.fromisoformat, retailer["window"].split("-"))
            retailer_id = retailer["id"]
            callback_id, callback_end = callbacks.get(retailer_id, (None, None))
            if is_blocked:
                reason = "do_not_call"
            elif retailer_id in busy:
                reason = "call_in_progress"
            elif simulated_at and not start <= simulated_at.time() < end:
                reason = "outside_window"
            elif mode == "voice" and retailer["language"] not in LANGUAGES:
                reason = "unsupported_voice_language"
            elif callback_id:
                reason = "callback_due"
            elif not available:
                reason = "no_in_stock_replenishment"
            else:
                reason = "eligible"
            result.append({**retailer, "blocked": is_blocked, "reason": reason,
                           "callable": reason in {"callback_due", "eligible"},
                           "callback_id": callback_id if reason == "callback_due" else None,
                           "callback_end_ist": callback_end if reason == "callback_due" else None,
                           "last_attempt_utc": attempts.get(retailer_id),
                           "replenishment": {"due_units": due, "available_units": available, "value_paise": value},
                           "priority_points": {"urgency": 50 * sum(best) / len(best) if best else 0,
                                               "coverage": 15 * available / due if due else 0}})
        values = sorted(value_by_store.values())
        p95 = values[int((len(values) - 1) * 0.95)] if values else 0
        for item in result:
            points = item["priority_points"]
            points["value"] = 35 * min(value_by_store.get(item["id"], 0) / p95, 1) if p95 else 0
            item["score"] = round(sum(points.values())) if not item["blocked"] else 0
        return sorted(result, key=lambda item: (
            not item["callable"], not item["callback_id"], item["callback_end_ist"] or "", -item["score"],
            item["last_attempt_utc"] or "", item["id"],
        ))

    def dial(self, retailer_id, mode, simulated_time, simulated_date=None, callback_id=None):
        self.expire_ringing()
        retailer = self.data.retailers.get(retailer_id)
        if not retailer:
            raise RuleViolation("Unknown retailer.")
        current = time.fromisoformat(simulated_time)
        simulated_at = datetime.combine(simulated_date or datetime.now(IST).date(), current)
        start, end = map(time.fromisoformat, retailer["window"].split("-"))
        language = LANGUAGES.get(retailer["language"], "en-IN")
        status = "ringing"
        if retailer["dnc"]:
            status = "blocked"
        elif not start <= current < end:
            status = "outside_window"
        elif mode == "voice" and retailer["language"] not in LANGUAGES:
            raise RuleViolation(f"Live microphone is unavailable for {retailer['language']}. Choose another retailer.")
        call_id = identifier()
        status = self.store.dial(call_id, retailer_id, status, callback_id=callback_id,
                                 simulated_at=simulated_at.isoformat(timespec="seconds"))
        deadline = monotonic() + self.ring_seconds if status == "ringing" else None
        call = Call(call_id, identifier(), retailer, mode, language, status, simulated_at=simulated_at, ring_until=deadline)
        self.calls[call_id] = call
        if status == "blocked":
            self._trace(call, "DNC_BLOCK", "Contact suppressed before ringing.")
        elif status == "outside_window":
            self._trace(call, "WINDOW_BLOCK", f"Preferred calling window is {retailer['window']} IST.")
        elif callback_id:
            self._trace(call, "CALLBACK_DIAL", f"Scheduled callback at {simulated_at:%Y-%m-%d %H:%M} IST.")
        else:
            self._trace(call, "DIAL", f"Simulated dial within {retailer['window']} IST.")
        return call

    def get(self, call_id, token):
        call = self.calls.get(call_id)
        if not call or not hmac.compare_digest(call.token, token):
            raise RuleViolation("Call session is unavailable.")
        return call

    def _trace(self, call, code, detail):
        call.trace.append({"code": code, "detail": detail})

    def _phrase(self, call, key, **fields):
        if call.language == "mr-IN":
            return MARATHI_COPY[key].format(**fields)
        if call.language in REGIONAL_COPY:
            return REGIONAL_COPY[call.language][key].format(**fields)
        column = {"en-IN": 0, "hi-IN": 1, "ta-IN": 2}[call.language]
        return COPY[key][column].format(**fields)

    def _speak(self, call, key, **fields):
        return self._say(call, self._phrase(call, key, **fields))

    def _say(self, call, text):
        generation = identifier()
        call.active_reply = {"id": generation, "text": text, "language": call.language}
        call.messages.append({"role": "agent", "text": text, "language": call.language})
        return generation

    def _converse(self, call, turn, fallback):
        text = " ".join(turn.spoken.split())
        text = re.split(r"(?<=[.!?।])\s+", text, maxsplit=1)[0]
        mismatched_script = call.language == "en-IN" and re.search(r"[\u0900-\u097f\u0b80-\u0bff]", text)
        repeated = any(acknowledgement(message["text"]) == acknowledgement(text)
                       for message in call.messages[-5:] if message["role"] == "agent")
        if (turn._model and 0 < len(text) <= 125 and not mismatched_script and not repeated
                and not re.search(r"[\d₹$<>]|https?://|\bwww\.", text)):
            self._say(call, text)
        else:
            self._speak(call, fallback)

    def answer(self, call):
        with call.lock:
            self._expire_ring(call, monotonic())
            if call.status != "ringing":
                raise RuleViolation("This call is not ringing.")
            if not self.store.answer(call.id, call.retailer["id"]):
                call.status = "blocked"
                call.ring_until = None
                self._trace(call, "DNC_BLOCK", "Contact suppressed at answer.")
                return
            call.status = "active"
            call.ring_until = None
            self._speak(call, "greeting", name=call.retailer["name"])

    def hangup(self, call, status="ended"):
        with call.lock:
            if call.status in {"ringing", "active"}:
                self._invalidate(call)
                call.active_reply = None
                self.store.close(call.id, status)
                call.status = status
                call.ring_until = None
                self._trace(call, "CALL_ENDED", status)

    def _expire_ring(self, call, now):
        if call.status == "ringing" and call.ring_until is not None and now >= call.ring_until:
            self.hangup(call, "no_answer")

    def expire_ringing(self):
        now = monotonic()
        for call in tuple(self.calls.values()):
            if call.status == "ringing":
                with call.lock:
                    self._expire_ring(call, now)

    def record_voice_failure(self, call, message):
        with call.lock:
            if call.status == "active":
                self._trace(call, "VOICE_ERROR", message)

    def resume_voice(self, call):
        with call.lock:
            if call.status != "active":
                return
            self._trace(call, "VOICE_RECONNECTED", "Speech recognition resumed. The cart was retained.")
            if call.phase == "review":
                self._review(call)
            else:
                previous = next((message["text"] for message in reversed(call.messages)
                                 if message["role"] == "agent"), None)
                if previous:
                    self._say(call, previous)

    def playback(self, call, generation):
        with call.lock:
            if call.offer and call.offer["generation"] == generation and call.status == "active":
                if call.mode == "voice" and generation not in call.provided_audio:
                    return False
                if not call.offer["played"]:
                    call.offer["played"] = True
                    self._trace(call, "READBACK_COMPLETE", "Latest summary was presented.")
                return True
            return False

    def speech_start(self, call):
        with call.lock:
            if call.status != "active":
                return False, None
            eligible = bool(call.offer and call.offer["played"])
            cancel = call.active_reply["id"] if call.active_reply else None
            if cancel:
                call.active_reply = None
            if not eligible and call.offer:
                self._invalidate(call)
                call.phase = "review"
            return eligible, cancel

    def _invalidate(self, call):
        if call.offer:
            self._trace(call, "READBACK_INVALIDATED", "A fresh read-back and confirmation are required.")
            call.offer = None
        if call.phase == "review":
            call.phase = "shop"

    def _lines(self, call):
        return [{
            "sku_id": sku, "name": self.data.products[sku]["name"], "pack": self.data.products[sku]["pack"],
            "quantity": qty, "billing_price_paise": self.data.products[sku]["price"],
        } for sku, qty in sorted(call.cart.items())]

    def _cart_summary(self, call):
        lines = self._lines(call)
        if lines:
            total = sum(line["quantity"] * line["billing_price_paise"] for line in lines)
            self._speak(call, "cart_summary", lines=self.line_description(lines, call.language), total=amount(total))
        else:
            self._speak(call, "cart_empty")
        self._trace(call, "CART_SUMMARY", f"Cart revision {call.revision}.")

    @staticmethod
    def line_description(lines, language):
        if language == "mr-IN":
            return ", ".join(f"{line['name']} {line['pack']} चे {line['quantity']} नग" for line in lines)
        if language in REGIONAL_UNIT:
            unit = REGIONAL_UNIT[language]
            return ", ".join(f"{line['name']} {line['pack']}, {line['quantity']} {unit}" for line in lines)
        word = {"en-IN": "units of", "hi-IN": "पीस", "ta-IN": "பீஸ்"}[language]
        return ", ".join(f"{line['quantity']} {word} {line['name']} {line['pack']}" for line in lines)

    def _review(self, call, *, finished=False):
        if finished and call.offer and call.offer["played"] and call.offer["expires_at"] > monotonic():
            self._speak(call, "confirm_again")
            return
        self._invalidate(call)
        skipped = False
        if finished:
            skipped = bool(call.remaining_edits or call.pending and call.pending["kind"] not in OFFER_KINDS | {"product_query"})
            if call.pending or call.remaining_edits:
                self._trace(call, "FINISHED_SHOPPING", "Only items already in the cart will be read back.")
            call.pending = None
            call.remaining_edits.clear()
        elif call.pending and call.pending["kind"] in SUGGESTION_KINDS:
            call.pending = None
        if call.pending:
            if call.pending["kind"] == "unresolved":
                self._speak(call, "pending")
            else:
                self._pending_question(call, Turn(), retry=call.pending["kind"] not in STOCK_OFFER_KINDS)
            return
        if call.remaining_edits:
            self._edit_cart(call, Turn(), "")
            return
        lines = self._lines(call)
        if not lines:
            if finished:
                self.hangup(call, "declined")
                self._speak(call, "decline")
            else:
                self._speak(call, "empty")
        else:
            total = sum(line["quantity"] * line["billing_price_paise"] for line in lines)
            summary = self._phrase(call, "review", lines=self.line_description(lines, call.language), total=amount(total))
            if skipped:
                summary = f"{self._phrase(call, 'unfinished_skipped')} {summary}"
            generation = self._say(call, summary)
            call.offer = {"id": identifier(), "revision": call.revision, "total": total, "lines": lines,
                          "generation": generation, "played": False,
                          "expires_at": monotonic() + QUOTE_LIFETIME_SECONDS}
            call.phase = "review"
            self._trace(call, "READBACK_CREATED", f"Cart revision {call.revision}, ₹{amount(total)}.")

    def _special(self, call, turn, text):
        if turn.intent == "opt_out":
            self._invalidate(call)
            self.store.suppress(call.id, call.retailer["id"])
            call.status = "opted_out"
            self._trace(call, "DNC_SET", "Future calls and open callbacks suppressed.")
            self._speak(call, "opt_out")
            return True
        if turn.intent in {"wrong_person", "decline"}:
            self.hangup(call, "wrong_person" if turn.intent == "wrong_person" else "declined")
            self._speak(call, "wrong" if turn.intent == "wrong_person" else "decline")
            return True
        if turn.intent in {"callback", "complaint", "human", "insight"}:
            callback_time, relation = callback_preference(text) if turn.intent == "callback" else (None, None)
            starts_at, ends_at = callback_slot(text, callback_time, relation, call.simulated_at, call.retailer["window"])
            self.store.add_followup(call.id, call.retailer["id"], turn.intent, text, callback_time, relation,
                                    callback_start=starts_at, callback_end=ends_at)
            if callback_time:
                self._trace(call, "CALLBACK_PREFERENCE", f"{relation.title()} {callback_time} IST.")
            self.hangup(call, turn.intent)
            if starts_at:
                start = datetime.fromisoformat(starts_at)
                end = datetime.fromisoformat(ends_at)
                self._trace(call, "CALLBACK_SCHEDULED", f"{start:%Y-%m-%d %H:%M}–{end:%H:%M} IST.")
                self._speak(call, "callback_scheduled", day=start.date().isoformat(), start=f"{start:%H:%M}", end=f"{end:%H:%M}")
            else:
                self._speak(call, turn.intent)
            return True
        return False

    def _product_question(self, call, turn, text):
        self._invalidate(call)
        pending = call.pending or {}
        if conflicting_product(text):
            if not pending:
                call.pending = {"kind": "product_query", "intent": turn.intent}
            self._speak(call, "gold_oats")
            return
        sku = turn.lines[0].sku if turn.lines else ""
        named = catalog_candidates(text, self.data.products, match_pack=False)
        choices = catalog_candidates(text, self.data.products)
        if turn.intent == "stock" and named:
            call.stock_scope = tuple(product["id"] for product in choices)
            if not choices:
                # The brand is known, but the requested pack is not in its catalogue.
                self._speak(call, "pack", choices=", ".join(f"{p['name']} {p['pack']}" for p in named))
                return
        if not named:
            choices = stock_pack_candidates(text, self.data.products, call.stock_scope)
        if len(choices) > 1:
            if turn.intent == "stock":
                self._stock_choices(call, choices)
                return
            if not pending or pending["kind"] == "product_query":
                self._ask_pack(call, choices, turn.intent)
            else:
                self._speak(call, "pack", choices=", ".join(f"{p['name']} {p['pack']}" for p in choices))
            return
        if len(choices) == 1:
            sku = choices[0]["id"]
        product = self.data.products.get(sku)
        if not product:
            if not pending:
                call.pending = {"kind": "product_query", "intent": turn.intent}
            self._repair(call, turn, text)
            return
        if (pending.get("kind") == "product_query" and pending["intent"] == turn.intent
                or pending.get("kind") == "catalog_pack" and pending["intent"] == turn.intent and sku in pending["skus"]):
            call.pending = None
        call.clarification_attempts = 0
        item = f"{product['name']} {product['pack']}"
        call.focus = sku
        if turn.intent == "stock":
            stock = self.store.balances(call.retailer["distributor"])
            if available := stock.get(sku, 0):
                self._speak(call, "stock", item=item, available=available)
            else:
                self._speak(call, "stock_unavailable", items=item)
            self._trace(call, "STOCK_QUERY", sku)
        elif turn.intent == "price":
            offered_quantity = pending.get("quantity") if pending.get("kind") in OFFER_KINDS and sku == pending.get("sku") else None
            if offered_quantity and not re.search(r"\b(?:mrp|per|each)\b|प्रति|एक पीस|ஒரு பீஸ்", normalize(text)):
                self._speak(call, "offer_price", item=item, quantity=offered_quantity,
                            price=amount(product["price"]), total=amount(product["price"] * offered_quantity))
            else:
                self._speak(call, "price", item=item, price=amount(product["price"]),
                            mrp=amount(product["mrp"]), unit=product["unit"])
            self._trace(call, "CATALOGUE_PRICE", sku)
        else:
            history = self.data.history[call.retailer["id"]].get(sku)
            if history:
                self._speak(call, "last_purchase", item=item, last=history["last"])
            else:
                self._speak(call, "no_purchase_history", item=item)
            self._trace(call, "PURCHASE_HISTORY_QUERY", sku)

    def _clear_stock_question(self, call):
        pending = call.pending or {}
        if pending.get("intent") == "stock":
            call.pending = None
        call.clarification_attempts = 0

    def _stock_choices(self, call, choices):
        self._clear_stock_question(call)
        stock = self.store.balances(call.retailer["distributor"])
        available = [product["id"] for product in choices if stock.get(product["id"], 0)]
        unavailable = [f"{product['name']} {product['pack']}" for product in choices if not stock.get(product["id"], 0)]
        replies = []
        if available:
            replies.append(self._stock_list_reply(call, available, stock))
        if unavailable:
            replies.append(self._phrase(call, "stock_missing_packs", items=", ".join(unavailable)))
        self._say(call, " ".join(replies))
        self._trace(call, "STOCK_QUERY", ", ".join(product["id"] for product in choices))

    def _stock_list_reply(self, call, skus, stock):
        products = self.data.products
        lines = [self._phrase(call, "stock_line", item=f"{products[sku]['name']} {products[sku]['pack']}",
                              available=stock[sku]) for sku in skus]
        return self._phrase(call, "stock_list", lines=", ".join(lines))

    def _stock_overview(self, call, *, more):
        self._invalidate(call)
        self._clear_stock_question(call)
        if not more:
            call.shown_stock.clear()
            call.stock_scope = ()
        stock = self.store.balances(call.retailer["distributor"])
        available = [sku for sku, units in stock.items() if units > 0]
        if not available:
            self._speak(call, "stock_none")
            self._trace(call, "STOCK_OVERVIEW", "No in-stock packs.")
            return
        history = self.data.history[call.retailer["id"]]
        remaining = sorted((sku for sku in available if sku not in call.shown_stock),
                           key=lambda sku: (-history.get(sku, {}).get("average", 0), sku))
        page = remaining[:STOCK_PAGE_SIZE]
        if not page:
            self._speak(call, "stock_list_end")
            return
        call.shown_stock.update(page)
        reply = self._stock_list_reply(call, page, stock)
        if len(remaining) > len(page):
            reply += " " + self._phrase(call, "stock_more_options")
        self._say(call, reply)
        self._trace(call, "STOCK_OVERVIEW", ", ".join(f"{sku}: {stock[sku]} units" for sku in page))

    def _ask_pack(self, call, choices, intent, quantity=None, *, operation="set"):
        call.pending = {"kind": "catalog_pack", "intent": intent, "operation": operation,
                        "skus": [p["id"] for p in choices], "quantity": quantity}
        self._pending_question(call, Turn())

    def _pending_question(self, call, turn, *, retry=False):
        pending = call.pending or {}
        if pending.get("kind") == "quantity":
            product = self.data.products[pending["sku"]]
            key = ("more_quantity" if pending.get("operation") == "add"
                   else "pack_quantity" if product["pack"].endswith("g") else "quantity")
            self._speak(call, key, item=f"{product['name']} {product['pack']}")
        elif pending.get("kind") == "product_query":
            self._speak(call, "which_product")
        elif pending.get("kind") == "catalog_pack":
            products = [self.data.products[sku] for sku in pending["skus"]]
            if len(products) <= 4:
                key = "pack_retry" if retry else "which_cart_pack" if pending["operation"] == "remove" else "pack"
                self._speak(call, key, choices=", ".join(f"{product['name']} {product['pack']}" for product in products))
            else:
                self._speak(call, "pack_skip" if retry else "clarify")
        elif pending.get("kind") == "pack_choices":
            self._speak(call, "pack_retry" if retry else "pack", choices=", ".join(
                f"{choice['quantity']} × {self.data.products[choice['sku']]['pack']}" for choice in pending["choices"]
            ))
        elif pending.get("kind") == "product_conflict":
            self._speak(call, "gold_oats")
        elif pending.get("kind") == "carton":
            self._speak(call, "boxes")
        elif pending.get("kind") in SUGGESTION_KINDS:
            self._say(call, pending["proposal"])
        elif pending.get("kind") in STOCK_OFFER_KINDS:
            product = self.data.products[pending["sku"]]
            self._speak(call, "accept_quantity", item=f"{product['name']} {product['pack']}", quantity=pending["quantity"])
        else:
            self._converse(call, turn, "clarify")

    def _repair(self, call, turn, text):
        call.clarification_attempts += 1
        pending = call.pending or {}
        self._trace(call, "SHOPPING_CLARIFICATION", f"Attempt {call.clarification_attempts} · {pending.get('kind', 'open')}.")
        if call.clarification_attempts == 1:
            if pending.get("kind") == "quantity":
                product = self.data.products[pending["sku"]]
                key = "more_quantity_retry" if pending.get("operation") == "add" else "quantity_retry"
                self._speak(call, key, item=f"{product['name']} {product['pack']}")
            else:
                self._pending_question(call, turn, retry=True)
        elif call.clarification_attempts == 2:
            if call.cart:
                self._speak(call, "review_existing")
            else:
                self._speak(call, "pack_skip" if pending.get("kind") in {"catalog_pack", "pack_choices"} else "repair_options")
        else:
            self._special(call, Turn(intent="human"), f"Could not resolve the retailer’s request. Last reply: {text}")

    def _need(self, call, sku, history, stock):
        prior = replenishment_target(history, call.retailer["cadence"])
        remaining = prior - call.shelf_units.get(sku, 0) - call.cart.get(sku, 0)
        unallocated = stock.get(sku, 0) - call.cart.get(sku, 0)
        return max(0, min(remaining, unallocated))

    def _recommend_product(self, call, sku, history, stock, quantity):
        product = self.data.products[sku]
        item = f"{product['name']} {product['pack']}"
        key = "shelf_history" if sku in call.shelf_units else "history"
        proposal = self._phrase(call, key, item=item, quantity=quantity, last=history["last"], shelf=call.shelf_units.get(sku))
        call.focus = sku
        call.pending = {"kind": "recommendation", "sku": sku, "quantity": quantity, "proposal": proposal,
                        "operation": "add" if sku in call.cart else "set"}
        call.recommended_skus.add(sku)
        prior = replenishment_target(history, call.retailer["cadence"])
        shelf = call.shelf_units.get(sku, "unknown")
        self._trace(call, "REPLENISHMENT", f"{sku} · last {history['last']} · {history['days']} days ago · "
                    f"{history['average']:g}/month · cadence {call.retailer['cadence']} days · estimate {prior} · "
                    f"shelf {shelf} · in draft {call.cart.get(sku, 0)} · distributor {stock.get(sku, 0)} · suggest {quantity}")
        self._say(call, proposal)

    def _shelf_stock(self, call, text):
        self._invalidate(call)
        if call.pending and call.pending["kind"] in SUGGESTION_KINDS:
            call.pending = None
        sku, quantity = shelf_report(text, self.data.products, call.focus) or (None, None)
        if sku is None or quantity is None:
            self._speak(call, "shelf_clarify")
            return
        call.shelf_units[sku] = quantity
        call.focus = sku
        self._trace(call, "SHELF_STOCK_REPORTED", f"{sku} · retailer reported {quantity} units on the shelf.")
        if call.pending and call.pending["kind"] not in SUGGESTION_KINDS:
            self._pending_question(call, Turn())
            return
        call.pending = None
        product = self.data.products[sku]
        item = f"{product['name']} {product['pack']}"
        history = self.data.history[call.retailer["id"]].get(sku)
        if history:
            stock = self.store.balances(call.retailer["distributor"])
            suggested = self._need(call, sku, history, stock)
            if suggested >= product["minimum"]:
                self._recommend_product(call, sku, history, stock, suggested)
                return
            if quantity + call.cart.get(sku, 0) >= replenishment_target(history, call.retailer["cadence"]):
                self._speak(call, "shelf_covers", item=item)
                return
        self._speak(call, "shelf_noted", item=item)

    def _recommend(self, call):
        if call.pending and call.pending["kind"] not in SUGGESTION_KINDS:
            self._pending_question(call, Turn())
            return
        call.pending = None
        self._invalidate(call)
        stock = self.store.balances(call.retailer["distributor"])
        history = self.data.history[call.retailer["id"]]
        needs = {sku: self._need(call, sku, item, stock) for sku, item in history.items() if sku not in call.cart}
        ranked = [sku for sku, quantity in needs.items()
                  if sku not in call.recommended_skus and quantity >= self.data.products[sku]["minimum"]]
        if call.cart:
            if call.cross_sell_offered:
                self._speak(call, "anything_else")
                return
            categories = {self.data.products[sku]["category"] for sku in call.cart}
            ranked = [sku for sku in ranked if self.data.products[sku]["category"] not in categories]
            opportunity = call.retailer["opportunity"].casefold()
            if "cross-sell" in opportunity:
                preferred = {brand.casefold() for brand in call.retailer["brands"]}
                candidates = [p for p in self.data.products.values() if p["id"] not in history and p["id"] not in call.cart
                              and p["category"] not in categories and stock.get(p["id"], 0) >= p["minimum"]
                              and p["brand"].casefold() in preferred
                              and not call.shelf_units.get(p["id"], 0)
                              and (p["name"].casefold() in opportunity or p["brand"].casefold() in opportunity)]
                if candidates:
                    product = min(candidates, key=lambda p: (p["name"].casefold() not in opportunity, p["price"], p["id"]))
                    sku = product["id"]
                    call.focus = sku
                    call.cross_sell_offered = True
                    proposal = self._phrase(call, "assortment", item=f"{product['name']} {product['pack']}",
                                            available=stock[sku], price=amount(product["price"]))
                    call.pending = {"kind": "recommendation", "sku": sku, "proposal": proposal}
                    self._trace(call, "ASSORTMENT_SUGGESTION", f"{sku} · {call.retailer['opportunity']}.")
                    self._say(call, proposal)
                    return
        if not ranked:
            self._speak(call, "open")
            return
        opportunity = call.retailer["opportunity"].casefold()
        sku = max(ranked, key=lambda x: (self.data.products[x]["name"].casefold() in opportunity,
                                         history[x]["days"], history[x]["last"]))
        if call.cart:
            call.cross_sell_offered = True
        self._recommend_product(call, sku, history[sku], stock, needs[sku])

    def _offer_upsell(self, call, sources, stock, *, prompted=False):
        if call.upsell_offered:
            return None
        products = self.data.products
        # The workbook's proactive hint is specifically for the plain coconut oil trade-up.
        hinted = "parachute 200 ml to 500 ml trade-up" in call.retailer["opportunity"].casefold()
        choices = []
        for source in sources:
            old = products[source]
            old_pack = PACK_RE.fullmatch(old["pack"].casefold())
            if not old_pack or (not prompted and (not hinted or source != "P002")):
                continue
            old_size, old_unit = pack_key(*old_pack.groups())
            old_qty = call.cart[source]
            old_cost = old_qty * old["price"]
            for sku, new in products.items():
                new_pack = PACK_RE.fullmatch(new["pack"].casefold())
                if (new["name"] != old["name"] or sku in call.cart or not new_pack
                        or (not prompted and sku != "P001")):
                    continue
                size, unit = pack_key(*new_pack.groups())
                if size <= old_size or old_unit != unit:
                    continue
                units, remainder = divmod(old_qty * old_size, size)
                if not remainder and new["minimum"] <= units <= stock.get(sku, 0) and units * new["price"] <= old_cost:
                    choices.append((int(units) * new["price"], source, sku, int(units), old_cost))
        if not choices:
            return None
        new_cost, source, sku, quantity, old_cost = min(choices)
        proposal = self._phrase(call, "upsell", product=products[source]["name"],
                                old_qty=call.cart[source], old_pack=products[source]["pack"],
                                new_qty=quantity, new_pack=products[sku]["pack"],
                                old_value=amount(old_cost), new_value=amount(new_cost))
        call.upsell_offered = True
        call.pending = {"kind": "upsell", "source": source, "sku": sku, "quantity": quantity,
                        "revision": call.revision, "proposal": proposal}
        self._trace(call, "UPSELL_OFFERED", f"{source} × {call.cart[source]} → {sku} × {quantity} · same volume or weight · "
                    f"₹{amount(old_cost)} → ₹{amount(new_cost)}")
        return proposal

    def _request_upsell(self, call, text):
        if call.pending and call.pending["kind"] not in SUGGESTION_KINDS:
            self._pending_question(call, Turn())
            return
        self._invalidate(call)
        call.pending = None
        named = catalog_candidates(text, self.data.products)
        sources = [sku for sku in call.cart if not named or self.data.products[sku] in named]
        stock = self.store.balances(call.retailer["distributor"])
        if proposal := self._offer_upsell(call, sources, stock, prompted=True):
            self._say(call, proposal)
        else:
            self._speak(call, "upsell_unavailable")

    def _accept_suggestion(self, call, text):
        pending = call.pending or {}
        if pending.get("kind") not in SUGGESTION_KINDS or not accepts_suggestion(text):
            self._pending_question(call, Turn())
            return
        sku = pending["sku"]
        quantity = pending.get("quantity")
        if pending["kind"] == "recommendation":
            if quantity is None:
                call.pending = {"kind": "quantity", "sku": sku}
                self._pending_question(call, Turn())
            else:
                edit = LineIntent(sku=sku, quantity=quantity, operation=pending["operation"], evidence=text)
                self._edit_cart(call, Turn(lines=[edit]), text)
            return
        call.pending = None
        stock = self.store.balances(call.retailer["distributor"])
        if pending["revision"] != call.revision or stock.get(sku, 0) < quantity:
            self._trace(call, "UPSELL_UNAVAILABLE", f"{sku} · current stock {stock.get(sku, 0)}; original draft retained.")
            self._speak(call, "upsell_unavailable")
            return
        self._invalidate(call)
        call.revision += 1
        source = pending["source"]
        del call.cart[source]
        call.cart[sku] = quantity
        call.focus = sku
        self.store.update_gap_cart(call.id, source, 0)
        self.store.update_gap_cart(call.id, sku, quantity)
        self._trace(call, "UPSELL_ACCEPTED", f"{source} replaced by {sku} × {quantity} in the draft.")
        self._speak(call, "upsell_changed", lines=self.line_description(
            [line for line in self._lines(call) if line["sku_id"] == sku], call.language))

    def _stock_exception(self, call, product, quantity, available, stock):
        sku = product["id"]
        self.store.record_gap(call.id, sku, quantity, available)
        self._trace(call, "STOCK_LIMIT", f"{sku}: requested {quantity}, available {available}.")
        item = f"{product['name']} {product['pack']}"
        if available >= product["minimum"]:
            call.pending = {"kind": "limit", "sku": sku, "quantity": available, "original": sku}
            self._speak(call, "limit", item=item, available=available)
            return
        candidates = [
            p for p in self.data.products.values()
            if p["id"] != sku and p["category"] == product["category"] and p["brand"] == product["brand"]
            and p["pack"] == product["pack"] and stock.get(p["id"], 0) >= max(quantity, p["minimum"])
        ]
        selection = None
        if candidates:
            alternative = min(candidates, key=lambda p: (-stock[p["id"]], abs(p["price"] - product["price"]), p["id"]))
            selection = (alternative, quantity)
        else:
            current_pack = PACK_RE.fullmatch(product["pack"].casefold())
            if current_pack:
                original_size, original_unit = pack_key(*current_pack.groups())
                for variant in sorted(self.data.products.values(), key=lambda p: p["id"]):
                    other_pack = PACK_RE.fullmatch(variant["pack"].casefold())
                    if variant["name"] != product["name"] or variant["id"] == sku or not other_pack:
                        continue
                    size, unit = pack_key(*other_pack.groups())
                    proposed, remainder = divmod(original_size * quantity, size)
                    if (unit == original_unit and not remainder
                            and variant["minimum"] <= proposed <= stock.get(variant["id"], 0)):
                        selection = (variant, int(proposed))
                        break
        if selection:
            alternative, alternative_quantity = selection
            call.pending = {"kind": "alternative", "sku": alternative["id"],
                            "quantity": alternative_quantity, "original": sku}
            self._speak(call, "offer_alt", item=item, qty=alternative_quantity, price=amount(alternative["price"]),
                        alternative=f"{alternative['name']} {alternative['pack']}")
        else:
            call.pending = {"kind": "unresolved", "original": sku}
            self._speak(call, "out", item=item)

    def _apply(self, call, edit, text, stock):
        wording = edit.evidence or text
        evidence = speech_text(wording)
        if conflicting_product(wording):
            call.pending = {"kind": "product_conflict"}
            self._trace(call, "PRODUCT_CLARIFICATION", "Gold cooking oil and Oats were both named.")
            self._speak(call, "gold_oats")
            return False
        replacement = quantity_replacement(wording)
        options = (replacement_candidates(wording, self.data.products, call.cart, replacement[0])
                   if replacement else catalog_candidates(wording, self.data.products))
        product = self.data.products.get(edit.sku)
        pending = call.pending or {}
        if not pending and not replacement:
            options = options or stock_pack_candidates(wording, self.data.products, call.stock_scope)
        catalog_selection = (pending.get("kind") == "catalog_pack" and edit.sku in pending["skus"]
                             and PACK_RE.search(evidence))
        if edit.unit != "per_box" and (edit.unit == "boxes" or BOX_RE.search(evidence)):
            if len(options) == 1 and edit.quantity and contains_number(PACK_RE.sub("", evidence), edit.quantity):
                call.pending = {"kind": "carton", "sku": options[0]["id"], "boxes": edit.quantity, "operation": edit.operation}
                self._speak(call, "boxes")
            else:
                call.pending = {"kind": "unresolved"}
                self._speak(call, "boxes_total")
            return False
        if len(options) > 1 and edit.unit != "litres" and not catalog_selection:
            if QUANTITY_CORRECTION.search(evidence) and not PACK_RE.search(evidence):
                options = [p for p in options if p["id"] in call.cart] or options
            if len(options) > 1:
                self._ask_pack(call, options, "edit", edit.quantity, operation=edit.operation)
                return False
        if options and product not in options:
            product = options[0] if len(options) == 1 else None
        if not product:
            call.pending = {"kind": "unresolved"}
            self._speak(call, "clarify")
            return False
        sku = product["id"]
        item = f"{product['name']} {product['pack']}"
        pack = PACK_RE.search(evidence)
        pack_unit = PACK_RE.fullmatch(product["pack"].casefold())[2]
        if pack_unit in {"kg", "g"} and (edit.unit == "litres" or pack and pack_key(*pack.groups())[1] == "ml"):
            call.pending = {"kind": "quantity", "sku": sku}
            call.focus = sku
            self._speak(call, "pack_quantity", item=item)
            return False
        if edit.unit == "litres":
            if product["name"] == "Saffola Gold" and edit.quantity and contains_number(text, edit.quantity):
                choices = [{"sku": p, "quantity": edit.quantity // capacity}
                           for p, capacity in (("P006", 1), ("P007", 5)) if p in self.data.products and edit.quantity % capacity == 0]
                call.pending = {"kind": "pack_choices", "choices": choices}
                self._speak(call, "pack", choices=" or ".join(
                    f"{choice['quantity']} × {self.data.products[choice['sku']]['pack']}" for choice in choices
                ))
            else:
                call.pending = {"kind": "unresolved"}
                self._speak(call, "clarify")
            return False
        quantity = edit.quantity
        per_box = (edit.unit == "per_box" and pending.get("kind") == "carton" and sku == pending["sku"]
                   and carton_quantity(text) == (quantity, "per_box"))
        matching_choice = any(item == {"sku": sku, "quantity": quantity} for item in pending.get("choices", []))
        selected_pack = catalog_selection and quantity == pending.get("quantity")
        expected = (sku == pending.get("sku") and quantity == pending.get("quantity") and (
            pending.get("kind") in {"limit", "alternative"} and accepts_stock_offer(text)
            or pending.get("kind") == "recommendation" and accepts_suggestion(text)
        ))
        if edit.operation == "repeat":
            quantity = self.data.history[call.retailer["id"]].get(sku, {}).get("last")
        elif not quantity or (not matching_choice and not selected_pack and not expected and not contains_number(
                PACK_RE.sub("", evidence), quantity)):
            if pending.get("kind") in {"limit", "alternative"} and sku == pending["sku"]:
                self._speak(call, "accept_quantity", item=item, quantity=pending["quantity"])
                return False
            call.pending = {"kind": "quantity", "sku": sku, "operation": edit.operation}
            call.focus = sku
            self._pending_question(call, Turn())
            return False
        if per_box:
            quantity *= pending["boxes"]
        if edit.operation == "add":
            quantity += call.cart.get(sku, 0)
        if not quantity or not product["minimum"] <= quantity <= 10000 or (edit.unit != "units" and not per_box):
            call.pending = {"kind": "unresolved"}
            self._speak(call, "clarify")
            return False
        original = pending.get("original")
        accepting_alternate = (pending.get("kind") == "alternative" and sku == pending["sku"]
                               and edit.operation == "set" and quantity <= pending["quantity"])
        alternate_units = quantity if accepting_alternate else None
        if accepting_alternate:
            prior = next((gap for gap in self.store.gaps(call.id) if gap["sku"] == original
                          and gap["substitute_sku"] == sku), None)
            allocated = (prior["substitute_units"] or 0) if prior else 0
            quantity += max(0, call.cart.get(sku, 0) - allocated)
        if quantity > stock.get(sku, 0):
            if accepting_alternate:
                call.pending = {"kind": "unresolved", "original": original}
                self._speak(call, "stock_changed")
                self._trace(call, "SUBSTITUTE_UNAVAILABLE", f"{sku} · {stock.get(sku, 0)} units remain.")
                return False
            self._stock_exception(call, product, quantity, stock.get(sku, 0), stock)
            return False
        self.store.update_gap_cart(call.id, sku, quantity, alternate_for=original if accepting_alternate else None,
                                  alternate_units=alternate_units)
        call.cart[sku] = quantity
        call.focus = sku
        self._trace(call, "CART_EDIT", f"{sku} · {quantity} units")
        return True

    def _remove(self, call, edit, text):
        wording = edit.evidence or text
        pending = call.pending or {}
        selecting_pack = pending.get("operation") == "remove" and edit.sku in pending.get("skus", ())
        if conflicting_product(wording):
            call.pending = {"kind": "product_conflict"}
            self._speak(call, "gold_oats")
            return None
        if not selecting_pack and not removal_requested(wording):
            self._speak(call, "which_remove")
            return None
        named = catalog_candidates(wording, self.data.products)
        matches = [p for p in named if p["id"] in call.cart]
        if len(matches) > 1 and not selecting_pack:
            self._ask_pack(call, matches, "edit", operation="remove")
            return None
        product = matches[0] if len(matches) == 1 else None
        if selecting_pack or not named and edit.sku == call.focus and edit.sku in call.cart:
            product = self.data.products.get(edit.sku)
        if product is None:
            if named and len({p["name"] for p in named}) == 1:
                item = named[0]["name"] if len(named) > 1 else f"{named[0]['name']} {named[0]['pack']}"
                return self._phrase(call, "not_in_cart", item=item)
            self._speak(call, "which_remove")
            return None
        sku = product["id"]
        if selecting_pack or pending.get("sku") == sku:
            call.pending = None
        if call.focus == sku:
            call.focus = None
        item = f"{product['name']} {product['pack']}"
        if call.cart.pop(sku, None) is None:
            return self._phrase(call, "not_in_cart", item=item)
        self.store.update_gap_cart(call.id, sku, 0)
        self._trace(call, "CART_REMOVE", sku)
        return self._phrase(call, "removed", item=item)

    def _edit_cart(self, call, turn, text):
        prior_choice = call.pending
        replaced = {edit.sku for edit in turn.lines if edit.sku and edit.operation in {"set", "remove"}}
        edits = [(edit, text) for edit in turn.lines]
        edits.extend((edit, utterance) for edit, utterance in call.remaining_edits if edit.sku not in replaced)
        call.remaining_edits = []
        self._invalidate(call)
        call.revision += 1
        stock = self.store.balances(call.retailer["distributor"])
        before = dict(call.cart)
        removals = []
        awaiting_reply = None
        awaiting_choice = None
        for index, (edit, utterance) in enumerate(edits):
            if edit.operation == "remove":
                response = self._remove(call, edit, utterance)
                if response is not None:
                    removals.append(response)
                    continue
            elif self._apply(call, edit, utterance, stock):
                call.pending = None
                continue
            awaiting_reply = call.active_reply["text"]
            awaiting_choice = call.pending
            for later, later_text in edits[index + 1:]:
                if later.operation != "remove":
                    call.remaining_edits.append((later, later_text))
                    continue
                saved_choice = call.pending
                message_count = len(call.messages)
                saved_reply = call.active_reply
                response = self._remove(call, later, later_text)
                if response is not None:
                    removals.append(response)
                else:
                    call.pending = saved_choice
                    call.active_reply = saved_reply
                    del call.messages[message_count:]
                    call.remaining_edits.append((later, later_text))
            break
        if awaiting_choice and call.pending is None:
            call.messages.pop()
            call.active_reply = None
            awaiting_reply = None
        changes = [line for line in self._lines(call) if before.get(line["sku_id"]) != line["quantity"]]
        if awaiting_reply and not changes and not removals and prior_choice == call.pending:
            call.messages.pop()
            self._repair(call, turn, text)
            return
        if changes or removals:
            call.clarification_attempts = 0
        upsell = None
        if changes:
            if prior_choice is None and not awaiting_reply and len(changes) == 1 and not removals:
                upsell = self._offer_upsell(call, [changes[0]["sku_id"]], stock)
            removals.append(self._phrase(call, "added", lines=self.line_description(changes, call.language)))
        if upsell:
            removals.append(upsell)
        elif changes and not awaiting_reply and not call.pending and not call.remaining_edits:
            removals.append(self._phrase(call, "anything_else"))
        if awaiting_reply:
            reply = " ".join([*removals, awaiting_reply])
            call.active_reply["text"] = reply
            call.messages[-1]["text"] = reply
        elif removals:
            self._say(call, " ".join(removals))
        else:
            self._cart_summary(call)

    def replayed_turn(self, call, turn_id, text):
        if turn_id not in call.seen_turns:
            return False
        if call.seen_turns[turn_id] != text:
            raise RuleViolation("This turn ID was already used with different text.")
        return True

    def turn(self, call, text, turn: Turn, turn_id, completed_offer_id=None, *, playing_offer_id=None):
        with call.lock:
            if self.replayed_turn(call, turn_id, text) or call.status != "active":
                return
            replies = len(call.messages)
            self._turn(call, text, turn, turn_id, completed_offer_id, playing_offer_id=playing_offer_id)
            self._guard_choice_loop(call, replies)

    def _guard_choice_loop(self, call, replies):
        """Stop asking the same item question forever: drop the item after repeated unanswered asks."""
        pending = call.pending
        if call.status != "active" or not pending or pending["kind"] not in CHOICE_KINDS:
            call.guarded_choice, call.choice_repeats = None, 0
            return
        agent = call.messages[-1] if len(call.messages) > replies and call.messages[-1]["role"] == "agent" else None
        if agent is None or agent["text"] == self._phrase(call, "go_ahead"):
            return
        if pending != call.guarded_choice:
            call.guarded_choice, call.choice_repeats = dict(pending), 0
            return
        call.choice_repeats += 1
        if call.choice_repeats <= MAX_CHOICE_REPEATS:
            return
        call.messages.pop()
        call.active_reply = None
        call.guarded_choice, call.choice_repeats = None, 0
        self._trace(call, "CHOICE_LOOP_STOPPED", f"Asked {MAX_CHOICE_REPEATS + 1} times · {pending['kind']} dropped.")
        if call.cart:
            self._review(call, finished=True)
        else:
            self._special(call, Turn(intent="human"), "The retailer could not choose an item after repeated questions.")

    def _turn(self, call, text, turn: Turn, turn_id, completed_offer_id=None, *, playing_offer_id=None):
        if len(call.seen_turns) >= 150:
            self.hangup(call, "turn_limit")
            return
        call.seen_turns[turn_id] = text
        previous_reply = call.messages[-1]["text"] if call.messages and call.messages[-1]["role"] == "agent" else ""
        review_existing = (call.phase == "shop" and bool(call.cart)
                           and previous_reply == self._phrase(call, "review_existing") and is_affirmative(text))
        if review_existing:
            turn = turn.model_copy(update={"intent": "review"})
        if call.phase in {"availability", "shop", "review"} and turn.intent in STOCK_LIST_INTENTS:
            if catalog_candidates(text, self.data.products, match_pack=False):
                turn = turn.model_copy(update={"intent": "stock"})
        if (call.phase == "shop" and turn.intent == "decline" and call.cart and not call.pending
                and previous_reply.endswith(self._phrase(call, "anything_else"))
                and (is_negative(text) or acknowledgement(text) in {"no thanks", "no thank you"})):
            turn = turn.model_copy(update={"intent": "review"})
        if turn.intent == "reject" and call.offer and call.offer["played"] and is_negative(text):
            turn = turn.model_copy(update={"intent": "decline"})
        call.messages.append({"role": "retailer", "text": text, "language": call.language})
        if turn._source:
            source = turn._model or turn._source
            self._trace(call, "VOICE_INTENT", f"{source} · {turn.intent}")
        if turn.intent == "fragment":
            return
        if call.phase in {"shop", "review"} and turn.intent not in CONTROL_INTENTS and preface_only(text):
            # "Do one thing": the retailer is about to change something. Invite it and keep the cart.
            self._invalidate(call)
            self._speak(call, "go_ahead")
            return
        if (call.phase in {"shop", "review"} and call.pending and call.pending["kind"] in CHOICE_KINDS
                and turn.intent not in CONTROL_INTENTS
                and (ends_order(text) or is_negative(text)
                     or turn.intent in {"decline", "confirm"} and not turn.lines)):
            # Declining, finishing or asking to confirm while an item question is open drops that item.
            self._trace(call, "CHOICE_DROPPED", f"{call.pending['kind']} · the retailer ended the order.")
            self._review(call, finished=True)
            return
        if (call.phase == "review" and call.offer and not call.pending and turn.intent not in CONTROL_INTENTS | {"confirm"}
                and not turn.lines and ends_order(text) and not (is_negative(text) or politely_declines(text))):
            # At the read-back, "confirm the order" is consent and "that's all" or "make the bill" asks again.
            if is_order_confirmation(text, allow_order_done=True):
                turn = turn.model_copy(update={"intent": "confirm"})
            else:
                self._speak(call, "confirm_again")
                return
        if (call.phase == "shop" and call.cart and not call.pending and not call.offer and not call.remaining_edits
                and turn.intent not in CONTROL_INTENTS and not turn.lines and ends_order(text)):
            # "That's all", "make the bill", "confirm the order": read back the cart instead of asking again.
            self._review(call, finished=True)
            return
        if turn.intent not in {"repeat", "wait", "switch"}:
            call.stock_browsing = turn.intent in STOCK_LIST_INTENTS | {"stock"}
        if self._special(call, turn, text):
            return
        if turn.language and turn.language != call.language:
            self._invalidate(call)
            call.language = turn.language
            self._trace(call, "LANGUAGE_SWITCH", turn.language)
        if turn.intent in {"answer", "wait", "repeat"}:
            if turn.intent == "repeat":
                if call.phase == "review":
                    self._review(call)
                else:
                    previous = next((msg["text"] for msg in reversed(call.messages) if msg["role"] == "agent"), None)
                    if previous:
                        self._say(call, previous)
            else:
                self._invalidate(call)
                fallback = (call_question(text) or "purpose") if turn.intent == "answer" else "wait"
                self._converse(call, turn, fallback)
            return
        if call.phase == "identity":
            if turn.intent == "identity_yes":
                call.phase = "availability"
                self._trace(call, "IDENTITY_VERIFIED", call.retailer["id"])
                self._speak(call, "available")
            elif turn.intent == "switch":
                self._speak(call, "identity_retry", name=call.retailer["name"])
            elif call.identity_retries < 2:
                call.identity_retries += 1
                self._trace(call, "IDENTITY_RETRY", "Retailer identity was unclear.")
                self._speak(call, "identity_retry", name=call.retailer["name"])
            else:
                self.hangup(call, "identity_unconfirmed")
                self._speak(call, "identity_close")
            return
        if call.phase == "availability":
            starts_shopping = (
                turn.intent in INQUIRY_INTENTS | STOCK_LIST_INTENTS | {"recommend"}
                or turn._model and turn.intent == "edit"
                or turn.intent == "edit" and turn._source == "local" and bool(turn.lines)
            )
            if not starts_shopping and turn.intent != "available":
                if turn.intent == "switch":
                    self._speak(call, "available")
                elif not call.availability_retries:
                    call.availability_retries += 1
                    self._trace(call, "AVAILABILITY_RETRY", "Retailer availability was unclear.")
                    self._converse(call, turn, "availability_retry")
                else:
                    self.hangup(call, "availability_unconfirmed")
                    self._speak(call, "availability_close")
                return
            call.phase = "shop"
            self._trace(call, "AVAILABILITY_CONFIRMED", "Retailer agreed to talk now.")
            if not starts_shopping:
                self._speak(call, "open")
                return
        if (call.pending and call.pending["kind"] in SUGGESTION_KINDS
                and turn.intent in {"edit", "cart_summary", "switch"}):
            call.pending = None
        if turn.intent == "acknowledge":
            if call.pending:
                self._repair(call, turn, text)
            else:
                self._speak(call, "anything_else" if call.cart else "open")
        elif turn.intent == "confirm":
            offer = call.offer
            current_offer = (offer and offer["revision"] == call.revision and not call.pending
                             and not call.remaining_edits)
            if not current_offer or not offer["played"] or offer["id"] != completed_offer_id:
                self._trace(call, "CONFIRMATION_BLOCK", "No eligible completed read-back for this turn.")
                if current_offer and not offer["played"] and offer["id"] == playing_offer_id:
                    return
                if (current_offer and offer["played"] and completed_offer_id is None
                        and offer["expires_at"] > monotonic()):
                    self._speak(call, "confirm_again")
                else:
                    self._review(call)
                return
            if not is_order_confirmation(text, allow_order_done=True):
                self._trace(call, "CONFIRMATION_BLOCK", "The reply did not clearly authorize this order.")
                self._speak(call, "confirm_again")
                return
            try:
                record = self.store.confirm(call.id, call.retailer, offer, self.data.products)
            except RuleViolation as error:
                self._invalidate(call)
                self._trace(call, "CHECKOUT_REJECTED", str(error))
                if isinstance(error, (PriceChanged, QuoteExpired)):
                    self._review(call)
                else:
                    self._speak(call, "stock_changed")
                return
            call.status = "confirmed"
            call.order_id = record["external_order_ref"]
            self._trace(call, "ORDER_CAPTURED", call.order_id)
            self._speak(call, "confirmed", reference=call.order_id[-4:].upper())
        elif turn.intent == "review":
            self._review(call, finished=review_existing or finished_shopping(text) or politely_declines(text))
        elif turn.intent == "cart_summary":
            self._invalidate(call)
            self._cart_summary(call)
        elif turn.intent in STOCK_LIST_INTENTS:
            self._stock_overview(call, more=turn.intent == "stock_more")
        elif turn.intent in INQUIRY_INTENTS:
            self._product_question(call, turn, text)
        elif turn.intent == "offer_details" and call.pending and call.pending["kind"] in OFFER_KINDS:
            product = self.data.products[call.pending["sku"]]
            self._speak(call, "offered_item", item=f"{product['name']} {product['pack']}")
        elif turn.intent == "discount":
            self._invalidate(call)
            self._speak(call, "discount")
        elif turn.intent == "recommend":
            call.clarification_attempts = 0
            self._recommend(call)
        elif turn.intent == "shelf_stock":
            self._shelf_stock(call, text)
        elif turn.intent == "upsell":
            self._request_upsell(call, text)
        elif turn.intent == "accept_suggestion":
            self._accept_suggestion(call, text)
        elif turn.intent == "reject" or re.search(r"(?:skip item|इसे छोड़ो)", normalize(text)):
            self._invalidate(call)
            call.clarification_attempts = 0
            declined_suggestion = call.pending and call.pending["kind"] in SUGGESTION_KINDS
            declined_stock = call.pending and call.pending["kind"] in STOCK_OFFER_KINDS
            call.pending = None
            if declined_suggestion:
                self._trace(call, "SUGGESTION_DECLINED", "Existing cart retained.")
            if declined_stock:
                self._trace(call, "STOCK_OFFER_DECLINED", "The retailer kept the existing draft.")
            if call.remaining_edits:
                self._edit_cart(call, Turn(), text)
            else:
                self._speak(call, "anything_else" if declined_suggestion else "left")
        elif turn.intent == "switch":
            if call.pending:
                self._pending_question(call, turn)
            else:
                self._speak(call, "switch_continue" if call.cart or call.focus else "switch")
        elif turn.intent == "edit" and turn.lines:
            self._edit_cart(call, turn, text)
            if not call.pending and not call.remaining_edits:
                call.stock_scope = ()
        else:
            self._invalidate(call)
            self._repair(call, turn, text)

    def snapshot(self, call):
        with call.lock:
            self._expire_ring(call, monotonic())
            order = self.store.order(call.order_id) if call.order_id else None
            return {
                "id": call.id, "retailer": call.retailer, "status": call.status, "mode": call.mode,
                "phase": call.phase, "language": call.language, "revision": call.revision,
                "ring_seconds_remaining": max(0, ceil(call.ring_until - monotonic())) if call.ring_until is not None else None,
                "messages": list(call.messages), "trace": list(call.trace), "reply": call.active_reply,
                "lines": self._lines(call), "gaps": self._demand_gaps(call), "order": order,
                "offer": {key: call.offer[key] for key in ("generation", "played", "total")} if call.offer else None,
            }

    def _demand_gaps(self, call):
        gaps = self.store.gaps(call.id)
        for gap in gaps:
            original = self.data.products[gap["sku"]]
            substitute = self.data.products.get(gap["substitute_sku"])
            gap["product"] = f"{original['name']} {original['pack']}"
            gap["unfilled_original_units"] = gap["requested"] - (gap["selected_original"] or 0)
            gap["substitute_product"] = f"{substitute['name']} {substitute['pack']}" if substitute else None
        return gaps
