"""HookLab – textele pentru postare (README, secțiunea 6). Proprietar: Sorin.

make_captions(lyrics_text, language, vibe=None, artist="", title="") întoarce
{"vibe", "captions", "hashtags", "pov_texts", "source": "api" | "fallback"}.

Pasul de texte nu are voie să oprească aplicația: orice eroare duce la rezervă
(assets/fallback_captions.json + assets/pov_texts.json), iar dacă și acelea
lipsesc, la textele scrise direct în cod.

Test rapid din folderul proiectului:
    python -m app.captions
"""

import json
import os
import re
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

MODEL = "claude-sonnet-5-5"
TIMEOUT = 45
LANGUAGE_NAMES = {"ro": "română", "en": "engleză", "es": "spaniolă"}
VIBES = ("party", "summer", "sad", "night", "love")
CAPTION_MAX = 100
POV_MAX = 60

# A doua rezervă: dacă fișierele din assets/ lipsesc sau nu sunt JSON valid.
_BUILTIN = {
    "ro": {
        "captions": ["refrenul ăsta nu-ți mai iese din cap", "volumul la maxim, fără discuții",
                     "trimite-i-o cuiva care trebuie s-o audă azi", "piesa zilei, pe repeat",
                     "salvează piesa, o să ai nevoie de ea"],
        "hashtags": ["#muzicaromaneasca", "#piesanoua"],
        "pov_texts": ["POV: refrenul începe și toată lumea cântă", "POV: piesa asta e pe repeat de o săptămână",
                      "POV: drumul spre casă cu căștile pe urechi", "POV: prietenii tăi știu toate versurile",
                      "POV: ai găsit piesa verii"],
    },
    "es": {
        "captions": ["este estribillo se queda contigo", "sube el volumen",
                     "compártela con alguien que necesite escucharla", "la canción del día, en bucle",
                     "guárdala para escucharla otra vez"],
        "hashtags": ["#musicanueva", "#canciondeldia"],
        "pov_texts": ["POV: entra el estribillo y todos cantan", "POV: tu canción en bucle toda la semana",
                      "POV: de vuelta a casa con los auriculares", "POV: tus amigos se saben la letra",
                      "POV: encontraste la canción del verano"],
    },
    "en": {
        "captions": ["this chorus lives in my head now", "volume up, no questions",
                     "send this to someone who needs it today", "song of the day, on repeat",
                     "save this, you'll need it"],
        "hashtags": ["#newmusic", "#nowplaying"],
        "pov_texts": ["POV: the chorus drops and everyone sings", "POV: this song has been on repeat all week",
                      "POV: walking home with headphones in", "POV: your friends know every word",
                      "POV: you found the song of the summer"],
    },
}


# ---------- utilitare ----------

def _plain(s):
    """Fără diacritice (ș, ț, ă, î, â și formele cu sedilă)."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c))


def _tag(s):
    """„Nume Artist” -> „#NumeArtist”: fără spații, diacritice, punctuație."""
    words = re.findall(r"[A-Za-z0-9]+", _plain(s))
    if not words:
        return ""
    return "#" + "".join(w[:1].upper() + w[1:] for w in words)


def _lang(language):
    code = (language or "").strip().lower().replace("_", "-").split("-")[0]
    return code if re.fullmatch(r"[a-z]{2,3}", code) else "en"


def _clean_list(items, limit, max_len):
    out = []
    for x in items or []:
        if not isinstance(x, str):
            continue
        x = " ".join(x.split())
        if not x:
            continue
        if len(x) > max_len:
            x = x[:max_len].rsplit(" ", 1)[0].rstrip(" ,.;:–-") or x[:max_len]
        if x not in out:
            out.append(x)
    return out[:limit]


def _hashtags(tags, artist, title, vibe, lang):
    """#Artist, #Titlu primele, apoi restul; 5–8 bucăți, fără dubluri."""
    out = []

    def add(t):
        t = (t or "").strip()
        if not t:
            return
        if not t.startswith("#"):
            t = "#" + t
        t = "#" + re.sub(r"[^A-Za-z0-9_]", "", _plain(t[1:]))
        if len(t) > 1 and t.lower() not in [o.lower() for o in out]:
            out.append(t)

    add(_tag(artist))
    add(_tag(title))
    for t in tags or []:
        add(t)
    add(vibe)
    for t in _BUILTIN.get(lang, _BUILTIN["en"])["hashtags"] + (["#muzica", "#fyp"] if lang == "ro" else ["#music", "#fyp"]):
        if len(out) >= 5:
            break
        add(t)
    return out[:8]


def _with_artist(caption, artist, title):
    """La rezervă: adaugă artistul și titlul, dacă există și încap."""
    who = " – ".join(x for x in (artist, title) if x)
    if not who:
        return caption
    full = "%s · %s" % (caption, who)
    return full if len(full) <= CAPTION_MAX else caption


# ---------- rezerva ----------

