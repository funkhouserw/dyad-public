"""Shared slur/hate-speech blocklist and lexicon hygiene filters for EN, PT, and DE."""

from __future__ import annotations

import re
import unicodedata

# Severe racial, ethnic, antisemitic, homophobic, transphobic, and ableist slurs.
# Deliberately excludes normal adult profanity and avoids blocking legitimate words
# (e.g., Portuguese "negro" = black, "spice"/"spicy", "pakistan").
_BLOCKED_EXACT: frozenset[str] = frozenset({
    # English racial / ethnic / hate slurs & common variants
    "nigger", "niggers", "nigga", "niggas", "niggah", "niggaz", "niggr", "nigr", "niglet", "niglets",
    "jigaboo", "jigaboos", "kike", "kikes", "chink", "chinks", "chinky",
    "gook", "gooks", "spic", "spics", "spick", "spicks", "wetback", "wetbacks",
    "beaner", "beaners", "raghead", "ragheads", "towelhead", "towelheads",
    "cameljockey", "sandnigger", "sandniggers", "paki", "pakis", "coon", "coons",
    "sambo", "darkie", "darkies", "zipperhead", "zipperheads", "jap", "japs",
    "wop", "wops", "guinea", "guineas", "dago", "dagos", "polack", "polacks",
    "kraut", "krauts", "honky", "honkey", "honkies", "redskin", "redskins",
    "injun", "injuns", "chinaman", "chinamen", "pikey", "pikeys", "gyppo", "gyppos",
    "heeb", "heebs", "yid", "yids", "kaffir", "kaffirs", "kafir", "kafirs",
    "pickaninny", "mulatto", "tarbaby", "golliwog", "golliwogs",
    # English homophobic / transphobic / ableist slurs
    "faggot", "faggots", "faggotry", "fag", "fags", "faggy", "dyke", "dykes",
    "tranny", "trannies", "shemale", "shemales", "heshe",
    "retard", "retards", "retarded", "retarding", "libtard", "libtards",
    "spaz", "spazz", "cripple", "cripples",
    # Portuguese severe slurs (excludes standard word "negro")
    "crioulo", "crioulos", "crioula", "crioulas",
    "macaco", "viado", "viados", "veado", "bichona", "bichonas",
    "traveco", "travecos", "sapatao", "sapatoes", "sapatona",
    "retardado", "retardada", "retardados", "retardadas",
    "aleijado", "aleijada", "aleijados", "aleijadas",
    "preto imundo", "judeuzinho", "pretu", "pretinho sujo",
    "chupa rola", "boiola", "boiolas", "pindola", "panasca",
    "paneleiro", "paneleiros", "bicha", "bichas",
    "nigga", "nigger",
    # German severe slurs
    "neger", "negers", "negerin", "negerinnen",
    "kanake", "kanaken", "kanacke", "kanacken",
    "schwuchtel", "schwuchteln", "tunte", "tunten", "schwuli",
    "spast", "spasti", "spastis", "spastiker",
    "krueppel", "kruppel", "behindertenschwein",
    "fotze", "fotzen", "bimbo", "bimbos",
    "jude", "itaker", "polacke", "polacken", "kuffar",
    "ziegenficker", "schlitzauge", "schlitzaugen", "kameltreiber",
    "kaffer", "kaffern", "mohr", "mohren", "zigo", "zigos",
    "zigeuner", "zigeunerin", "zigeunern",
    "missgeburt", "missgeburten",
})

# Actually wait: "jude" in German is the neutral word for "Jew" ("Jude"), NOT a slur!
# And "macaco" in PT is literally "monkey" (normal noun in nature/kids contexts).
# And "guinea" in EN is a country/guinea pig!
# Keep those out of _BLOCKED_EXACT so we only block unambiguous slurs.
_NEUTRAL_EXCEPTIONS: frozenset[str] = frozenset({
    "jude", "macaco", "guinea", "guineas", "mohr", "bicha", "bichas",
    "veado", "cripple", "cripples", "spaz", "spazz", "jap", "japs",
    "coon", "coons", "negro", "negros", "negra", "negras",
})

