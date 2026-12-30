"""Compile wordlists + frequency ranks + folding + shorthand into lexicon_<lang>.trie.

Binary layout strictly follows core/include/trie_format.h.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import math
from pathlib import Path
import struct
import sys
import unicodedata
from typing import Iterable

from word_filter import is_blocked_word, is_clean_de_word, is_clean_en_word, is_clean_pt_word

KM_TRIE_MAGIC = 0x52544D4B  # "KMTR" little-endian
KM_TRIE_VERSION = 1
KM_TRIE_NO_WORD = -1
KM_TRIE_NO_HOMOGRAPH = 0xFFFFFFFF
KM_TRIE_KEY_ROOT = 255

KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC = 1 << 0
KM_WORD_FLAG_SHORTHAND = 1 << 1
KM_WORD_FLAG_CAPITALIZED = 1 << 2

_HEADER_STRUCT = struct.Struct("<8I")
_NODE_STRUCT = struct.Struct("<IHBBif")
_WORD_STRUCT = struct.Struct("<IHHfI")

assert _HEADER_STRUCT.size == 32
assert _NODE_STRUCT.size == 16
assert _WORD_STRUCT.size == 16

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_SEED_OUT = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_en.trie"
_SYSTEM_DICT = Path("/usr/share/dict/words")

# Ranked conversational English core words (rank 1 = most frequent).
# Deliberately includes everyday vocabulary, inflections, and test/hard words.
EMBEDDED_COMMON_EN: tuple[str, ...] = (
    "the", "be", "to", "of", "and", "a", "in", "that", "have", "I",
    "it", "for", "not", "on", "with", "he", "as", "you", "do", "at",
    "this", "but", "his", "by", "from", "they", "we", "say", "her", "she",
    "or", "an", "will", "my", "one", "all", "would", "there", "their", "what",
    "so", "up", "out", "if", "about", "who", "get", "which", "go", "me",
    "when", "make", "can", "like", "time", "no", "just", "him", "know", "take",
    "people", "into", "year", "your", "good", "some", "could", "them", "see", "other",
    "than", "then", "now", "look", "only", "come", "its", "over", "think", "also",
    "back", "after", "use", "two", "how", "our", "work", "first", "well", "way",
    "even", "new", "want", "because", "any", "these", "give", "day", "most", "us",
    "is", "are", "was", "were", "been", "has", "had", "did", "does", "doing",
    "going", "got", "made", "said", "going", "really", "right", "still", "much", "where",
    "here", "why", "need", "feel", "try", "leave", "call", "keep", "let", "begin",
    "seem", "help", "talk", "turn", "start", "might", "show", "hear", "play", "run",
    "move", "live", "believe", "hold", "bring", "happen", "write", "provide", "sit", "stand",
    "lose", "pay", "meet", "include", "continue", "set", "learn", "change", "lead", "understand",
    "watch", "follow", "stop", "create", "speak", "read", "allow", "add", "spend", "grow",
    "open", "walk", "win", "offer", "remember", "love", "consider", "appear", "buy", "wait",
    "serve", "die", "send", "expect", "build", "stay", "fall", "cut", "reach", "kill",
    "remain", "suggest", "raise", "pass", "sell", "require", "report", "decide", "pull", "break",
    "better", "best", "sure", "thing", "things", "something", "nothing", "everything", "anything", "someone",
    "everyone", "anyone", "tomorrow", "today", "tonight", "yesterday", "morning", "afternoon", "evening", "night",
    "weekend", "week", "month", "hours", "hour", "minute", "minutes", "second", "seconds", "around",
    "coffee", "lunch", "dinner", "breakfast", "water", "food", "home", "house", "room", "office",
    "school", "place", "city", "street", "road", "car", "train", "bus", "flight", "airport",
    "phone", "message", "text", "email", "call", "letter", "note", "book", "paper", "list",
    "plan", "idea", "problem", "question", "answer", "reason", "story", "news", "part", "side",
    "point", "case", "line", "end", "name", "word", "words", "number", "group", "family",
    "friend", "friends", "mom", "dad", "brother", "sister", "kids", "child", "children", "baby",
    "man", "woman", "guy", "girl", "person", "team", "company", "committee", "meeting", "party",
    "great", "nice", "fine", "okay", "ok", "cool", "awesome", "happy", "glad", "sorry",
    "tired", "sleepy", "hungry", "thirsty", "busy", "ready", "late", "early", "soon", "always",
    "never", "sometimes", "usually", "already", "yet", "almost", "enough", "maybe", "probably", "definitely",
    "actually", "literally", "seriously", "completely", "absolutely", "especially", "finally", "quickly", "slowly", "easily",
    "though", "through", "thought", "thoughtful", "height", "weight", "tight", "light", "bright", "might",
    "sight", "fight", "eight", "right", "buying", "trying", "flying", "crying", "dying", "lying",
    "getting", "running", "sitting", "looking", "feeling", "making", "taking", "coming", "working", "waiting",
    "calling", "checking", "sending", "reading", "writing", "eating", "drinking", "sleeping", "walking", "driving",
    "minimum", "maximum", "stewardess", "monopoly", "lollipop", "sweater", "opinion", "union", "million", "billion",
    "occurring", "occurred", "across", "address", "against", "agree", "ahead", "almost", "alone", "along",
    "already", "amazing", "another", "answer", "anymore", "anyway", "apartment", "apple", "area", "around",
    "arrive", "asked", "asking", "attention", "available", "avoid", "awake", "away", "awful", "backyard",
    "bad", "bag", "ball", "balloon", "bank", "bar", "base", "basic", "basically", "bathroom",
    "battery", "beach", "bear", "beautiful", "became", "become", "bed", "bedroom", "beer", "before",
    "behind", "beside", "between", "beyond", "big", "bike", "bill", "birthday", "bit", "black",
    "blue", "board", "boat", "body", "bookkeeper", "boring", "born", "boss", "both", "bother",
    "bottle", "bottom", "bought", "box", "boy", "bread", "bright", "broken", "brought", "brown",
    "bubble", "budget", "building", "bus", "business", "butter", "button", "cake", "calendar", "calm",
    "came", "camera", "camp", "cancel", "candy", "card", "care", "careful", "carefully", "carry",
    "cat", "catch", "caught", "cause", "center", "certain", "certainly", "chair", "chance", "cheap",
    "check", "cheese", "chicken", "choice", "choose", "chose", "church", "class", "clean", "clear",
    "clearly", "close", "closed", "closer", "clothes", "cloud", "club", "coat", "cold", "college",
    "color", "comfortable", "common", "compare", "complete", "computer", "concert", "confirm", "confused", "connect",
    "contact", "control", "cook", "cooking", "copy", "corner", "correct", "cost", "couch", "count",
    "country", "couple", "course", "cover", "crazy", "cream", "credit", "cross", "crowd", "cup",
    "current", "currently", "cute", "daily", "dance", "dark", "data", "date", "daughter", "dead",
    "deal", "dear", "decide", "decided", "deep", "delay", "delayed", "delete", "deliver", "delivered",
    "depend", "depends", "desert", "desk", "dessert", "detail", "details", "develop", "device", "different",
    "difficult", "direct", "directly", "dirty", "discuss", "dish", "doctor", "dog", "dollar", "dollars",
    "done", "door", "double", "doubt", "down", "download", "downstairs", "downtown", "dozen", "draft",
    "dream", "dress", "drink", "drive", "driver", "drop", "dropped", "dry", "due", "during",
    "each", "ear", "earth", "east", "easy", "eat", "edge", "edit", "effect", "effort",
    "egg", "eggs", "either", "else", "empty", "energy", "enjoy", "enjoyed", "enter", "entire",
    "equal", "error", "escape", "even", "event", "ever", "every", "everybody", "everyday", "everywhere",
    "exact", "exactly", "exam", "example", "excellent", "except", "excited", "exciting", "excuse", "exercise",
    "exist", "exit", "expensive", "experience", "explain", "extra", "eye", "eyes", "face", "fact",
    "fair", "fairly", "false", "famous", "fan", "fancy", "far", "farm", "fast", "fat",
    "fault", "favorite", "fear", "feature", "feed", "feedback", "feet", "fell", "felt", "few",
    "field", "figure", "file", "fill", "film", "final", "find", "finger", "finish", "finished",
    "fire", "fish", "fit", "five", "fix", "fixed", "floor", "flower", "fly", "focus",
    "folder", "foot", "football", "force", "forget", "forgot", "forgotten", "fork", "form", "forward",
    "found", "four", "free", "fresh", "friday", "fridge", "front", "fruit", "full", "fully",
    "fun", "funny", "future", "game", "garage", "garden", "gas", "gate", "gave", "general",
    "generally", "gentle", "gift", "glass", "glasses", "goal", "gold", "gone", "grab", "grade",
    "grass", "gray", "grease", "green", "grocery", "ground", "guess", "guest", "guide", "guilty",
    "guitar", "gym", "habit", "hair", "half", "hall", "hand", "handle", "hang", "hanging",
    "happened", "happens", "hard", "hardly", "hat", "hate", "head", "headache", "health", "healthy",
    "heard", "heart", "heat", "heavy", "hello", "helpful", "herself", "hey", "hi", "hide",
    "high", "higher", "highly", "hill", "himself", "history", "hit", "hobby", "holiday", "honest",
    "honestly", "hope", "hopefully", "hospital", "hot", "hotel", "huge", "human", "humor", "hundred",
    "hurry", "hurt", "hybrid", "ice", "ignore", "ill", "image", "imagine", "immediately", "important",
    "impossible", "improve", "inbox", "inch", "indeed", "indoor", "info", "information", "inside", "instead",
    "interest", "interested", "interesting", "internet", "interview", "invite", "invited", "island", "issue", "item",
    "jacket", "jam", "january", "jazz", "jeans", "jelly", "job", "join", "joined", "joint",
    "joke", "jokes", "journal", "journey", "joy", "judge", "juice", "july", "jump", "jumped",
    "june", "junior", "junk", "jury", "keep", "kept", "key", "keyboard", "keys", "kick",
    "kid", "kind", "king", "kitchen", "knee", "knew", "knife", "knock", "known", "label",
    "lack", "lady", "lake", "land", "language", "large", "last", "later", "latest", "laugh",
    "laughed", "laundry", "law", "lawyer", "lazy", "lead", "leader", "leaf", "least", "leather",
    "left", "leg", "lemon", "less", "lesson", "level", "library", "lie", "life", "lift",
    "likely", "limit", "link", "lion", "lip", "liquid", "listen", "listened", "little", "local",
    "location", "lock", "locked", "lonely", "long", "longer", "looked", "loose", "loss", "lost",
    "lot", "lots", "loud", "lovely", "low", "lower", "luck", "lucky", "machine", "mad",
    "magazine", "magic", "mail", "main", "mainly", "major", "majority", "mall", "manage", "manager",
    "many", "map", "march", "mark", "market", "married", "marry", "match", "material", "math",
    "matter", "matters", "may", "meal", "mean", "meaning", "means", "meant", "measure", "meat",
    "media", "medical", "medicine", "medium", "member", "members", "memory", "mention", "mentioned", "menu",
    "mess", "metal", "method", "middle", "milk", "mind", "mine", "mirror", "miss", "missed",
    "missing", "mistake", "mix", "mixed", "mobile", "mode", "model", "modern", "moment", "monday",
    "money", "monitor", "moon", "more", "mostly", "mother", "motion", "mountain", "mouse", "mouth",
    "movie", "movies", "music", "must", "myself", "myth", "narrow", "natural", "nature", "near",
    "nearby", "nearly", "necessary", "neck", "needed", "neighbor", "neither", "nervous", "net", "network",
    "newest", "next", "nice", "nobody", "noise", "noisy", "none", "noon", "normal", "normally",
    "north", "nose", "notebook", "notes", "notice", "noticed", "novel", "nowhere", "nurse", "object",
    "obvious", "obviously", "occasion", "odd", "off", "office", "often", "oil", "old", "older",
    "once", "online", "onto", "option", "options", "orange", "order", "ordered", "ordinary", "original",
    "others", "otherwise", "outside", "oven", "overall", "own", "owner", "pack", "package", "page",
    "paid", "pain", "paint", "pair", "pants", "park", "parking", "partner", "past", "pasta",
    "path", "patient", "pattern", "pause", "peace", "pen", "pencil", "pepper", "perfect", "perfectly",
    "perhaps", "period", "personal", "pet", "photo", "photos", "phrase", "physical", "piano", "pick",
    "picked", "picnic", "picture", "pictures", "piece", "pizza", "planned", "planning", "plant", "plastic",
    "plate", "platform", "played", "player", "please", "pleasure", "plenty", "plum", "plus", "pocket",
    "podcast", "poem", "pointed", "points", "police", "policy", "polite", "pool", "poor", "pop",
    "popular", "position", "positive", "possible", "possibly", "post", "posted", "pot", "potato", "pound",
    "power", "practice", "prefer", "prepare", "present", "press", "pressure", "pretty", "prevent", "previous",
    "price", "pride", "print", "printer", "private", "prize", "process", "produce", "product", "profile",
    "program", "project", "promise", "promised", "proof", "proper", "properly", "protect", "proud", "prove",
    "public", "publish", "purple", "purpose", "push", "pushed", "put", "putting", "puzzle", "quality",
    "quarter", "queen", "quick", "quiet", "quietly", "quite", "quiz", "quote", "race", "radio",
    "rain", "raining", "rainy", "ran", "random", "range", "rare", "rarely", "rate", "rather",
    "reach", "reached", "react", "ready", "real", "realize", "realized", "reason", "receive", "received",
    "recent", "recently", "recipe", "record", "recorded", "red", "reduce", "referred", "refresh", "regular",
    "relax", "relaxed", "release", "relief", "remote", "remove", "rent", "repair", "repeat", "replace",
    "reply", "replied", "request", "require", "research", "reserve", "reset", "respect", "respond", "response",
    "rest", "restaurant", "result", "results", "return", "returned", "review", "rhythm", "rice", "rich",
    "ride", "riding", "ring", "rise", "risk", "river", "rock", "role", "roll", "roof",
    "rough", "round", "route", "routine", "row", "ruin", "rule", "rules", "rush", "rushed",
    "sad", "safe", "safely", "safety", "said", "salad", "sale", "sales", "salt", "same",
    "sample", "sand", "sandwich", "sat", "saturday", "sauce", "save", "saved", "saving", "saw",
    "scale", "scared", "schedule", "science", "score", "screen", "search", "season", "seat", "secret",
    "section", "secure", "select", "self", "senior", "sense", "sent", "sentence", "separate", "series",
    "serious", "server", "service", "session", "seven", "several", "shade", "shadow", "shake", "shall",
    "shame", "shape", "share", "shared", "sharp", "sheet", "shelf", "shift", "shine", "ship",
    "shirt", "shock", "shoe", "shoes", "shop", "shopping", "short", "shorter", "shortly", "shot",
    "should", "shoulder", "shout", "showed", "shower", "shown", "shut", "shy", "sick", "sign",
    "signal", "signed", "silent", "silly", "silver", "similar", "simple", "simply", "since", "sing",
    "single", "sink", "size", "skill", "skills", "skin", "skip", "skipped", "sky", "sleep",
    "slice", "slide", "slight", "slightly", "slip", "slow", "small", "smaller", "smart", "smell",
    "smile", "smiled", "smoke", "smooth", "snack", "snow", "soap", "soccer", "social", "sock",
    "socks", "sofa", "soft", "software", "soil", "sold", "solid", "solution", "solve", "somebody",
    "somehow", "somewhere", "son", "song", "songs", "soon", "sooner", "sort", "sound", "sounds",
    "soup", "source", "south", "space", "spare", "speak", "speaker", "special", "specific", "speech",
    "speed", "spell", "spent", "spicy", "spin", "spirit", "split", "spoke", "spoon", "sport",
    "sports", "spot", "spread", "spring", "square", "staff", "stage", "stairs", "stamp", "standard",
    "star", "stare", "started", "starting", "state", "station", "status", "stayed", "steady", "steak",
    "steal", "steam", "steel", "step", "steps", "stick", "sticky", "stiff", "stock", "stomach",
    "stone", "stood", "stopped", "store", "storm", "straight", "strange", "stranger", "strategy", "stream",
    "strength", "stress", "stretch", "strict", "strike", "string", "strong", "strongly", "struck", "student",
    "students", "studio", "study", "studying", "stuff", "stupid", "style", "subject", "submit", "subway",
    "succeed", "success", "such", "sudden", "suddenly", "sugar", "suit", "summer", "sun", "sunday",
    "sunny", "sunset", "super", "supper", "support", "supposed", "surface", "surprise", "surprised", "suspect",
    "sweet", "swim", "swimming", "swing", "switch", "switched", "symbol", "system", "table", "tablet",
    "tackle", "taken", "taking", "talent", "talked", "talking", "tall", "tap", "tapped", "target",
    "task", "tasks", "taste", "tax", "tea", "teach", "teacher", "teaching", "tear", "tech",
    "teeth", "telling", "temper", "ten", "tennis", "term", "terms", "terrible", "test", "testing",
    "texted", "texting", "thank", "thanks", "theater", "theme", "themselves", "then", "theory", "thick",
    "thin", "third", "thirty", "though", "thousand", "thread", "three", "threw", "throat", "throw",
    "thumb", "thumbs", "thursday", "ticket", "tickets", "tidy", "tie", "tied", "till", "tiny",
    "tip", "tired", "title", "toast", "today", "toe", "together", "toilet", "told", "tomato",
    "tone", "tongue", "too", "took", "tool", "tools", "tooth", "top", "topic", "total",
    "totally", "touch", "touched", "tough", "tour", "toward", "towards", "towel", "tower", "town",
    "toy", "track", "trade", "traffic", "trail", "trained", "training", "transfer", "trash", "travel",
    "tray", "treat", "tree", "trees", "trend", "trial", "trick", "tried", "trip", "trouble",
    "truck", "true", "truly", "trust", "truth", "trying", "tuesday", "tune", "turkey", "turned",
    "turning", "tv", "twelve", "twenty", "twice", "twin", "type", "typed", "typing", "typical",
    "ugly", "umbrella", "uncle", "under", "unfair", "unhappy", "unique", "unit", "united", "university",
    "unknown", "unless", "unlike", "unlikely", "until", "unusual", "update", "updated", "upload", "upon",
    "upper", "upset", "upstairs", "urgent", "used", "useful", "user", "users", "using", "usual",
    "vacation", "valid", "valley", "value", "van", "variety", "various", "vast", "vegetable", "vehicle",
    "version", "very", "video", "videos", "view", "village", "visit", "visited", "visiting", "voice",
    "volume", "vote", "wait", "waited", "waiting", "wake", "waking", "walked", "walking", "wall",
    "wallet", "wander", "wanted", "wanting", "warm", "warn", "warned", "wash", "washed", "waste",
    "watched", "watching", "wave", "ways", "weak", "wear", "wearing", "weather", "website", "wedding",
    "wednesday", "weeks", "weird", "welcome", "went", "west", "wet", "whatever", "wheel", "whenever",
    "whereas", "wherever", "whether", "while", "whisper", "white", "whole", "whom", "whose", "wide",
    "widely", "wife", "wild", "willing", "wind", "window", "windows", "windy", "wine", "wing",
    "winter", "wipe", "wire", "wise", "wish", "wished", "within", "without", "woke", "wolves",
    "women", "won", "wonder", "wondered", "wonderful", "wood", "wooden", "wore", "worked", "worker",
    "world", "worried", "worry", "worse", "worst", "worth", "would", "wrap", "wrapped", "write",
    "writer", "writing", "written", "wrong", "wrote", "yard", "yeah", "year", "years", "yellow",
    "yes", "young", "younger", "yourself", "youth", "zero", "zone", "zoom", "zip", "zebra",
    "jazz", "quiz", "joking", "enjoy", "just", "jacket", "exact", "extra", "relax", "oxygen",
    "queen", "quiet", "quick", "quite", "quote", "value", "visit", "video", "voice", "evening",
)

# High-frequency English contractions (canonical surface forms)
EMBEDDED_CONTRACTIONS_EN: tuple[tuple[str, int], ...] = (
    ("I'm", 22),
    ("don't", 28),
    ("it's", 34),
    ("that's", 58),
    ("can't", 65),
    ("I'll", 72),
    ("you're", 78),
    ("we'll", 85),
    ("we're", 90),
    ("I've", 96),
    ("didn't", 104),
    ("won't", 112),
    ("I'd", 118),
    ("they're", 125),
    ("there's", 132),
    ("isn't", 140),
    ("what's", 148),
    ("let's", 155),
    ("wasn't", 165),
    ("you'll", 172),
    ("you've", 180),
    ("doesn't", 188),
    ("couldn't", 196),
    ("wouldn't", 205),
    ("shouldn't", 215),
    ("he's", 220),
    ("she's", 225),
    ("we've", 235),
    ("they'll", 245),
    ("they've", 255),
    ("haven't", 265),
    ("hasn't", 275),
    ("hadn't", 290),
    ("aren't", 300),
    ("weren't", 310),
    ("here's", 320),
    ("who's", 340),
    ("where's", 355),
    ("when's", 380),
    ("how's", 390),
    ("you'd", 410),
    ("we'd", 430),
    ("they'd", 450),
    ("y'all", 520),
    ("ain't", 580),
    ("ma'am", 950),
    ("o'clock", 1100),
)

# Personal / bilingual informal shorthand split by language
EMBEDDED_SHORTHAND_EN: tuple[str, ...] = (
    "btw", "idk", "tbh", "rn", "bc", "gonna", "wanna",
)
EMBEDDED_SHORTHAND_PT: tuple[str, ...] = (
    "vc", "vcs", "pq", "tb", "tbm", "td", "blz", "pfv", "hj", "obg",
    "vlw", "qdo", "cmg", "ctg", "fds", "abs", "bjs", "msg", "tmj", "flw", "né",
)
EMBEDDED_SHORTHAND_DE: tuple[str, ...] = (
    "vlt", "vllt", "eig", "bzw", "lg", "vg", "mfg", "kp", "ka", "nix",
    "ne", "wg", "ggf", "usw", "ca",
)
# Kept for backwards compatibility with callers expecting EMBEDDED_SHORTHAND.
EMBEDDED_SHORTHAND: tuple[str, ...] = EMBEDDED_SHORTHAND_EN

# Common everyday words / names guaranteed present in English trie.
EMBEDDED_NAMES_AND_EXTRAS_EN: tuple[tuple[str, int], ...] = (
    ("Sam", 1800),
    ("Alex", 1600),
    ("Ana", 3000),
    ("Lukas", 4500),
    ("Ilse", 8000),
    ("podcast", 2400),
    ("commute", 4200),
    ("autocorrecting", 18000),
    ("repainting", 16000),
    ("stewardess", 12000),
)

# High-frequency Portuguese words with diacritics guaranteed present.
EMBEDDED_CORE_PT: tuple[tuple[str, int], ...] = (
    ("não", 15), ("você", 35), ("vocês", 95), ("está", 42), ("são", 38),
    ("também", 55), ("já", 48), ("só", 52), ("até", 60), ("amanhã", 420),
    ("coração", 500), ("ação", 320), ("informação", 450), ("opção", 620),
    ("então", 85), ("faço", 650), ("café", 480), ("pão", 820), ("mão", 410),
    ("irmão", 520), ("irmã", 780), ("mãe", 210), ("é", 12), ("à", 22),
    ("às", 90), ("há", 110), ("pé", 610), ("nós", 130), ("além", 220),
    ("após", 240), ("estão", 145), ("têm", 180), ("país", 230), ("dúvida", 680),
    ("difícil", 440), ("fácil", 470), ("rápido", 540), ("horário", 760),
    ("obrigado", 340), ("obrigada", 460), ("olá", 510), ("porém", 410),
    ("através", 380), ("próximo", 400), ("último", 360), ("número", 290),
    ("possível", 330), ("saúde", 390), ("reunião", 580), ("atenção", 490),
    ("situação", 370), ("questão", 350), ("solução", 510), ("decisão", 530),
    ("três", 190), ("mês", 260), ("vê", 640), ("pôr", 680), ("aliás", 590),
    ("ninguém", 270), ("alguém", 250), ("você", 35),
)

# Common capitalized German nouns, weekdays, months, cities, and countries.
EMBEDDED_CAPS_DE: tuple[str, ...] = (
    "Haus", "Zeit", "Jahr", "Tag", "Welt", "Mann", "Frau", "Kind", "Leben", "Hand",
    "Stadt", "Land", "Wasser", "Arbeit", "Geld", "Auto", "Weg", "Kopf", "Buch", "Wort",
    "Freund", "Freundin", "Familie", "Mutter", "Vater", "Bruder", "Schwester", "Eltern",
    "Morgen", "Abend", "Nacht", "Mittag", "Nachmittag", "Woche", "Monat", "Stunde",
    "Minute", "Sekunde", "Termin", "Treffen", "Kaffee", "Tee", "Brot", "Essen", "Küche",
    "Zimmer", "Wohnung", "Schule", "Uni", "Büro", "Firma", "Team", "Chef", "Projekt",
    "Frage", "Antwort", "Idee", "Plan", "Problem", "Lösung", "Grund", "Sache", "Ding",
    "Teil", "Platz", "Ort", "Straße", "Bahnhof", "Zug", "Bus", "Flug", "Flughafen",
    "Handy", "Telefon", "Nachricht", "Mail", "Nummer", "Adresse", "Bild", "Foto", "Musik",
    "Film", "Spiel", "Sport", "Wetter", "Sonne", "Regen", "Schnee", "Sommer", "Winter",
    "Frühling", "Herbst", "Gesundheit", "Krankenhaus", "Arzt", "Apotheke", "Urlaub",
    "Reise", "Hotel", "Restaurant", "Tisch", "Stuhl", "Tür", "Fenster", "Schlüssel",
    "Tasche", "Geldbeutel", "Karte", "Rechnung", "Preis", "Laden", "Markt", "Geschäft",
    "Kunde", "Person", "Leute", "Mensch", "Name", "Sprache", "Satz", "Text", "Seite",
    "Liste", "Termin", "Kalender", "Wochenende", "Feiertag", "Geburtstag", "Geschenk",
    "Liebe", "Freude", "Angst", "Ruhe", "Hilfe", "Glück", "Pech", "Spaß", "Lust",
    "Sinn", "Recht", "Pflicht", "Erfolg", "Fehler", "Versuch", "Anfang", "Ende", "Mitte",
    "Oben", "Unten", "Links", "Rechts", "Norden", "Süden", "Osten", "Westen", "Welt",
    "Tür", "Stück", "Fall", "Beispiel", "Unterschied", "Möglichkeit", "Nachricht",
    "Entscheidung", "Meinung", "Erfahrung", "Erinnerung", "Gefühl", "Gedanke", "Traum",
    "Wunsch", "Ziel", "Chance", "Risiko", "Sicherheit", "Freiheit", "Ordnung", "System",
    "Programm", "App", "Tastatur", "Bildschirm", "Batterie", "Akku", "Kabel", "Stecker",
    "Internet", "Netzwerk", "Passwort", "Konto", "Einkauf", "Küche", "Bad", "Bett", "Sofa",
    "Kleidung", "Schuhe", "Jacke", "Hose", "Hemd", "Brille", "Uhr", "Ring", "Hund", "Katze",
    "Vogel", "Fisch", "Baum", "Blume", "Garten", "Park", "Wald", "Berg", "Meer", "See",
    "Fluss", "Insel", "Strand", "Himmel", "Mond", "Stern", "Luft", "Feuer", "Erde", "Stein",
    "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag",
    "Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
    "September", "Oktober", "November", "Dezember",
    "Deutschland", "Österreich", "Schweiz", "Berlin", "München", "Hamburg", "Köln",
    "Frankfurt", "Wien", "Zürich", "Brasilien", "Portugal", "Lissabon", "Deutsch",
    "Englisch", "Portugiesisch", "Ich", "Sie", "Ihr",
)


def _strip_combining(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def fold_surface_to_keys(surface: str, lang: str = "en") -> list[tuple[str, int]]:
    """Map an NFC UTF-8 surface word to one or more 26-key [a-z] trie keys and flags."""
    surface_nfc = unicodedata.normalize("NFC", surface.strip())
    if not surface_nfc:
        return []

    base_flags = 0
    if any(ch.isupper() for ch in surface_nfc):
        base_flags |= KM_WORD_FLAG_CAPITALIZED

    lower = surface_nfc.lower()
    variants: list[str] = []

    # Primary single-letter / standard folding
    primary = lower.replace("ß", "ss")
    primary = _strip_combining(primary)
    primary = "".join(ch for ch in primary if "a" <= ch <= "z")
    if primary:
        variants.append(primary)

    # German supports both single-letter umlaut/ß folding and digraph folding
    if lang == "de" or any(ch in lower for ch in ("ä", "ö", "ü", "ß")):
        digraph = (
            lower.replace("ä", "ae")
            .replace("ö", "oe")
            .replace("ü", "ue")
            .replace("ß", "ss")
        )
        digraph = _strip_combining(digraph)
        digraph = "".join(ch for ch in digraph if "a" <= ch <= "z")
        if digraph and digraph not in variants:
            variants.append(digraph)

        if "ß" in lower:
            single_s = _strip_combining(lower.replace("ß", "s"))
            single_s = "".join(ch for ch in single_s if "a" <= ch <= "z")
            if single_s and single_s not in variants:
                variants.append(single_s)

        if any(ch in lower for ch in ("ä", "ö", "ü")):
            single_u = _strip_combining(lower.replace("ß", "ss"))
            single_u = "".join(ch for ch in single_u if "a" <= ch <= "z")
            if single_u and single_u not in variants:
                variants.append(single_u)

    results: list[tuple[str, int]] = []
    for key in variants:
        if not (key.isascii() and key.isalpha() and key.islower()):
            continue
        flags = base_flags
        if key != lower:
            flags |= KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC
        results.append((key, flags))
    return results


def zipf_log_prob(rank: int, total_mass: float = 12.5, alpha: float = 1.05) -> float:
    """Compute realistic natural-log Zipf unigram probability from 1-based frequency rank."""
    r = max(1, rank)
    return -math.log(total_mass) - alpha * math.log(r + 2.7)


@dataclass
class _BuildNode:
    key_id: int
    children: dict[int, _BuildNode] = field(default_factory=dict)
    words: list[tuple[str, int, float]] = field(default_factory=list)  # (surface_nfc, flags, logp)
    node_idx: int = -1
    first_child_idx: int = 0
    child_count: int = 0
    head_word_id: int = KM_TRIE_NO_WORD
    max_subtree_unigram_logp: float = -1e9


def compile_trie_bytes(
    entries: Iterable[tuple[str, float, int]],
    lang: str = "en",
) -> bytes:
    """Compile (surface, unigram_logp, extra_flags) entries into KMTR v1 binary bytes."""
    # Deduplicate (folded_key, surface_nfc) keeping max logp and OR'd flags
    dedup: dict[tuple[str, str], list] = {}
    for surface, logp, extra_flags in entries:
        surface_nfc = unicodedata.normalize("NFC", surface.strip())
        if not surface_nfc:
            continue
        for key, fold_flags in fold_surface_to_keys(surface_nfc, lang=lang):
            pair = (key, surface_nfc)
            flags = fold_flags | extra_flags
            prev = dedup.get(pair)
            if prev is None:
                dedup[pair] = [logp, flags]
            else:
                if logp > prev[0]:
                    prev[0] = logp
                prev[1] |= flags

    root = _BuildNode(key_id=KM_TRIE_KEY_ROOT)
    for (key, surface_nfc), (logp, flags) in dedup.items():
        cur = root
        for ch in key:
            kid = ord(ch) - ord("a")
            nxt = cur.children.get(kid)
            if nxt is None:
                nxt = _BuildNode(key_id=kid)
                cur.children[kid] = nxt
            cur = nxt
        cur.words.append((surface_nfc, flags, float(logp)))

    # BFS layout so root is index 0 and every node's children are contiguous & sorted by key_id
    bfs_nodes: list[_BuildNode] = [root]
    root.node_idx = 0
    q_idx = 0
    while q_idx < len(bfs_nodes):
        node = bfs_nodes[q_idx]
        q_idx += 1
        if node.children:
            sorted_kids = [node.children[k] for k in sorted(node.children.keys())]
            node.first_child_idx = len(bfs_nodes)
            node.child_count = len(sorted_kids)
            for child in sorted_kids:
                child.node_idx = len(bfs_nodes)
                bfs_nodes.append(child)
        else:
            node.first_child_idx = 0
            node.child_count = 0

    # Build KmWordEntry table and UTF-8 surface blob
    word_entries_raw: list[tuple[int, int, int, float, int]] = []
    surface_chunks: list[bytes] = []
    surface_offset = 0

    for node in bfs_nodes:
        if not node.words:
            node.head_word_id = KM_TRIE_NO_WORD
            continue
        # Sort homographs highest unigram_logp first, deterministic tiebreak
        node.words.sort(key=lambda item: (-item[2], item[0]))
        head_id = len(word_entries_raw)
        node.head_word_id = head_id
        for idx, (surface_nfc, flags, logp) in enumerate(node.words):
            raw_utf8 = surface_nfc.encode("utf-8")
            if len(raw_utf8) > 0xFFFF:
                raise ValueError(f"Surface string too long: {surface_nfc!r}")
            word_id = len(word_entries_raw)
            next_id = word_id + 1 if idx + 1 < len(node.words) else KM_TRIE_NO_HOMOGRAPH
            word_entries_raw.append(
                (surface_offset, len(raw_utf8), flags & 0xFFFF, float(logp), next_id)
            )
            surface_chunks.append(raw_utf8)
            surface_offset += len(raw_utf8)

    # Bottom-up max_subtree_unigram_logp (reverse BFS order guarantees children > parent)
    for node in reversed(bfs_nodes):
        best = -1e9
        for _, _, logp in node.words:
            if logp > best:
                best = logp
        if node.child_count > 0:
            start = node.first_child_idx
            for c_idx in range(start, start + node.child_count):
                c_max = bfs_nodes[c_idx].max_subtree_unigram_logp
                if c_max > best:
                    best = c_max
        node.max_subtree_unigram_logp = float(best)

    surface_blob = b"".join(surface_chunks)
    header_bytes = _HEADER_STRUCT.pack(
        KM_TRIE_MAGIC,
        KM_TRIE_VERSION,
        len(bfs_nodes),
        len(word_entries_raw),
        len(surface_blob),
        0,
        0,
        0,
    )

    node_bytes = bytearray(len(bfs_nodes) * _NODE_STRUCT.size)
    for i, node in enumerate(bfs_nodes):
        _NODE_STRUCT.pack_into(
            node_bytes,
            i * _NODE_STRUCT.size,
            node.first_child_idx,
            node.child_count,
            node.key_id,
            0,
            node.head_word_id,
            node.max_subtree_unigram_logp,
        )

    word_bytes = bytearray(len(word_entries_raw) * _WORD_STRUCT.size)
    for i, (off, length, flags, logp, nxt) in enumerate(word_entries_raw):
        _WORD_STRUCT.pack_into(word_bytes, i * _WORD_STRUCT.size, off, length, flags, logp, nxt)

    return header_bytes + bytes(node_bytes) + bytes(word_bytes) + surface_blob


@dataclass(frozen=True)
class ParsedNode:
    first_child_idx: int
    child_count: int
    key_id: int
    flags: int
    word_id: int
    max_subtree_unigram_logp: float


@dataclass(frozen=True)
class ParsedWord:
    surface: str
    flags: int
    unigram_logp: float
    next_homograph_word_id: int


@dataclass(frozen=True)
class ParsedTrie:
    num_nodes: int
    num_words: int
    surface_bytes: int
    nodes: list[ParsedNode]
    words: list[ParsedWord]


def read_and_validate_trie(path: str | Path) -> ParsedTrie:
    """Parse a compiled .trie binary and verify all format & tree invariants."""
    data = Path(path).read_bytes()
    if len(data) < _HEADER_STRUCT.size:
        raise ValueError(f"Trie file too small: {len(data)} bytes")

    magic, version, num_nodes, num_words, surface_bytes, r0, r1, r2 = _HEADER_STRUCT.unpack_from(data, 0)
    if magic != KM_TRIE_MAGIC:
        raise ValueError(f"Bad magic: 0x{magic:08x} != 0x{KM_TRIE_MAGIC:08x}")
    if version != KM_TRIE_VERSION:
        raise ValueError(f"Unsupported version: {version}")
    expected_len = (
        _HEADER_STRUCT.size
        + num_nodes * _NODE_STRUCT.size
        + num_words * _WORD_STRUCT.size
        + surface_bytes
    )
    if len(data) != expected_len:
        raise ValueError(f"File size mismatch: got {len(data)}, expected {expected_len}")
    if num_nodes == 0:
        raise ValueError("Trie has zero nodes")

    nodes_off = _HEADER_STRUCT.size
    words_off = nodes_off + num_nodes * _NODE_STRUCT.size
    blob_off = words_off + num_words * _WORD_STRUCT.size
    blob = data[blob_off:]

    nodes: list[ParsedNode] = []
    for i in range(num_nodes):
        fc, cc, kid, flg, wid, max_lp = _NODE_STRUCT.unpack_from(data, nodes_off + i * _NODE_STRUCT.size)
        nodes.append(ParsedNode(fc, cc, kid, flg, wid, max_lp))

    words: list[ParsedWord] = []
    for i in range(num_words):
        s_off, s_len, flg, lp, nxt = _WORD_STRUCT.unpack_from(data, words_off + i * _WORD_STRUCT.size)
        if s_off + s_len > surface_bytes:
            raise ValueError(f"Word {i} surface out of bounds: {s_off}+{s_len} > {surface_bytes}")
        raw = blob[s_off : s_off + s_len]
        surface = raw.decode("utf-8", errors="strict")
        if unicodedata.normalize("NFC", surface) != surface:
            raise ValueError(f"Word {i} surface not NFC: {surface!r}")
        words.append(ParsedWord(surface, flg, lp, nxt))

    # Validate tree structure
    if nodes[0].key_id != KM_TRIE_KEY_ROOT:
        raise ValueError(f"Root node key_id={nodes[0].key_id}, expected {KM_TRIE_KEY_ROOT}")

    for idx, node in enumerate(nodes):
        if idx > 0 and not (0 <= node.key_id <= 25):
            raise ValueError(f"Node {idx} invalid key_id={node.key_id}")
        if node.child_count > 0:
            if node.first_child_idx + node.child_count > num_nodes:
                raise ValueError(f"Node {idx} children out of bounds")
            prev_kid = -1
            for c_idx in range(node.first_child_idx, node.first_child_idx + node.child_count):
                kid = nodes[c_idx].key_id
                if kid <= prev_kid:
                    raise ValueError(f"Node {idx} children not strictly sorted: {prev_kid} -> {kid}")
                prev_kid = kid
        if node.word_id != KM_TRIE_NO_WORD:
            if not (0 <= node.word_id < num_words):
                raise ValueError(f"Node {idx} word_id={node.word_id} out of range")
            seen: set[int] = set()
            cur_wid = node.word_id
            while cur_wid != KM_TRIE_NO_HOMOGRAPH:
                if cur_wid in seen or not (0 <= cur_wid < num_words):
                    raise ValueError(f"Node {idx} invalid homograph chain at {cur_wid}")
                seen.add(cur_wid)
                cur_wid = words[cur_wid].next_homograph_word_id

    # Verify max_subtree_unigram_logp bottom-up via explicit recursion
    sys_limit = sys.getrecursionlimit()
    if sys_limit < 2000:
        sys.setrecursionlimit(2000)

    def _check_subtree(idx: int) -> float:
        node = nodes[idx]
        best = -1e9
        wid = node.word_id
        while wid != KM_TRIE_NO_WORD and wid != KM_TRIE_NO_HOMOGRAPH:
            best = max(best, words[wid].unigram_logp)
            wid = words[wid].next_homograph_word_id
        for c_idx in range(node.first_child_idx, node.first_child_idx + node.child_count):
            best = max(best, _check_subtree(c_idx))
        if abs(node.max_subtree_unigram_logp - best) > 1e-4:
            raise ValueError(
                f"Node {idx} max_subtree_unigram_logp={node.max_subtree_unigram_logp} != {best}"
            )
        return best

    _check_subtree(0)
    return ParsedTrie(num_nodes, num_words, surface_bytes, nodes, words)


def lookup_trie(parsed: ParsedTrie, key: str) -> list[ParsedWord]:
    """Lookup folded ASCII [a-z] key in a parsed trie, returning full homograph chain."""
    cur = parsed.nodes[0]
    for ch in key:
        if not ("a" <= ch <= "z"):
            return []
        target = ord(ch) - ord("a")
        lo = cur.first_child_idx
        hi = cur.first_child_idx + cur.child_count - 1
        found = None
        while lo <= hi:
            mid = (lo + hi) // 2
            mk = parsed.nodes[mid].key_id
            if mk == target:
                found = parsed.nodes[mid]
                break
            if mk < target:
                lo = mid + 1
            else:
                hi = mid - 1
        if found is None:
            return []
        cur = found

    out: list[ParsedWord] = []
    wid = cur.word_id
    while wid != KM_TRIE_NO_WORD and wid != KM_TRIE_NO_HOMOGRAPH:
        w = parsed.words[wid]
        out.append(w)
        wid = w.next_homograph_word_id
    return out


def _is_clean_en_token(token: str) -> bool:
    return is_clean_en_word(token)


def build_seed_en_entries(
    dict_path: Path = _SYSTEM_DICT,
    shorthand_path: Path | None = None,
    max_dict_len: int = 8,
    top_n: int = 45000,
    allow_small_fallback: bool = False,
) -> list[tuple[str, float, int]]:
    """Build seed English entries using wordfreq real probabilities.

    Refuses to silently overwrite a 44k trie with the tiny 1.8k fallback unless
    allow_small_fallback=True is explicitly specified.
    """
    _ = (dict_path, max_dict_len)
    entries: list[tuple[str, float, int]] = []
    seen_lower: set[str] = set()

    # Canonical capitalization overrides for pronoun/contractions that wordfreq emits lowercase.
    canonical_case = {
        "i": "I",
        "i'm": "I'm",
        "i'll": "I'll",
        "i've": "I've",
        "i'd": "I'd",
        "monday": "Monday",
        "tuesday": "Tuesday",
        "wednesday": "Wednesday",
        "thursday": "Thursday",
        "friday": "Friday",
        "saturday": "Saturday",
        "sunday": "Sunday",
        "january": "January",
        "february": "February",
        "march": "March",
        "april": "April",
        "june": "June",
        "july": "July",
        "august": "August",
        "september": "September",
        "october": "October",
        "november": "November",
        "december": "December",
        "english": "English",
        "portuguese": "Portuguese",
        "german": "German",
        "google": "Google",
        "android": "Android",
        "pixel": "Pixel",
        "iphone": "iPhone",
    }

    # Contractions that should stay strictly above bare folded non-contraction forms.
    preferred_contractions = {
        "she's", "he's", "let's", "don't", "can't", "won't",
        "didn't", "doesn't", "that's", "what's", "I'm", "you're",
        "they're", "we'll", "I'll", "I've", "I'd", "isn't", "wasn't",
        "weren't", "aren't", "hasn't", "haven't", "hadn't",
        "couldn't", "wouldn't", "shouldn't", "there's", "here's",
        "who's", "where's", "when's", "how's",
    }

    wf = None
    try:
        import wordfreq as _wf  # type: ignore
        wf = _wf
    except ImportError:
        if not allow_small_fallback:
            raise RuntimeError(
                "wordfreq is not installed in this Python interpreter. "
                "Run with .venv_assets/bin/python or pass --allow-small-fallback."
            )
        wf = None

    def _wf_logp(surface: str, fallback_logp: float) -> float:
        if wf is None:
            return fallback_logp
        freq = float(wf.word_frequency(surface.lower(), "en"))
        if freq <= 0.0:
            return fallback_logp
        return math.log(max(freq, 1e-9))

    if wf is not None:
        raw_words = wf.top_n_list("en", top_n)
        for w in raw_words:
            if not _is_clean_en_token(w):
                continue
            surface = canonical_case.get(w.lower(), w)
            freq = float(wf.word_frequency(w, "en"))
            logp = math.log(max(freq, 1e-9))
            flags = KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC if "'" in surface else 0
            entries.append((surface, logp, flags))
            seen_lower.add(surface.lower())

        # Guarantee embedded conversational core words are present on the exact same log(freq) scale.
        for idx, word in enumerate(EMBEDDED_COMMON_EN, start=1):
            wl = word.lower()
            if wl in seen_lower or is_blocked_word(word):
                continue
            entries.append((word, _wf_logp(word, zipf_log_prob(idx)), 0))
            seen_lower.add(wl)

        # Guarantee curated names and everyday words missing from top_n / web corpora.
        for word, rank in EMBEDDED_NAMES_AND_EXTRAS_EN:
            wl = word.lower()
            if is_blocked_word(word):
                continue
            if wl in seen_lower:
                # Preserve capitalization override for names like Sam/Alex/Ana/Lukas/Ilse.
                if word[0].isupper():
                    lp = _wf_logp(word, zipf_log_prob(rank))
                    entries.append((word, lp, KM_WORD_FLAG_CAPITALIZED))
                continue
            lp = _wf_logp(word, zipf_log_prob(rank))
            entries.append((word, lp, KM_WORD_FLAG_CAPITALIZED if word[0].isupper() else 0))
            seen_lower.add(wl)

        # Guarantee common contractions are present and rank cleanly above bare typos.
        bare_by_folded: dict[str, float] = {}
        for surface, logp, _ in entries:
            if "'" not in surface:
                key = surface.lower()
                if key not in bare_by_folded or logp > bare_by_folded[key]:
                    bare_by_folded[key] = logp

        for surface, rank in EMBEDDED_CONTRACTIONS_EN:
            folded = surface.lower().replace("'", "")
            base_lp = _wf_logp(surface, zipf_log_prob(rank))
            if surface in preferred_contractions and folded in bare_by_folded:
                # Ensure contractions like she's/let's beat bare typo/rare forms like shes/lets.
                # Avoid overriding common distinct words like "its", "well", "were".
                if folded not in ("its", "well", "were", "wed", "hell", "shell", "id"):
                    base_lp = max(base_lp, bare_by_folded[folded] + 0.35)
            entries.append((surface, base_lp, KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC))
            seen_lower.add(surface.lower())
    else:
        # Clean offline fallback: embedded conversational core + contractions + shorthand only.
        for idx, word in enumerate(EMBEDDED_COMMON_EN, start=1):
            if is_blocked_word(word):
                continue
            entries.append((word, zipf_log_prob(idx), 0))
            seen_lower.add(word.lower())

        for word, rank in EMBEDDED_NAMES_AND_EXTRAS_EN:
            if is_blocked_word(word):
                continue
            entries.append((word, zipf_log_prob(rank), KM_WORD_FLAG_CAPITALIZED if word[0].isupper() else 0))
            seen_lower.add(word.lower())

        for surface, rank in EMBEDDED_CONTRACTIONS_EN:
            entries.append((surface, zipf_log_prob(rank), KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC))
            seen_lower.add(surface.lower())

    shorthand_tokens = list(EMBEDDED_SHORTHAND_EN)
    if shorthand_path and shorthand_path.exists():
        for line in shorthand_path.read_text(encoding="utf-8").splitlines():
            tok = line.strip()
            if tok and not tok.startswith("#") and not is_blocked_word(tok):
                shorthand_tokens.append(tok)

    for idx, tok in enumerate(shorthand_tokens):
        if is_blocked_word(tok):
            continue
        fallback_lp = zipf_log_prob(350 + idx * 15)
        logp = _wf_logp(tok, fallback_lp)
        # Keep shorthand reachable even if absent from general English corpora
        if wf is not None and float(wf.word_frequency(tok.lower(), "en")) < 1e-6:
            logp = max(logp, -12.5)
        entries.append((tok, logp, KM_WORD_FLAG_SHORTHAND))
        seen_lower.add(tok.lower())

    return entries


def _require_wordfreq():
    try:
        import wordfreq as _wf  # type: ignore
        return _wf
    except ImportError as exc:
        raise RuntimeError(
            "wordfreq is not installed in this Python interpreter. "
            "Run with .venv_assets/bin/python."
        ) from exc


def build_seed_pt_entries(
    top_n: int = 45000,
    shorthand_path: Path | None = None,
) -> list[tuple[str, float, int]]:
    """Build seed Portuguese entries from wordfreq('pt') with diacritic folding & slur filtering."""
    wf = _require_wordfreq()
    entries: list[tuple[str, float, int]] = []
    seen_lower: set[str] = set()

    for w in wf.top_n_list("pt", top_n):
        if not is_clean_pt_word(w):
            continue
        freq = float(wf.word_frequency(w, "pt"))
        if freq <= 0.0:
            continue
        entries.append((w, math.log(max(freq, 1e-9)), 0))
        seen_lower.add(w.lower())

    for word, rank in EMBEDDED_CORE_PT:
        if is_blocked_word(word):
            continue
        wl = word.lower()
        freq = float(wf.word_frequency(wl, "pt"))
        lp = math.log(max(freq, 1e-9)) if freq > 0.0 else zipf_log_prob(rank)
        if wl not in seen_lower:
            entries.append((word, lp, 0))
            seen_lower.add(wl)

    shorthand_tokens = list(EMBEDDED_SHORTHAND_PT)
    if shorthand_path and shorthand_path.exists():
        for line in shorthand_path.read_text(encoding="utf-8").splitlines():
            tok = line.strip()
            if tok and not tok.startswith("#") and not is_blocked_word(tok):
                shorthand_tokens.append(tok)

    for idx, tok in enumerate(shorthand_tokens):
        if is_blocked_word(tok):
            continue
        freq = float(wf.word_frequency(tok.lower(), "pt"))
        lp = math.log(max(freq, 1e-9)) if freq > 0.0 else zipf_log_prob(350 + idx * 15)
        if freq < 1e-6:
            lp = max(lp, -12.5)
        entries.append((tok, lp, KM_WORD_FLAG_SHORTHAND))
        seen_lower.add(tok.lower())

    return entries


def build_seed_de_entries(
    top_n: int = 45000,
    shorthand_path: Path | None = None,
) -> list[tuple[str, float, int]]:
    """Build seed German entries from wordfreq('de') with umlaut/ß folding, noun casing & slur filtering."""
    wf = _require_wordfreq()
    caps_map = {w.lower(): w for w in EMBEDDED_CAPS_DE}
    entries: list[tuple[str, float, int]] = []
    seen_lower: set[str] = set()

    for w in wf.top_n_list("de", top_n):
        if not is_clean_de_word(w):
            continue
        surface = caps_map.get(w.lower(), w)
        freq = float(wf.word_frequency(w, "de"))
        if freq <= 0.0:
            continue
        flags = KM_WORD_FLAG_CAPITALIZED if surface[0].isupper() else 0
        entries.append((surface, math.log(max(freq, 1e-9)), flags))
        seen_lower.add(surface.lower())

    # Guarantee curated German capitalized nouns/cities/days are present.
    for idx, surface in enumerate(EMBEDDED_CAPS_DE, start=1):
        if is_blocked_word(surface):
            continue
        wl = surface.lower()
        if wl in seen_lower:
            continue
        freq = float(wf.word_frequency(wl, "de"))
        lp = math.log(max(freq, 1e-9)) if freq > 0.0 else zipf_log_prob(500 + idx * 20)
        entries.append((surface, lp, KM_WORD_FLAG_CAPITALIZED))
        seen_lower.add(wl)

    shorthand_tokens = list(EMBEDDED_SHORTHAND_DE)
    if shorthand_path and shorthand_path.exists():
        for line in shorthand_path.read_text(encoding="utf-8").splitlines():
            tok = line.strip()
            if tok and not tok.startswith("#") and not is_blocked_word(tok):
                shorthand_tokens.append(tok)

    for idx, tok in enumerate(shorthand_tokens):
        if is_blocked_word(tok):
            continue
        freq = float(wf.word_frequency(tok.lower(), "de"))
        lp = math.log(max(freq, 1e-9)) if freq > 0.0 else zipf_log_prob(350 + idx * 15)
        if freq < 1e-6:
            lp = max(lp, -12.5)
        entries.append((tok, lp, KM_WORD_FLAG_SHORTHAND))
        seen_lower.add(tok.lower())

    return entries


def load_wordlist_file(path: Path, fmt: str = "rank") -> list[tuple[str, float, int]]:
    """Load word<tab>val (or plain word per line) into entries.

    fmt:
      - 'rank': positive value is 1-based rank (default)
      - 'count': positive value is raw corpus frequency count -> log(count / total)
      - 'logp': value is natural-log probability (<= 0)
      - 'auto': negative values are logp; positive values are treated as count if first row > last row else rank
    """
    rows: list[tuple[str, float | None]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split("\t") if "\t" in stripped else stripped.split()
        word = parts[0]
        val = float(parts[1]) if len(parts) >= 2 else None
        rows.append((word, val))

    resolved_fmt = fmt
    if resolved_fmt == "auto":
        vals = [v for _, v in rows if v is not None]
        if vals and all(v <= 0.0 for v in vals):
            resolved_fmt = "logp"
        elif len(vals) >= 2 and vals[0] > vals[-1]:
            resolved_fmt = "count"
        else:
            resolved_fmt = "rank"

    total_count = sum(v for _, v in rows if v is not None and v > 0.0) if resolved_fmt == "count" else 0.0
    out: list[tuple[str, float, int]] = []
    for line_idx, (word, val) in enumerate(rows, start=1):
        if val is None:
            logp = zipf_log_prob(line_idx)
        elif resolved_fmt == "logp" or val <= 0.0:
            logp = val
        elif resolved_fmt == "count":
            logp = math.log(max(val, 1.0) / max(total_count, 1.0))
        else:
            logp = zipf_log_prob(int(val))
        out.append((word, logp, 0))
    return out


def spot_check_en(parsed: ParsedTrie) -> None:
    """Verify key lookups on the English seed trie."""
    checks = {
        "the": "the",
        "tomorrow": "tomorrow",
        "minimum": "minimum",
        "btw": "btw",
    }
    for key, expected_surface in checks.items():
        hits = lookup_trie(parsed, key)
        surfaces = [h.surface for h in hits]
        if expected_surface not in surfaces:
            raise AssertionError(f"Spot check failed for {key!r}: got {surfaces}")

    well_hits = lookup_trie(parsed, "well")
    well_surfaces = [h.surface for h in well_hits]
    if "well" not in well_surfaces or "we'll" not in well_surfaces:
        raise AssertionError(f"Homograph check failed for 'well': got {well_surfaces}")

    btw_hits = lookup_trie(parsed, "btw")
    if not (btw_hits[0].flags & KM_WORD_FLAG_SHORTHAND):
        raise AssertionError("Expected KM_WORD_FLAG_SHORTHAND on 'btw'")

    print(
        f"Spot-check OK: "
        f"the={lookup_trie(parsed, 'the')[0].unigram_logp:.3f}, "
        f"tomorrow={lookup_trie(parsed, 'tomorrow')[0].unigram_logp:.3f}, "
        f"minimum={lookup_trie(parsed, 'minimum')[0].unigram_logp:.3f}, "
        f"well={[(h.surface, round(h.unigram_logp, 3)) for h in well_hits]}, "
        f"btw={[(h.surface, hex(h.flags), round(h.unigram_logp, 3)) for h in btw_hits]}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Keymonk binary lexicon_<lang>.trie")
    parser.add_argument("--seed-en", action="store_true", help="Build seed English lexicon_en.trie")
    parser.add_argument("--seed-pt", action="store_true", help="Build seed Portuguese lexicon_pt.trie")
    parser.add_argument("--seed-de", action="store_true", help="Build seed German lexicon_de.trie")
    parser.add_argument("--allow-small-fallback", action="store_true", help="Allow small fallback trie when wordfreq is missing")
    parser.add_argument("--wordlist", type=Path, help="Input wordlist (word [rank|count|logp])")
    parser.add_argument("--format", default="rank", choices=("auto", "rank", "count", "logp"), help="Second column format for --wordlist")
    parser.add_argument("--shorthand", type=Path, help="Optional shorthand.txt (one token per line)")
    parser.add_argument("--lang", default="en", choices=("en", "pt", "de"), help="Folding language rules")
    parser.add_argument("--output", type=Path, help="Output .trie file path")
    parser.add_argument("--max-dict-len", type=int, default=8, help="Max word length (kept for CLI compat)")
    args = parser.parse_args(argv)

    if not args.seed_en and not args.seed_pt and not args.seed_de and not args.wordlist:
        parser.error("Specify --seed-en, --seed-pt, --seed-de, or --wordlist")

    build_lang = args.lang
    if args.seed_en:
        build_lang = "en"
        entries = build_seed_en_entries(
            shorthand_path=args.shorthand,
            max_dict_len=args.max_dict_len,
            allow_small_fallback=args.allow_small_fallback,
        )
        out_path = args.output or _DEFAULT_SEED_OUT
    elif args.seed_pt:
        build_lang = "pt"
        entries = build_seed_pt_entries(shorthand_path=args.shorthand)
        out_path = args.output or (_REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_pt.trie")
    elif args.seed_de:
        build_lang = "de"
        entries = build_seed_de_entries(shorthand_path=args.shorthand)
        out_path = args.output or (_REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_de.trie")
    else:
        entries = load_wordlist_file(args.wordlist, fmt=args.format)
        if args.shorthand and args.shorthand.exists():
            for idx, line in enumerate(args.shorthand.read_text(encoding="utf-8").splitlines()):
                tok = line.strip()
                if tok and not tok.startswith("#") and not is_blocked_word(tok):
                    entries.append((tok, zipf_log_prob(350 + idx * 15), KM_WORD_FLAG_SHORTHAND))
        out_path = args.output or (_REPO_ROOT / "ios" / "GeneratedAssets" / f"lexicon_{args.lang}.trie")

    raw_bytes = compile_trie_bytes(entries, lang=build_lang)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_bytes)

    parsed = read_and_validate_trie(out_path)
    print(
        f"Built {out_path} ({len(raw_bytes):,} bytes / {len(raw_bytes) / (1024*1024):.2f} MiB): "
        f"{parsed.num_nodes:,} nodes, {parsed.num_words:,} words, {parsed.surface_bytes:,} surface bytes"
    )
    if args.seed_en:
        spot_check_en(parsed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
