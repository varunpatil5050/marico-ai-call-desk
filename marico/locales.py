from typing import Literal, get_args


LocaleCode = Literal["en-IN", "hi-IN", "ta-IN", "mr-IN", "gu-IN", "te-IN", "kn-IN", "bn-IN"]

LANGUAGES: dict[str, LocaleCode] = {
    "Hindi": "hi-IN", "Tamil": "ta-IN", "English": "en-IN", "Marathi": "mr-IN",
    "Gujarati": "gu-IN", "Telugu": "te-IN", "Kannada": "kn-IN", "Bengali": "bn-IN",
}
VOICE_NAMES: dict[LocaleCode, str] = {
    "hi-IN": "kavya_hi_conversational", "en-IN": "simran_en_customer",
    "ta-IN": "gokul_ta_narration", "mr-IN": "ishita_mr_conversational",
    "gu-IN": "pooja_gu_customer", "te-IN": "kavitha_te_conversation",
    "kn-IN": "chaitra_kn_conversation", "bn-IN": "roopa_bn_conversational",
}
SUPPORTED_LOCALES = frozenset(get_args(LocaleCode))

REGIONAL_UNIT = {"gu-IN": "નંગ", "te-IN": "యూనిట్లు", "kn-IN": "ಘಟಕಗಳು", "bn-IN": "টি"}

LANGUAGE_NAMES = {
    "english": "en-IN", "hindi": "hi-IN", "tamil": "ta-IN", "marathi": "mr-IN",
    "gujarati": "gu-IN", "gujrati": "gu-IN", "telugu": "te-IN", "kannada": "kn-IN",
    "bengali": "bn-IN", "bangla": "bn-IN",
    "ગુજરાતી": "gu-IN", "తెలుగు": "te-IN", "ಕನ್ನಡ": "kn-IN", "বাংলা": "bn-IN",
}