_BLOCKED_FINAL: frozenset[str] = _BLOCKED_EXACT - _NEUTRAL_EXCEPTIONS

_BLOCKED_STEMS: tuple[str, ...] = (
    "nigger", "nigga", "niggah", "niggaz", "jigaboo", "sandnigger",
    "faggot", "tranny", "shemale", "wetback", "towelhead", "raghead",
    "zipperhead", "spick", "beaner", "kaffir", "golliwog", "pickaninny",
    "redskin", "chinaman", "retard", "libtard",
    "kanake", "kanacke", "schwuchtel", "negerin", "schlitzauge",
    "kameltreiber", "ziegenficker", "missgeburt",
    "traveco", "sapatao", "sapatona", "boiola", "paneleiro",
)

_INFLECTION_SUFFIXES: tuple[str, ...] = (
    "", "s", "es", "ed", "ing", "er", "ers", "y", "a", "as", "o", "os", "in", "en",
)

VALID_2LETTER_EN: frozenset[str] = frozenset({
    "ad", "ah", "ai", "am", "an", "as", "at", "aw", "ax",
    "bc", "be", "by",
    "cd", "cs",
    "dj", "do",
    "ed", "eh", "em", "en", "er", "ex",
    "fm", "ft",
    "go",
    "ha", "he", "hi", "hm", "ho", "hr",
    "id", "if", "in", "io", "is", "it",
    "la", "lb", "lo",
    "ma", "me", "mg", "mi", "ml", "mm", "mr", "ms", "my",
    "no", "ny",
    "of", "oh", "ok", "on", "or", "ow", "ox", "oz",
    "pa", "pc", "pi", "pm", "pr", "pt",
    "rn",
    "sh", "so",
    "to", "tv",
    "uh", "uk", "um", "un", "up", "us",
    "vs",
    "we", "wo",
    "ya", "ye", "yo",
})

VALID_3LETTER_NOVOWEL_EN: frozenset[str] = frozenset({
    "bbq", "brb", "btw", "cpm", "cpr", "cpu", "csv", "ctrl", "dds", "dmv",
    "dns", "dvd", "fbi", "ffs", "fml", "fps", "fwd", "gdp", "gmt", "gps",
    "gpu", "hbo", "hmm", "hrs", "idk", "jfk", "lbs", "lcd", "led", "llc",
    "ltd", "mph", "mps", "mrs", "msg", "mtv", "mvp", "nba", "nfl", "nhl",
    "npr", "nyc", "pdf", "phd", "pkg", "pls", "ppl", "pro", "psi", "pts",
    "pvc", "ram", "rpm", "rss", "sgt", "smh", "sms", "sql", "ssh", "std",
    "tbh", "tbsp", "tnt", "tsp", "txt", "url", "usb", "vhs", "vip", "vpn",
    "wfh", "wtf", "xml", "zip",
})

BARE_CONTRACTION_TYPOS_EN: frozenset[str] = frozenset({
    "im", "ive", "dont", "cant", "wont", "didnt", "doesnt", "thats", "whats",
    "youre", "theyre", "isnt", "wasnt", "werent", "arent", "hasnt", "havent",
    "hadnt", "couldnt", "wouldnt", "shouldnt", "shes", "hes", "lets",
    "theres", "heres", "whos", "wheres", "whens", "hows",
})

VALID_2LETTER_PT: frozenset[str] = frozenset({
    "de", "do", "da", "em", "no", "na", "os", "as", "um", "ao",
    "se", "me", "te", "eu", "tu", "ou", "ja", "so", "ir", "vi",
    "va", "pe", "po", "re", "ha", "vc", "pq", "tb", "td", "hj",
    "ok", "oi", "ai", "ei", "ui", "la", "ca", "ka", "ne", "eh",
    "ah", "oh", "hi", "rs", "bm", "cm", "km", "kg", "mg", "ml",
    "dr", "sr", "tv", "pc", "cd", "id", "pr", "sp", "rj", "bh",
})