def _load_json(name):
    try:
        with open(ASSETS / name, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def fallback(language, vibe=None, artist="", title=""):
    lang = _lang(language)
    vibe = vibe if vibe in VIBES else "party"
    caps, tags, povs = [], [], []

    fc = _load_json("fallback_captions.json")
    if fc:
        block = (fc.get(lang) or {}).get(vibe) or {}
        caps = block.get("captions") or []
        tags = block.get("hashtags") or []
    pt = _load_json("pov_texts.json")
    if pt:
        povs = (pt.get(lang) or {}).get(vibe) or []

    builtin = _BUILTIN.get(lang, _BUILTIN["en"])
    caps = _clean_list(caps, 5, CAPTION_MAX) or list(builtin["captions"])
    povs = _clean_list(povs, 5, POV_MAX) or list(builtin["pov_texts"])
    caps = [_with_artist(c, artist, title) for c in caps]
    return {
        "vibe": vibe,
        "captions": caps,
        "hashtags": _hashtags(tags, artist, title, vibe, lang),
        "pov_texts": povs,
        "source": "fallback",
    }


# ---------- Claude API ----------

def _prompt(lyrics_text, lang, vibe, artist, title):
    lang_name = LANGUAGE_NAMES.get(lang, f"limba cu codul ISO {lang}")
    general = _BUILTIN.get(lang, _BUILTIN["en"])["hashtags"][0]
    lines = [
        "Ești social media manager la o casă de discuri. Scrii texte pentru clipuri verticale "
        "(TikTok, Instagram Reels) care promovează o piesă.",
        "",
        "Artist: %s" % (artist or "(necunoscut)"),
        "Titlu: %s" % (title or "(necunoscut)"),
        "Limba textelor: %s (TOATE textele în limba asta)." % lang_name,
    ]
    if vibe:
        lines.append("Vibe: %s" % vibe)
    if lyrics_text and lyrics_text.strip():
        lines += ["", "Versurile momentelor alese:", lyrics_text.strip()[:3000]]
    else:
        lines += ["", "Piesa nu are versuri (instrumental). Scrie pe baza artistului, titlului și vibe-ului."]
    lines += [
        "",
        "Răspunde DOAR cu un obiect JSON, fără alt text, cu cheile:",
    ]
    if not vibe:
        lines.append('- "vibe": unul dintre %s, cel care se potrivește piesei;' % ", ".join(VIBES))
    lines += [
        '- "captions": 5 descrieri de postare, fiecare de maximum %d de caractere, naturale, '
        "fără clișee; includ artistul și titlul dacă le știi;" % CAPTION_MAX,
        '- "hashtags": 5–8 hashtag-uri: #NumeArtist și #TitluPiesa (fără spații și fără diacritice), '
        "vibe-ul, plus 2–4 generale potrivite limbii%s;" %
        (f" (de exemplu {general})" if lang in _BUILTIN else ""),
        '- "pov_texts": 5 texte POV, fiecare începe cu „POV:” și are maximum %d de caractere, '
        "fără emoji." % POV_MAX,
        "Nu folosi cuvintele „viral” sau „AI”.",
    ]
    return "\n".join(lines)


def _parse(text):
    text = (text or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        text = text[a:b + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("răspunsul nu e un obiect JSON")
    return data


def _ask_claude(prompt):
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("lipsește ANTHROPIC_API_KEY")
    import anthropic

    client = anthropic.Anthropic(timeout=TIMEOUT, max_retries=0)
    deadline = time.monotonic() + TIMEOUT
    last = None
    for _ in range(2):  # a doua încercare folosește timpul rămas
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("bugetul pentru caption-uri a expirat")
        msg = client.messages.create(
            timeout=remaining,
            model=os.getenv("ANTHROPIC_MODEL", MODEL),
            max_tokens=1500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(getattr(b, "text", "") for b in msg.content)
        try:
            return _parse(text)
        except ValueError as e:  # json.JSONDecodeError e tot ValueError
            last = e
    raise last


def make_captions(lyrics_text, language, vibe=None, artist="", title=""):
    artist, title = (artist or "").strip(), (title or "").strip()
    lang = _lang(language)
    given = vibe if vibe in VIBES else None
    try:
        data = _ask_claude(_prompt(lyrics_text, lang, given, artist, title))
        chosen = given or (str(data.get("vibe", "")).strip().lower() or None)
        if chosen not in VIBES:
            chosen = "party"
        caps = _clean_list(data.get("captions"), 5, CAPTION_MAX)
        povs = _clean_list(data.get("pov_texts"), 5, POV_MAX)
        if len(caps) < 3 or len(povs) < 3:
            raise ValueError("prea puține texte în răspuns")
        if lang in _BUILTIN:
            backup = fallback(lang, chosen, artist, title)
            caps += [c for c in backup["captions"] if c not in caps][: 5 - len(caps)]
            povs += [p for p in backup["pov_texts"] if p not in povs][: 5 - len(povs)]
        return {
            "vibe": chosen,
            "captions": caps,
            "hashtags": _hashtags(data.get("hashtags"), artist, title, chosen, lang),
            "pov_texts": povs,
            "source": "api",
        }
    except Exception as e:  # fără internet, fără credit, timeout, JSON greșit
        print("[captions] fallback:", type(e).__name__, ascii(str(e)))
        result = fallback(lang, given, artist, title)
        status = getattr(e, "status_code", None)
        if not os.environ.get("ANTHROPIC_API_KEY"):
            result["warning"] = "Caption-uri de rezervă: cheia Claude nu este configurată."
        elif status in (401, 403):
            result["warning"] = "Caption-uri de rezervă: Claude a refuzat accesul."
        elif isinstance(e, TimeoutError) or type(e).__name__ == "APITimeoutError":
            result["warning"] = f"Caption-uri de rezervă: Claude a depășit limita de {TIMEOUT} s."
        elif status == 429:
            result["warning"] = "Caption-uri de rezervă: Claude a limitat solicitările."
        else:
            result["warning"] = "Caption-uri de rezervă: Claude nu a furnizat un rezultat utilizabil."
        return result


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    res = make_captions("te iau și fug departe, noaptea asta e a noastră", "ro",
                        None, "Nume Artist", "Noaptea asta")
    print(json.dumps(res, ensure_ascii=False, indent=2))
