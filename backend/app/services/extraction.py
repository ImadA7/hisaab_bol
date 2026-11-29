import re
from datetime import date, timedelta
from app.schemas.transaction import ExtractionResult

# Conservative MVP parser. It creates a draft only; the user must confirm before saving.
UNITS = {
    "एक": 1, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60,
    "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4,
    "paanch": 5, "panch": 5, "cheh": 6, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "bees": 20, "tees": 30, "chalis": 40, "pachaas": 50,
    "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
}
HUNDRED_WORDS = {"सौ", "sau"}
THOUSAND_WORDS = {"हजार", "हज़ार", "hazaar", "hazar"}
CURRENCY = r"(?:रुपये|रुपया|रु\.?|रूपये|रूपया|rs\.?|rupees?|rupaye|rupya|₹)"


def _date_from_text(text: str) -> date:
    t = text.lower()
    today = date.today()
    if re.search(r"\b(parso|परसों)\b", t):
        return today - timedelta(days=2)
    if re.search(r"\b(kal|yesterday|कल)\b", t):
        return today - timedelta(days=1)
    return today


def _parse_number_words(phrase: str) -> int | None:
    total = 0
    current = 0
    tokens = phrase.lower().split()
    if not tokens:
        return None
    for token in tokens:
        if token in UNITS:
            current += UNITS[token]
        elif token in HUNDRED_WORDS:
            current = max(current, 1) * 100
        elif token in THOUSAND_WORDS:
            total += max(current, 1) * 1000
            current = 0
        else:
            return None
    value = total + current
    return value if value > 0 else None



def _amounts(text: str) -> list[int]:
    values: list[int] = []

    number_words = (
        "एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|दस|बीस|तीस|"
        "चालीस|पचास|साठ|सत्तर|अस्सी|नब्बे|सौ|हजार|हज़ार|"
        "ek|do|teen|char|chaar|paanch|panch|cheh|chhah|"
        "saat|aath|nau|das|bees|tees|chalis|pachaas|"
        "saath|sattar|assi|nabbe|sau|hazaar|hazar"
    )

    amount_token = (
        rf"(\d[\d,]*|(?:{number_words})"
        rf"(?:\s+(?:{number_words})){{0,3}})"
    )

    # Amount followed by an explicit currency word
    currency_pattern = re.compile(
        rf"{amount_token}\s*{CURRENCY}",
        re.I
    )

    # Amount followed by natural wage-related expressions
    wage_pattern = re.compile(
        rf"{amount_token}\s*(?:मिलेगा|मिलेंगे|मिलेगी|"
        rf"देगा|देंगे|दूँगा|दूंगा|मिले|"
        rf"milega|milenge|milegi|dega|denge|dunga)\b",
        re.I
    )

    for pattern in (currency_pattern, wage_pattern):
        for match in pattern.finditer(text):
            token = match.group(1).replace(",", "")

            if token.isdigit():
                value = int(token)
            else:
                value = _parse_number_words(token)

            if value and value not in values:
                values.append(value)

    return values


def _employer(text: str) -> str | None:
    patterns = [
        (r"([\w\u0900-\u097F ]{2,35}?)\s+(?:ji|जी)\s+(?:ke yahan|ke yahaan|ने|से|के यहाँ|के यहां|ne|se)", " Ji", " जी"),
        (r"([\w\u0900-\u097F ]{2,35}?)\s+(?:bhai|भाई)\s+(?:के यहाँ|के यहां|से|ने|se|ne)", " Bhai", " भाई"),
    ]
    for pattern, roman_suffix, hindi_suffix in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            name = match.group(1).strip(" ,.-")
            name = re.sub(r"^(aaj|kal|today|yesterday|आज|कल)\s+", "", name, flags=re.I).strip()
            if name:
                suffix = hindi_suffix if any("\u0900" <= c <= "\u097f" for c in name) else roman_suffix
                return (name if name.endswith(("जी", " Ji", "भाई", " Bhai")) else name + suffix).strip()
    return None


def extract_transaction(text: str) -> ExtractionResult:
    raw = text.strip()
    lower = raw.lower()

    employer = _employer(raw)
    amounts = _amounts(raw)

    # Recognise numeric and Hindi/Hinglish number words for hours.
    hour_number_words = "|".join(
        re.escape(word)
        for word in sorted(UNITS.keys(), key=len, reverse=True)
    )

    hours_match = re.search(
        rf"(\d+(?:\.\d+)?|{hour_number_words})\s*"
        rf"(?:ghante|ghanta|hours?|hrs?|घंटे|घंटा)",
        lower,
        re.I
    )

    if hours_match:
        hours_token = hours_match.group(1)

        if re.fullmatch(r"\d+(?:\.\d+)?", hours_token):
            hours = float(hours_token)
        else:
            parsed_hours = _parse_number_words(hours_token)
            hours = float(parsed_hours) if parsed_hours is not None else None
    else:
        hours = None

    advance = any(
        word in lower
        for word in ["advance", "peshgi", "एडवांस", "पेशगी"]
    )

    work = any(
        word in lower
        for word in [
            "kaam kiya", "kam kiya", "worked", "work kiya",
            "काम किया", "काम करा", "मजदूरी की",
            "milenge", "milna hai", "milne hain",
            "मिलेंगे", "मिलने हैं", "बकाया"
        ]
    )

    payment = any(
        word in lower
        for word in [
            "diye", "diya", "mila", "mili", "received",
            "paid", "de diye", "mil gaye", "liye", "liya",
            "दिए", "दिया", "मिले", "मिली", "मिला",
            "प्राप्त हुए"
        ]
    )

    kind = subtype = None

    if advance:
        kind, subtype = "payment", "advance"
    elif work:
        kind, subtype = "work", "wage"
    elif payment:
        kind, subtype = "payment", "payment"

    amount = amounts[0] if amounts else None
    questions = []

    if not employer:
        questions.append("Employer ka naam batayein.")

    if not kind:
        questions.append("Yeh kaam ki entry hai ya payment/advance?")

    if amount is None:
        questions.append("Rakam clear nahi hui. Kitne rupaye?")

    if kind == "work" and hours is None:
        questions.append("Kitne ghante kaam kiya? (Agar pata ho)")

    return ExtractionResult(
        employer=employer,
        date=_date_from_text(raw),
        hours_worked=hours,
        amount=amount,
        transaction_type=kind,
        transaction_subtype=subtype,
        description=raw,
        needs_clarification=questions
    )