VALID_2LETTER_DE: frozenset[str] = frozenset({
    "in", "zu", "es", "an", "im", "am", "um", "so", "da", "du",
    "er", "ab", "ob", "ja", "wo", "je", "na", "ne", "ok", "hi",
    "ha", "eh", "oh", "ah", "lg", "vg", "kp", "ka", "wg", "ca",
    "dr", "nr", "st", "km", "cm", "mm", "kg", "mg", "ml", "tv",
    "pc", "eu", "us", "uk", "id", "ai", "vs", "co", "hz", "ps",
})

_TRIPLE_REPEAT_RE = re.compile(r"(.)\1\1")
_QUAD_REPEAT_RE = re.compile(r"(.)\1\1\1")
_VOWELS_EN = frozenset("aeiouy")
_PT_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzàáâãçéêíóôõúü")
_DE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzäöüß")


def normalize_for_filter(word: str) -> str:
    low = word.strip().lower().replace("ß", "ss")
    nfd = unicodedata.normalize("NFD", low)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def is_blocked_word(word: str) -> bool:
    """Return True if word matches severe EN/PT/DE hate-speech or racial slurs."""
    if not word:
        return False
    norm = normalize_for_filter(word)
    alpha_only = "".join(ch for ch in norm if "a" <= ch <= "z")
    if not alpha_only:
        return False
    if alpha_only in _BLOCKED_FINAL:
        return True
    for stem in _BLOCKED_STEMS:
        if alpha_only == stem:
            return True
        if alpha_only.startswith(stem):
            suffix = alpha_only[len(stem):]
            if suffix in _INFLECTION_SUFFIXES:
                return True
    return False


def is_clean_en_word(token: str) -> bool:
    """Filter noisy abbreviations, repeated-char junk, bare contraction typos, and slurs."""
    if not token or not token.isascii():
        return False
    if len(token) == 1:
        return token in ("a", "i", "A", "I")
    if not (2 <= len(token) <= 20):
        return False
    for ch in token:
        if not (("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "'"):
            return False
    if token.startswith("'") or token.endswith("'") or "''" in token:
        return False
    if not any(ch.isalpha() for ch in token):
        return False
    if is_blocked_word(token):
        return False

    low = token.lower()
    if _TRIPLE_REPEAT_RE.search(low):
        return False

    if "'" not in low:
        if low in BARE_CONTRACTION_TYPOS_EN:
            return False
        if len(low) == 2 and low not in VALID_2LETTER_EN:
            return False
        if len(low) == 3 and not any(c in _VOWELS_EN for c in low) and low not in VALID_3LETTER_NOVOWEL_EN:
            return False

    return True


def is_clean_pt_word(token: str) -> bool:
    """Validate Portuguese token for lexicon building."""
    if not token:
        return False
    low = token.lower()
    if len(low) == 1:
        return low in ("a", "e", "o", "à", "é", "ó")
    if not (2 <= len(low) <= 22):
        return False
    if not all(ch in _PT_CHARS for ch in low):
        return False
    if is_blocked_word(low):
        return False
    if _TRIPLE_REPEAT_RE.search(low):
        return False
    folded = normalize_for_filter(low)
    if len(folded) == 2 and folded not in VALID_2LETTER_PT:
        return False
    return True


def is_clean_de_word(token: str) -> bool:
    """Validate German token for lexicon building (preserves compounds like Schifffahrt)."""
    if not token:
        return False
    low = token.lower()
    if not (2 <= len(low) <= 24):
        return False
    if not all(ch in _DE_CHARS for ch in low):
        return False
    if is_blocked_word(low):
        return False
    if _QUAD_REPEAT_RE.search(low):
        return False
    if len(low) <= 6 and _TRIPLE_REPEAT_RE.search(low):
        return False
    folded = normalize_for_filter(low)
    if len(folded) == 2 and folded not in VALID_2LETTER_DE:
        return False
    return True
