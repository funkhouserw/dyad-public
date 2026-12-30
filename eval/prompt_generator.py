"""Generate prompts_v1.json: the practice sentences shown in the app, plus PT/DE evaluation prompts."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_OUT = _REPO_ROOT / "ios" / "GeneratedAssets" / "prompts_v1.json"

RARE_LETTERS = ("q", "z", "x", "j", "v")
SEALED_SESSIONS = frozenset({"s5", "s8"})

# 50 fixed anchor words repeated identically in s1..s8 (shuffled per session)
ANCHOR_WORDS: tuple[str, ...] = (
    # Common & short collisions
    "the", "and", "that", "to", "it", "in", "on", "he", "be", "or",
    "of", "an", "as", "you", "with", "for", "from", "have", "this", "what",
    # Contractions & homographs
    "don't", "can't", "it's", "its", "we'll", "well", "I'm", "we're", "were", "that's",
    # Same-hand runs
    "minimum", "stewardess", "monopoly", "lollipop", "sweater", "opinion", "union", "after",
    # Doubles
    "better", "coffee", "letter", "committee", "tomorrow", "really",
    # Middle-column
    "though", "night", "nothing", "height",
    # Rare letters
    "quick", "jazz",
)
assert len(ANCHOR_WORDS) == 50
assert len(set(ANCHOR_WORDS)) == 50

# 30 tutor warm-up sentences (6-15 words each)
TUTOR_SENTENCES: tuple[str, ...] = (
    "Hey, are you free for coffee around ten tomorrow morning?",
    "I'm heading out right now, so text me when you arrive.",
    "We'll probably grab tacos down the street after the movie.",
    "Don't forget to bring your charger before we leave tonight.",
    "It's way warmer outside today than the forecast said yesterday.",
    "Can't believe it's already Friday, this week flew by fast.",
    "Let's meet by the front entrance so we don't miss each other.",
    "I've got two extra tickets if you still want to come along.",
    "Sorry I missed your call earlier, I was stuck in traffic.",
    "We're thinking about cooking pasta at home instead of ordering out.",
    "That new place near the station makes really good iced tea.",
    "You're welcome to crash on our couch if the train cancels.",
    "Just checked my inbox and they finally sent the updated schedule.",
    "Make sure you lock the back door before going upstairs to sleep.",
    "I'll pick up some fresh fruit on my way back from work.",
    "Nobody told me the meeting moved to the fourth floor today.",
    "There's still half a pizza left in the fridge if you're hungry.",
    "Honestly, I'd rather stay in tonight and finish watching that show.",
    "We should leave twenty minutes early because parking is awful downtown.",
    "Did you see the funny photo Alex posted in the group chat?",
    "My battery is almost dead, so I'll reply once I plug in.",
    "They're opening a tiny bakery right across from the old library.",
    "Let me know which weekend works best for your family trip.",
    "I didn't sleep great last night, so I definitely need espresso.",
    "Could you send me the address again before I order a ride?",
    "Turns out the package was sitting by the side gate all afternoon.",
    "We've been trying to fix that leaky sink since last Sunday.",
    "Give me five minutes to wrap up this email and I'm ready.",
    "Everything looks solid on my end, just waiting on their final okay.",
    "Thanks again for helping me carry those heavy boxes upstairs yesterday.",
)

TUTOR_ISOLATED_WORDS: tuple[str, ...] = (
    "hello", "coffee", "tomorrow", "minimum", "better",
    "though", "we'll", "don't", "quick", "jacket",
    "zebra", "extra", "value", "opinion", "really",
)

# 112 original conversational sentences for s1..s8 (14 per session, 6-15 words each)
COMMON_SENTENCES_112: tuple[str, ...] = (
    # s1 (14)
    "I'll grab coffee and meet you there around five.",
    "Did you already text Sam about changing our dinner reservation?",
    "My train got delayed ten minutes because of signal trouble.",
    "Can't wait to sleep in late this coming Saturday morning.",
    "Leave your wet umbrella by the door so the rug stays dry.",
    "We're almost out of milk, could you pick up a carton?",
    "That podcast episode you sent made my whole commute fly by.",
    "Don't worry if you're running late, I haven't ordered yet.",
    "I'm trying a new recipe with roasted garlic and lemon tonight.",
    "Let's walk through the park while the sun is still out.",
    "She's bringing her dog along to the picnic this afternoon.",
    "I've never seen the grocery store that crowded on a Tuesday.",
    "Tell me once you get home safely so I can relax.",
    "We'll sort out the travel details over breakfast tomorrow morning.",
    # s2 (14)
    "It's pouring outside right now, so grab a heavier jacket.",
    "Do you remember where we parked the rental car last night?",
    "I'm pretty sure the dentist office closes early on Wednesdays.",
    "They're repainting the hallway upstairs, so watch out for wet paint.",
    "Could you double check if our flight departs from terminal two?",
    "I didn't realize how spicy that red curry sauce actually was.",
    "We've got plenty of time before the concert doors open.",
    "Just dropped off your spare keys with the front desk clerk.",
    "That old bookstore around the corner has amazing used paperbacks.",
    "Let's skip dessert tonight and grab ice cream tomorrow instead.",
    "You're going to laugh when you hear what happened at lunch.",
    "I'll bring extra napkins and paper plates for the backyard barbecue.",
    "My phone keeps autocorrecting every name in my contact list.",
    "There's a quiet table near the window if you want space.",
    # s3 (14)
    "I'm stuck waiting for the elevator on the tenth floor.",
    "Did anyone bring an extra cable that fits this older tablet?",
    "We'll need at least three bags of ice for the cooler.",
    "Don't open that big box until everyone gets here tonight.",
    "I've been meaning to clean out the garage all month long.",
    "The soup tastes way better after sitting overnight in the fridge.",
    "Can't decide between taking the early bus or riding my bike.",
    "Please remind me to water the balcony plants before leaving town.",
    "They're filming a short commercial outside the bakery right now.",
    "It's funny how quickly a quiet afternoon turns super busy.",
    "You'll love the view from the trail at the top.",
    "I'm meeting my cousin for lunch near the riverfront market.",
    "Let's check the weather radar before packing our camping gear.",
    "That blue sweater looks way nicer than the gray one.",
    # s4 (14)
    "Sorry for the late reply, my hands were covered in flour.",
    "We're planning a quick road trip up the coast next weekend.",
    "Could you turn down the music a little while I'm calling?",
    "I'll send over the updated slides right after this coffee break.",
    "Don't forget your sunglasses, it's super bright out on the deck.",
    "My sister just adopted a tiny kitten from the shelter.",
    "It's hard to focus when someone is mowing the lawn outside.",
    "We've got leftover dumplings if you don't feel like cooking.",
    "They're fixing the broken streetlight on our block this morning.",
    "Can't believe we finished painting the whole living room today.",
    "Tell Jake I'll bring his camping lantern back on Monday.",
    "I'm grabbing fresh bagels on my way to the office.",
    "Let's meet at the fountain ten minutes before the tour starts.",
    "That new cafe plays great jazz records on Sunday mornings.",
    # s5 (14) - sealed_test
    "I've got a feeling the traffic bridge will be packed today.",
    "Don't leave your laptop sitting inside the car overnight.",
    "We're trying out that taco truck parked by the brewery.",
    "Can't find my reading glasses anywhere in the bedroom right now.",
    "It's probably smarter to book train tickets before prices jump.",
    "I'll call the pharmacy after lunch to check on my refill.",
    "Did you finish reading that mystery novel I lent you?",
    "Let's grab a quick bite before the movie previews start.",
    "My neighbor baked zucchini bread and left half on our porch.",
    "You're welcome to borrow my bike whenever yours is in repair.",
    "They're closing the main avenue for a street fair this Sunday.",
    "I'm really glad we brought extra blankets for the outdoor show.",
    "There's a nice breeze coming off the lake this evening.",
    "We'll figure out the gift list once everyone replies tonight.",
    # s6 (14)
    "Just landed at the airport and waiting near baggage claim three.",
    "I'm not sure if the museum stays open past six today.",
    "We've already packed the snacks, water bottles, and sunscreen.",
    "Don't throw away that receipt until we test the new lamp.",
    "Can't stop yawning after staying up past midnight reading articles.",
    "Let's ask Maya whether she wants tea or sparkling water.",
    "It's nice finally having a quiet morning with zero meetings.",
    "I'll text you the gate code as soon as I park.",
    "They're putting fresh gravel down along the garden path today.",
    "My jacket zipper got stuck halfway up in the freezing wind.",
    "You'll probably need an extra layer once the sun goes down.",
    "I'm dropping a stack of old magazines at the community center.",
    "Could you check if the dishwasher finished running before leaving?",
    "We're meeting the whole crew around seven at the corner pub.",
    # s7 (14)
    "I've got ten minutes free before my next video call starts.",
    "Did you hear that loud thunder clap about five minutes ago?",
    "We'll pick up fresh bread and cheese on the way over.",
    "Don't wait up for me if my evening bus runs late.",
    "It's way easier to walk downtown than hunt for street parking.",
    "Can't remember if I locked the side window before leaving home.",
    "Let's swap seats so you have more room for your knees.",
    "I'm making a big pot of vegetable soup for dinner tonight.",
    "They're offering free espresso samples inside the lobby all morning.",
    "Just realized I left my gym bag sitting under my desk.",
    "You're doing great, take a quick breather and grab some water.",
    "I'll forward the confirmation number once the airline emails it.",
    "My watch buzzed right as I walked into the quiet library.",
    "There's still plenty of cold lemonade left in the pitcher.",
    # s8 (14) - sealed_test
    "I'm heading back upstairs to grab my notebook and pen.",
    "We'll probably skip the crowded mall and shop online instead.",
    "Don't forget to check the oil before driving up the mountain.",
    "It's crazy how quiet the whole neighborhood gets after nine.",
    "Can't wait to sit on the porch with hot apple cider.",
    "I've already washed the dishes and wiped down every counter.",
    "Did you manage to fix that squeaky hinge on the pantry?",
    "Let's leave the heavy suitcases downstairs until the cab arrives.",
    "They're serving fresh waffles with berries in the hotel dining room.",
    "You'll want thick socks because the wooden floors feel icy.",
    "I'll bring a deck of cards in case it rains tomorrow.",
    "My uncle just retired and bought a little boat for fishing.",
    "There's an empty bench right under the big oak tree.",
    "We're taking the scenic coast road back home this afternoon.",
)
assert len(COMMON_SENTENCES_112) == 8 * 14

# Hard-case prompts: 4 per session (2 natural hard sentences + 2 isolated/short drills)
# Covers same-hand runs, doubles, middle-column, contractions/collisions, and rare letters (q, z, x, j, v).
HARD_PROMPTS_PER_SESSION: tuple[tuple[tuple[str, str, bool], ...], ...] = (
    # s1
    (
        ("In my opinion, the stewardess gave us the minimum water after dinner.", "hard_same_hand", True),
        ("The committee really needed better coffee before tomorrow's long meeting.", "hard_double", True),
        ("weight", "hard_middle", False),
        ("quiz", "rare_letter", False),
    ),
    # s2
    (
        ("I thought nothing could beat buying a bright jacket last night.", "hard_middle", True),
        ("We'll fix the quiet jazz vinyl player if it's even possible.", "rare_letter", True),
        ("monopoly", "hard_same_hand", False),
        ("occurring", "hard_double", False),
    ),
    # s3
    (
        ("My union agreed to pay a million dollars for sweater repairs.", "hard_same_hand", True),
        ("Can't tell whether its zipper broke or we're just missing a piece.", "contraction", True),
        ("address", "hard_same_hand", False),
        ("buying", "hard_middle", False),
    ),
    # s4
    (
        ("Every letter in the box about the extra pizza joke was hilarious.", "rare_letter", True),
        ("Though I'm tired, we'll still bring right weights to the gym.", "hard_middle", True),
        ("addressed", "hard_same_hand", False),
        ("bookkeeper", "hard_double", False),
    ),
    # s5 (sealed_test)
    (
        ("Quick question: did Zack enjoy visiting the cozy village jazz club?", "rare_letter", True),
        ("Honestly, I don't think its old address is still valid today.", "contraction", True),
        ("maximum", "hard_same_hand", False),
        ("successful", "hard_double", False),
    ),
    # s6
    (
        ("Relax and avoid jumping over boxes near the exit valve zone.", "rare_letter", True),
        ("Though nothing happened last night, I'm still checking the tight lock.", "hard_middle", True),
        ("sweater", "hard_same_hand", False),
        ("necessary", "hard_double", False),
    ),
    # s7
    (
        ("It's weird that we're sitting here when they were just leaving.", "contraction", True),
        ("Jack quietly fixed six dozen valves before the next big exam.", "rare_letter", True),
        ("million", "hard_same_hand", False),
        ("thoughtful", "hard_middle", False),
    ),
    # s8 (sealed_test)
    (
        ("The exact zebra project needs five quick volunteers to join soon.", "rare_letter", True),
        ("I'm bringing that funny puzzle letter because you'll really love it.", "hard_double", True),
        ("bright", "hard_middle", False),
        ("shouldn't", "contraction", False),
    ),
)

# Personal / shorthand prompts: 2 per session (English-only in s1..s8; PT/DE live in pt_eval/de_eval)
PERSONAL_PROMPTS_PER_SESSION: tuple[tuple[tuple[str, bool], ...], ...] = (
    # s1
    (
        ("btw idk if I'm gonna make it tonight, tbh I'm wiped rn.", True),
        ("btw idk tbh", False),
    ),
    # s2
    (
        ("gonna leave early bc traffic looks awful rn, txt me later.", True),
        ("gonna wanna bc", False),
    ),
    # s3
    (
        ("I wanna grab snacks rn bc the train is delayed again.", True),
        ("rn bc gonna wanna", False),
    ),
    # s4
    (
        ("idk if I'm free tomorrow tbh, btw thanks for the quick heads up.", True),
        ("idk btw tbh", False),
    ),
    # s5 (sealed_test)
    (
        ("tbh we're gonna head over rn bc the show starts soon.", True),
        ("tbh rn gonna", False),
    ),
    # s6
    (
        ("tbh I'm gonna skip the gym rn bc my knees feel sore.", True),
        ("tbh btw bc", False),
    ),
    # s7
    (
        ("idk how to explain it, btw we're gonna visit the jazz quiz.", True),
        ("idk btw gonna", False),
    ),
    # s8 (sealed_test)
    (
        ("I wanna check that spot out rn, btw let me know when you're free.", True),
        ("wanna rn btw", False),
    ),
)

# 25 original full natural Portuguese sentences + 10 drills
PT_EVAL_SENTENCES: tuple[str, ...] = (
    "Bom dia, você já tomou café hoje ou quer passar na padaria?",
    "Não sei se vou conseguir chegar antes das sete por causa do trânsito.",
    "Amanhã de manhã preciso resolver umas coisas no banco bem cedo.",
    "Está fazendo um calor absurdo hoje, melhor levar bastante água na mochila.",
    "A gente pode pedir uma pizza pequena se ninguém quiser cozinhar agora.",
    "Meu celular ficou sem bateria no meio do caminho para casa.",
    "Você viu aquela mensagem que a Ana mandou no grupo da família?",
    "Vou passar no mercado depois do trabalho para comprar pão e queijo.",
    "Que saudade da comida da minha avó nos almoços de domingo.",
    "Não esquece de trancar a porta da frente antes de sair.",
    "Hoje o ônibus atrasou vinte minutos porque choveu muito na avenida.",
    "Se der tempo, passo aí rapidinho só para te entregar o livro.",
    "Esse filme novo tem uma trilha sonora linda e super emocionante.",
    "Estou pensando em viajar para a praia no próximo feriado prolongado.",
    "Ainda não recebi a confirmação do voo, mas já fiz as malas.",
    "O país inteiro parou para assistir à final do campeonato ontem.",
    "Que susto, achei que tinha perdido as chaves dentro do táxi.",
    "Vamos marcar um encontro semana que vem para colocar o papo em dia.",
    "Preciso dormir mais cedo hoje porque acordei cansado demais.",
    "Aquele café da esquina tem o melhor pão de queijo da cidade.",
    "Meu coração quase saiu pela boca quando o cachorro atravessou a rua.",
    "Talvez eu trabalhe de casa amanhã para evitar a chuva forte.",
    "Você prefere sentar perto da janela ou no fundo do salão?",
    "Obrigado por me ajudar com as caixas pesadas ontem à tarde.",
    "Agora ficou bem mais fácil entender como esse sistema funciona.",
)

PT_EVAL_DRILLS: tuple[tuple[str, str], ...] = (
    ("não", "diacritic_drill"),
    ("você", "diacritic_drill"),
    ("coração", "diacritic_drill"),
    ("está", "diacritic_drill"),
    ("país", "diacritic_drill"),
    ("vc", "shorthand_drill"),
    ("pq", "shorthand_drill"),
    ("tbm", "shorthand_drill"),
    ("blz", "shorthand_drill"),
    ("pfv", "shorthand_drill"),
)

# 25 original full natural German sentences + 10 drills
DE_EVAL_SENTENCES: tuple[str, ...] = (
    "Guten Morgen, hast du schon Kaffee gekocht oder soll ich gleich Brötchen holen?",
    "Ich weiß noch nicht genau, wann der Zug heute Abend ankommt.",
    "Können wir das Treffen vielleicht auf morgen Nachmittag um drei verschieben?",
    "Auf der Straße vor dem Büro wird heute schon wieder laut gebaut.",
    "Es gibt leider keine andere Möglichkeit, als den Bericht nochmal zu prüfen.",
    "Über das Wochenende soll das Wetter endlich wieder sonnig und warm werden.",
    "Ich habe meinen Haustürschlüssel heute früh fast auf dem Küchentisch vergessen.",
    "Kannst du mir bitte kurz schreiben, sobald du am Bahnhof angekommen bist?",
    "Für die lange Fahrt nehmen wir am besten genug Wasser und Äpfel mit.",
    "Mein Handy hat heute irgendwie Probleme, die neuen Nachrichten richtig anzuzeigen.",
    "Gestern Abend haben wir zusammen Pasta gekocht und einen Film geschaut.",
    "Die U-Bahn hatte zehn Minuten Verspätung wegen einer Störung am Hauptbahnhof.",
    "Ich bin mir sicher, dass die Bäckerei am Sonntag bis Mittag öffnet.",
    "Wenn du willst, können wir nach der Arbeit noch kurz spazieren gehen.",
    "Vielen Dank für deine schnelle Hilfe bei den schweren Kisten gestern.",
    "Diese neue Jacke hält selbst bei starkem Wind richtig schön warm.",
    "Ich muss morgen früh schon um sieben Uhr beim Zahnarzt sein.",
    "Hast du die lustige Geschichte schon gelesen, die Lukas geschickt hat?",
    "Leider fällt mir der Name von dem kleinen Restaurant gerade nicht ein.",
    "Wir sollten rechtzeitig losgehen, weil am Freitagabend immer viel Verkehr ist.",
    "Kannst du mir den Link zur Wohnung noch einmal per Nachricht schicken?",
    "Am Samstag besuchen wir meine Großeltern auf dem Land zum Mittagessen.",
    "Ich trinke morgens meistens schwarzen Tee, aber nachmittags lieber Espresso.",
    "Die Tür klemmt ein bisschen, man muss sie nur kräftig zuziehen.",
    "Schreib mir einfach Bescheid, welches Wochenende dir am besten passt.",
)

DE_EVAL_DRILLS: tuple[tuple[str, str], ...] = (
    ("für", "diacritic_drill"),
    ("können", "diacritic_drill"),
    ("Straße", "diacritic_drill"),
    ("weiß", "diacritic_drill"),
    ("über", "diacritic_drill"),
    ("Möglichkeit", "diacritic_drill"),
    ("vlt", "shorthand_drill"),
    ("eig", "shorthand_drill"),
    ("bzw", "shorthand_drill"),
    ("lg", "shorthand_drill"),
)

# Dedicated One-Handed / Single-Finger Swipe sessions (distinct from tutor & s1..s8)
ONE_HAND_TUTOR_SENTENCES: tuple[str, ...] = (
    "Running late by five minutes, go ahead and order without me.",
    "Hold on, let me check my calendar before I say yes.",
    "Just got home safely, long day at the office today.",
    "Pick up bread and eggs if you pass the corner store.",
    "Weather looks sunny tomorrow so maybe we should hike early.",
    "Call me back whenever you have a spare moment tonight.",
    "Left my headphones on the kitchen counter again this morning.",
    "That new coffee shop downstairs makes a really solid latte.",
    "Almost finished packing everything we need for the drive north.",
    "Sounds good to me, see you right outside at noon.",
    "Forgot to plug in my phone before falling asleep yesterday.",
    "Dinner smells amazing, I'll wash my hands and come down.",
    "Traffic looks clear right now along the main bridge route.",
    "Thanks for sending those notes over before the review started.",
    "Let's grab a quick lunch after the noon call ends.",
)

ONE_HAND_TUTOR_WORDS: tuple[str, ...] = (
    "hello", "thanks", "tomorrow", "coffee", "morning",
    "because", "weekend", "message", "awesome", "meeting",
)

ONE_HAND_TRAIN_SENTENCES: tuple[tuple[str, ...], ...] = (
    # oh_s1 (15)
    (
        "Heading down to the subway now, should arrive around six.",
        "Could you grab my charger from the desk drawer upstairs?",
        "Tried that ramen spot last night and loved the spicy broth.",
        "My brother is flying in Friday evening around eight thirty.",
        "Don't forget we promised to visit Grandma this Sunday afternoon.",
        "Battery dropped below ten percent so keeping my screen dim.",
        "Booked a quiet window seat on the early morning express.",
        "Need to drop off these library books before closing time.",
        "Let's cook tacos tonight instead of spending money on delivery.",
        "The dog keeps staring at the front door waiting outside.",
        "I'll forward that spreadsheet right after my morning standup ends.",
        "Found a great parking spot right beside the park entrance.",
        "Still deciding whether to wear sneakers or boots in rain.",
        "That documentary about deep sea whales was unexpectedly super cool.",
        "Text me your room number once you check into the hotel.",
    ),
    # oh_s2 (15)
    (
        "Switched the meeting to Thursday because half the team travels.",
        "Just watered the backyard tomatoes while the breeze felt nice.",
        "Bringing extra sweaters in case the evening gets chilly fast.",
        "Can you send the WiFi password one more time please?",
        "Spent two hours organizing old photos across three storage drives.",
        "Grabbing iced matcha on my walk back from the dentist.",
        "The bakery already sold out of croissants before nine thirty.",
        "Watch out for puddles along the crosswalk near the station.",
        "Planning to sleep early tonight after finishing this last chapter.",
        "Our neighbor offered to feed the cat while we're away.",
        "Almost tripped carrying both laundry baskets down the narrow stairs.",
        "Please double check the gate latch before letting him out.",
        "Love how quiet the whole street gets right after midnight.",
        "I'm printing both boarding passes just in case reception drops.",
        "Meet me near the ticket booth holding two warm pretzels.",
    ),
    # oh_test (15) - sealed_test
    (
        "Running out of olive oil so adding it to groceries.",
        "Saw a bright rainbow stretching right over the harbor today.",
        "Might skip the crowded movie theater and watch at home.",
        "Forgot my umbrella on the bus during yesterday's sudden downpour.",
        "Let's reschedule brunch for next Saturday when everyone feels rested.",
        "Stopped by the hardware store to grab fresh picture hooks.",
        "His flight landed fifteen minutes early despite the strong headwind.",
        "Just saved your new mailing address straight into my contacts.",
        "Warm soup sounds perfect now that the temperature dropped sharply.",
        "Check whether the kettle already boiled while I slice lemons.",
        "Could barely hear you over the music inside that lobby.",
        "Wrote down three quick ideas for the birthday gift card.",
        "Leaving the porch light on until you pull in safely.",
        "That old bike chain finally stopped squeaking after fresh oil.",
        "Hope the coffee machine works smoothly early tomorrow morning too.",
    ),
)

ONE_HAND_ISOLATED_WORDS: tuple[tuple[str, ...], ...] = (
    # oh_s1 (25)
    (
        "people", "between", "through", "thought", "nothing",
        "already", "always", "another", "because", "believe",
        "minimum", "sweater", "opinion", "address", "million",
        "shouldn't", "wouldn't", "couldn't", "you're", "they're",
        "question", "project", "kitchen", "journey", "weekend",
    ),
    # oh_s2 (25)
    (
        "morning", "evening", "tonight", "friends", "minutes",
        "without", "against", "company", "country", "problem",
        "stewardess", "monopoly", "lollipop", "committee", "tomorrow",
        "doesn't", "didn't", "there's", "here's", "what's",
        "quality", "weather", "picture", "exactly", "outside",
    ),
    # oh_test (25)
    (
        "remember", "together", "favorite", "schedule", "calendar",
        "beautiful", "different", "important", "available", "possible",
        "maximum", "necessary", "successful", "occurring", "yesterday",
        "haven't", "hasn't", "wasn't", "weren't", "we've",
        "quickly", "zipper", "voltage", "jacket", "puzzle",
    ),
)


def _count_words(text: str) -> int:
    return len(re.findall(r"\S+", text.strip()))


def _make_item(item_id: str, text: str, category: str, is_sentence: bool) -> dict:
    return {
        "id": item_id,
        "text": text,
        "category": category,
        "is_sentence": is_sentence,
        "word_count": _count_words(text),
    }


def generate_prompts(seed: int = 20261221) -> dict:
    """Build complete prompts_v1 dictionary and validate all invariants."""
    rng = random.Random(seed)

    # Tutor
    tutor_items: list[dict] = []
    for idx, sent in enumerate(TUTOR_SENTENCES, start=1):
        wc = _count_words(sent)
        if not (6 <= wc <= 15):
            raise ValueError(f"Tutor sentence word_count={wc} outside [6, 15]: {sent!r}")
        tutor_items.append(_make_item(f"tutor-s-{idx:03d}", sent, "common", True))
    for idx, word in enumerate(TUTOR_ISOLATED_WORDS, start=1):
        tutor_items.append(_make_item(f"tutor-w-{idx:03d}", word, "common", False))

    # s1..s8
    sessions: list[dict] = []
    for s_idx in range(8):
        sid = f"s{s_idx + 1}"
        split = "sealed_test" if sid in SEALED_SESSIONS else "train_cv"
        items: list[dict] = []

        # 14 common sentences
        base = s_idx * 14
        for j in range(14):
            sent = COMMON_SENTENCES_112[base + j]
            wc = _count_words(sent)
            if not (6 <= wc <= 15):
                raise ValueError(f"{sid} common sentence word_count={wc} outside [6, 15]: {sent!r}")
            items.append(_make_item(f"{sid}-c-{j+1:03d}", sent, "common", True))

        # 4 hard prompts
        for j, (text, cat, is_sent) in enumerate(HARD_PROMPTS_PER_SESSION[s_idx], start=1):
            items.append(_make_item(f"{sid}-h-{j:03d}", text, cat, is_sent))

        # 2 personal/shorthand prompts
        for j, (text, is_sent) in enumerate(PERSONAL_PROMPTS_PER_SESSION[s_idx], start=1):
            items.append(_make_item(f"{sid}-p-{j:03d}", text, "personal", is_sent))

        # Collect non-anchor prompts, then interleave the 50 shuffled anchors evenly across
        # the session so motor drift is not confounded with end-of-session fatigue.
        anchors = list(ANCHOR_WORDS)
        rng.shuffle(anchors)
        non_anchor_items = list(items)
        rng.shuffle(non_anchor_items)
        anchor_items = [
            _make_item(f"{sid}-a-{j+1:03d}", word, "anchor", False)
            for j, word in enumerate(anchors)
        ]

        interleaved: list[dict] = []
        total_slots = len(non_anchor_items) + len(anchor_items)
        na_idx = 0
        an_idx = 0
        for slot in range(total_slots):
            # Target spacing so anchors appear evenly from start to finish.
            target_an = ((slot + 1) * len(anchor_items)) // total_slots
            if an_idx < target_an and an_idx < len(anchor_items):
                interleaved.append(anchor_items[an_idx])
                an_idx += 1
            elif na_idx < len(non_anchor_items):
                interleaved.append(non_anchor_items[na_idx])
                na_idx += 1
            else:
                interleaved.append(anchor_items[an_idx])
                an_idx += 1

        sessions.append(
            {
                "session_id": sid,
                "split": split,
                "language": "en",
                "input_mode": "two_thumb",
                "items": interleaved,
            }
        )

    # Dedicated one-handed sessions (warmup + oh_s1 + oh_s2 + sealed oh_test)
    oh_tutor_items: list[dict] = [
        _make_item(f"oh-tutor-s-{i+1:03d}", sent, "common", True)
        for i, sent in enumerate(ONE_HAND_TUTOR_SENTENCES)
    ] + [
        _make_item(f"oh-tutor-w-{i+1:03d}", word, "common", False)
        for i, word in enumerate(ONE_HAND_TUTOR_WORDS)
    ]
    one_hand_sessions: list[dict] = [
        {
            "session_id": "oh_tutor",
            "split": "practice",
            "language": "en",
            "input_mode": "one_hand",
            "items": oh_tutor_items,
        }
    ]
    oh_specs = (("oh_s1", "train_cv"), ("oh_s2", "train_cv"), ("oh_test", "sealed_test"))
    for oh_idx, (oh_sid, oh_split) in enumerate(oh_specs):
        sent_items = [
            _make_item(f"{oh_sid}-s-{j+1:03d}", sent, "common", True)
            for j, sent in enumerate(ONE_HAND_TRAIN_SENTENCES[oh_idx])
        ]
        word_items = [
            _make_item(f"{oh_sid}-w-{j+1:03d}", word, "one_hand_drill", False)
            for j, word in enumerate(ONE_HAND_ISOLATED_WORDS[oh_idx])
        ]
        rng.shuffle(sent_items)
        rng.shuffle(word_items)
        combined: list[dict] = []
        total_oh = len(sent_items) + len(word_items)
        si = 0
        wi = 0
        for slot in range(total_oh):
            target_w = ((slot + 1) * len(word_items)) // total_oh
            if wi < target_w and wi < len(word_items):
                combined.append(word_items[wi])
                wi += 1
            elif si < len(sent_items):
                combined.append(sent_items[si])
                si += 1
            else:
                combined.append(word_items[wi])
                wi += 1
        one_hand_sessions.append(
            {
                "session_id": oh_sid,
                "split": oh_split,
                "language": "en",
                "input_mode": "one_hand",
                "items": combined,
            }
        )

    # pt_eval
    pt_items: list[dict] = [
        _make_item(f"pt-s-{i+1:03d}", sent, "common", True)
        for i, sent in enumerate(PT_EVAL_SENTENCES)
    ] + [
        _make_item(f"pt-d-{i+1:03d}", tok, cat, False)
        for i, (tok, cat) in enumerate(PT_EVAL_DRILLS)
    ]

    # de_eval
    de_items: list[dict] = [
        _make_item(f"de-s-{i+1:03d}", sent, "common", True)
        for i, sent in enumerate(DE_EVAL_SENTENCES)
    ] + [
        _make_item(f"de-d-{i+1:03d}", tok, cat, False)
        for i, (tok, cat) in enumerate(DE_EVAL_DRILLS)
    ]

    stats = compute_prompt_stats(
        tutor_items=tutor_items,
        sessions=sessions,
        one_hand_sessions=one_hand_sessions,
        pt_items=pt_items,
        de_items=de_items,
    )
    validate_prompt_invariants(tutor_items, sessions, one_hand_sessions, pt_items, de_items, stats)

    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "anchors": list(ANCHOR_WORDS),
        "tutor": {
            "session_id": "tutor",
            "split": "practice",
            "language": "en",
            "input_mode": "two_thumb",
            "items": tutor_items,
        },
        "sessions": sessions,
        "one_hand_sessions": one_hand_sessions,
        "pt_eval": {
            "session_id": "pt_eval",
            "split": "eval_pt",
            "language": "pt",
            "input_mode": "two_thumb",
            "items": pt_items,
        },
        "de_eval": {
            "session_id": "de_eval",
            "split": "eval_de",
            "language": "de",
            "input_mode": "two_thumb",
            "items": de_items,
        },
        "stats": stats,
    }


def compute_prompt_stats(
    tutor_items: list[dict],
    sessions: list[dict],
    one_hand_sessions: list[dict],
    pt_items: list[dict],
    de_items: list[dict],
) -> dict:
    """Compute per-session word counts, category breakdowns, and rare-letter frequencies."""
    rare_total: Counter[str] = Counter({ch: 0 for ch in RARE_LETTERS})
    rare_non_anchor: Counter[str] = Counter({ch: 0 for ch in RARE_LETTERS})
    category_prompts: Counter[str] = Counter()
    category_words: Counter[str] = Counter()
    per_session: dict[str, dict] = {}

    total_words_s1_s8 = 0
    non_anchor_words_s1_s8 = 0

    for sess in sessions:
        sid = sess["session_id"]
        s_words = 0
        s_non_anchor = 0
        s_anchors = 0
        s_cats: Counter[str] = Counter()
        for it in sess["items"]:
            wc = it["word_count"]
            cat = it["category"]
            s_words += wc
            s_cats[cat] += 1
            category_prompts[cat] += 1
            category_words[cat] += wc
            lower_text = it["text"].lower()
            for ch in RARE_LETTERS:
                cnt = lower_text.count(ch)
                rare_total[ch] += cnt
                if cat != "anchor":
                    rare_non_anchor[ch] += cnt
            if cat == "anchor":
                s_anchors += 1
            else:
                s_non_anchor += wc

        total_words_s1_s8 += s_words
        non_anchor_words_s1_s8 += s_non_anchor
        per_session[sid] = {
            "split": sess["split"],
            "prompts": len(sess["items"]),
            "words": s_words,
            "non_anchor_words": s_non_anchor,
            "anchors": s_anchors,
            "categories": dict(s_cats),
        }

    return {
        "tutor": {
            "sentences": sum(1 for it in tutor_items if it["is_sentence"]),
            "isolated_words": sum(1 for it in tutor_items if not it["is_sentence"]),
            "total_words": sum(it["word_count"] for it in tutor_items),
        },
        "s1_s8_total_words": total_words_s1_s8,
        "s1_s8_non_anchor_words": non_anchor_words_s1_s8,
        "rare_letters_total": dict(rare_total),
        "rare_letters_non_anchor": dict(rare_non_anchor),
        "category_prompt_counts_s1_s8": dict(category_prompts),
        "category_word_counts_s1_s8": dict(category_words),
        "sessions": per_session,
        "one_hand": {
            sess["session_id"]: {
                "split": sess["split"],
                "prompts": len(sess["items"]),
                "words": sum(it["word_count"] for it in sess["items"]),
            }
            for sess in one_hand_sessions
        },
        "pt_eval": {
            "sentences": sum(1 for it in pt_items if it["is_sentence"]),
            "drills": sum(1 for it in pt_items if not it["is_sentence"]),
            "total_words": sum(it["word_count"] for it in pt_items),
        },
        "de_eval": {
            "sentences": sum(1 for it in de_items if it["is_sentence"]),
            "drills": sum(1 for it in de_items if not it["is_sentence"]),
            "total_words": sum(it["word_count"] for it in de_items),
        },
    }


def validate_prompt_invariants(
    tutor_items: list[dict],
    sessions: list[dict],
    one_hand_sessions: list[dict],
    pt_items: list[dict],
    de_items: list[dict],
    stats: dict,
) -> None:
    if stats["tutor"]["sentences"] != 30 or stats["tutor"]["isolated_words"] != 15:
        raise ValueError(f"Tutor counts wrong: {stats['tutor']}")
    if len(sessions) != 8:
        raise ValueError(f"Expected 8 sessions, got {len(sessions)}")

    tutor_sents = {it["text"] for it in tutor_items if it["is_sentence"]}
    seen_non_anchor_sents: set[str] = set()
    anchor_ref = set(ANCHOR_WORDS)

    for sess in sessions:
        sid = sess["session_id"]
        expected_split = "sealed_test" if sid in SEALED_SESSIONS else "train_cv"
        if sess["split"] != expected_split:
            raise ValueError(f"{sid} split={sess['split']} != {expected_split}")
        sess_anchors = [it["text"] for it in sess["items"] if it["category"] == "anchor"]
        if len(sess_anchors) != 50 or set(sess_anchors) != anchor_ref:
            raise ValueError(f"{sid} anchor set invalid: len={len(sess_anchors)}")
        for it in sess["items"]:
            if it["category"] != "anchor" and it["is_sentence"]:
                if it["text"] in tutor_sents or it["text"] in seen_non_anchor_sents:
                    raise ValueError(f"Duplicate sentence across tutor/sessions: {it['text']!r}")
                seen_non_anchor_sents.add(it["text"])

    for ch in RARE_LETTERS:
        if stats["rare_letters_non_anchor"][ch] < 15:
            raise ValueError(
                f"Rare letter {ch!r} non-anchor count {stats['rare_letters_non_anchor'][ch]} < 15"
            )
    if stats["s1_s8_total_words"] < 1500:
        raise ValueError(f"Total s1..s8 words {stats['s1_s8_total_words']} < 1500")
    if stats["pt_eval"]["sentences"] != 25 or stats["pt_eval"]["drills"] != 10:
        raise ValueError(f"pt_eval counts wrong: {stats['pt_eval']}")
    if stats["de_eval"]["sentences"] != 25 or stats["de_eval"]["drills"] != 10:
        raise ValueError(f"de_eval counts wrong: {stats['de_eval']}")

    seen_oh_sents: set[str] = set()
    if len(one_hand_sessions) != 4:
        raise ValueError(f"Expected 4 one_hand_sessions, got {len(one_hand_sessions)}")
    for sess in one_hand_sessions:
        if sess.get("input_mode") != "one_hand":
            raise ValueError(f"Expected input_mode='one_hand' on {sess.get('session_id')}")
        for it in sess["items"]:
            if it["is_sentence"]:
                if it["text"] in tutor_sents or it["text"] in seen_non_anchor_sents or it["text"] in seen_oh_sents:
                    raise ValueError(f"Duplicate one-hand sentence: {it['text']!r}")
                seen_oh_sents.add(it["text"])


def print_summary(data: dict, out_path: Path) -> None:
    st = data["stats"]
    print(f"Wrote {out_path} ({out_path.stat().st_size:,} bytes)")
    print(
        f"Tutor: {st['tutor']['sentences']} sentences + {st['tutor']['isolated_words']} isolated words "
        f"({st['tutor']['total_words']} words)"
    )
    print(
        f"Sessions s1..s8: {st['s1_s8_total_words']} total words "
        f"({st['s1_s8_non_anchor_words']} non-anchor + 400 anchors)"
    )
    for sid, sinfo in st["sessions"].items():
        print(
            f"  {sid} [{sinfo['split']:11s}]: {sinfo['prompts']:2d} prompts, "
            f"{sinfo['words']:3d} words (non_anchor={sinfo['non_anchor_words']:3d}, anchors={sinfo['anchors']})"
        )
    print(f"Rare letters (s1..s8 non-anchor): {st['rare_letters_non_anchor']}")
    print(f"Rare letters (s1..s8 total):      {st['rare_letters_total']}")
    print(f"Category prompt counts (s1..s8):  {st['category_prompt_counts_s1_s8']}")
    print(f"Category word counts (s1..s8):    {st['category_word_counts_s1_s8']}")
    print(
        f"PT eval: {st['pt_eval']['sentences']} sentences + {st['pt_eval']['drills']} drills "
        f"({st['pt_eval']['total_words']} words)"
    )
    print(
        f"DE eval: {st['de_eval']['sentences']} sentences + {st['de_eval']['drills']} drills "
        f"({st['de_eval']['total_words']} words)"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate prompts_v1.json")
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=20261221)
    args = parser.parse_args(argv)

    data = generate_prompts(seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_summary(data, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
