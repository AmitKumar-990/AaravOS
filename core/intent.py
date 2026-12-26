"""Conservative local grammar. Unknown or compound requests retain planning."""

from datetime import datetime
import re
from .identity import human_name
from .store import Store
import json
import unicodedata


def conversational(value: str) -> bool:
    text = value.strip().casefold().rstrip("!?.।")
    if len(text) > 480 or "\n" in text:
        return False
    return bool(
        re.fullmatch(
            r"(?:hi|hey|hello|namaste|नमस्ते|good (?:morning|evening)|thanks|thank you|how are you|kaise ho)(?:,? (?:aarav|आरव))?|(?:what is|what are|explain|why is|how does|tell me about|समझाओ|क्या है) [^;]+",
            text,
        )
        and not re.search(
            r"\b(?:open|launch|run|send|search|create|delete|then|browse|type|install|build|execute|and)\b",
            text,
        )
    )


def resolve(store: Store, session: str, raw: str, last=None) -> tuple[str, str]:
    normalized = " ".join(unicodedata.normalize("NFKC", raw).split()).strip("?!.,। ")
    clean = re.sub(
        r"(?i)^(?:(?:hi|hello|hey|namaste|नमस्ते)[,\s!.]+)?(?:(?:aarav|आरव)[,\s!.]+)?(?:please\s+)?",
        "",
        normalized,
    )
    text = clean.casefold().replace("’", "'")
    text = re.sub(r"^(?:could|can|would) you (?:please )?", "", text)
    text = re.sub(r" please$", "", text)
    from .browser import NAVIGATION, urls

    navigation = {
        "read that article": "read that website",
        "read this website": "read that website",
        "read the page": "read that website",
        "close this tab": "close tab",
        "switch tabs": "next tab",
        "scroll down a little": "scroll down",
        "scroll up a little": "scroll up",
    }.get(text, text)
    if navigation in NAVIGATION:
        return "reading-tab", navigation
    if clean.lower().startswith("open https://"):
        return "browse", urls(clean[5:])[0]
    if text in ("open youtube", "open youtube music"):
        return "public-site", "https://music.youtube.com/" if text.endswith(
            "music"
        ) else "https://www.youtube.com/"
    config = re.fullmatch(
        r"(?:open |show |turn (?:on|off) |change |set )?(windows settings|wi-?fi|bluetooth|mobile hotspot|hotspot|brightness|display|sound)(?: settings| on| off| to \d{1,3}%?)?",
        text,
    )
    if config:
        page = {
            "windows settings": "",
            "wifi": "network-wifi",
            "wi-fi": "network-wifi",
            "bluetooth": "bluetooth",
            "mobile hotspot": "network-mobilehotspot",
            "hotspot": "network-mobilehotspot",
            "brightness": "display",
            "display": "display",
            "sound": "sound",
        }[config[1]]
        return "settings-page", "ms-settings:" + page
    if text in ("volume up", "turn up the volume", "increase volume", "louder"):
        return "volume", "+5"
    if text in ("volume down", "turn down the volume", "decrease volume", "quieter"):
        return "volume", "-5"
    if text in (
        "mute",
        "unmute",
        "mute audio",
        "unmute audio",
        "mute system volume",
        "unmute system volume",
    ):
        return "audio-mute", text.split()[0]
    if text in ("what's my battery level", "battery status", "battery percentage", "check battery"):
        import psutil

        battery = psutil.sensors_battery()
        return "answer", (
            "I can't read a battery on this computer."
            if not battery
            else f"Battery is at {battery.percent:.0f} percent. "
            + ("Plugged in." if battery.power_plugged else "Running on battery.")
        )
    if text in ("open python website", "open the official python website", "open python.org"):
        return "browse", "https://www.python.org/"
    if text in ("open wikipedia", "open wikipedia home"):
        return "browse", "https://en.wikipedia.org/wiki/Main_Page"
    folder = re.fullmatch(
        r"(?i)(?:create|make) (?:a )?folder (?:named |called )?([a-z0-9_-]{1,48})", clean
    )
    if folder:
        return "mkdir", folder[1]
    file = r"([a-zA-Z0-9_/-]+\.[a-zA-Z0-9]{1,6})"
    single = re.fullmatch(r"(?i)(delete|remove|restore|open) (?:the )?(?:file )?" + file, clean)
    if single and single[2].lower().endswith(
        (".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv")
    ):
        return {
            "delete": "trash",
            "remove": "trash",
            "restore": "recover-file",
            "open": "open-document",
        }[single[1].lower()], single[2]
    personal = re.fullmatch(r"(?i)(?:find|locate) my ([\w -]{1,60})", clean)
    if personal:
        return "find", personal[1]
    operation = re.fullmatch(r"(?i)(copy|move|rename) (?:file )?" + file + " to " + file, clean)
    if operation:
        return ("copy" if operation[1].lower() == "copy" else "move"), operation[
            2
        ] + "\n" + operation[3]
    document = re.fullmatch(r"(?i)(?:read|show|preview) (?:the )?(?:file )?" + file, clean)
    if document:
        return (
            "preview"
            if document[1].lower().endswith((".docx", ".pdf", ".xlsx", ".pptx"))
            else "read"
        ), document[1]
    creation = re.fullmatch(
        r"(?i)(create|edit|replace) (?:a )?(?:file )?"
        + file
        + r" (?:containing|with(?: text)?) (.+)",
        raw.strip(),
    )
    if creation:
        return ("create" if creation[1].lower() == "create" else "edit"), creation[
            2
        ] + "\n" + creation[3]
    find = re.fullmatch(
        r"(?i)(?:find|locate|search for) (?:my |the )?file (?:named )?([a-z0-9_. -]{1,80})", clean
    )
    if find:
        return "find", find[1]
    save = re.fullmatch(
        r"(?i)(?:(?:save|remember|set|change) (?:that )?my (?:preferred )?name (?:as|to|is)|my name is|call me)\s+([^\W\d_]{1,40}(?:[ '-][^\W\d_]{1,40}){0,3})",
        clean,
    )
    if save and not re.search(r"(?i)\b(?:and|then|or|please)\b", save[1]):
        return "save-name", save[1]
    if text in (
        "tell me about yourself",
        "introduce yourself",
        "apne baare mein batao",
        "अपने बारे में बताओ",
    ):
        text = (
            "tum kaun ho"
            if text.startswith("apne")
            else "आप कौन हैं"
            if text.startswith("अपने")
            else "who are you"
        )
    if text in ("do you remember me", "what do you call me", "who am i"):
        text = "what is my name"
    if text == "tumhara naam kya hai":
        return "answer", "Mera naam Aarav hai. Main AaravOS ka desktop assistant hoon."
    if text in {"tum kya kya kar sakte ho", "what can you do", "तुम क्या कर सकते हो"}:
        if text.startswith("tum"):
            return (
                "answer",
                "Main apps khol sakta hoon, volume badal sakta hoon aur files aur coding mein madad kar sakta hoon. Desktop actions ke liye aapki permission chahiye.",
            )
        if text.startswith("तुम"):
            return (
                "answer",
                "मैं आपकी अनुमति से ऐप खोल सकता हूँ, आवाज़ बदल सकता हूँ और फ़ाइलों व कोड में मदद कर सकता हूँ।",
            )
        return (
            "answer",
            "I can open supported apps, adjust volume, help with workspace files and check code, subject to your permissions.",
        )
    if text in {
        "who are you",
        "what is your name",
        "what's your name",
        "tum kaun ho",
        "आप कौन हैं",
        "तुम कौन हो",
    }:
        if text.startswith(("आप", "तुम")):
            return "answer", "मैं आरव हूँ, AaravOS का डेस्कटॉप सहायक।"
        if text.startswith("tum"):
            return "answer", "Main Aarav hoon, AaravOS ka desktop assistant."
        return "answer", "I'm Aarav, your AaravOS desktop assistant."
    if text in {"what's my name", "what is my name", "mera naam kya hai", "मेरा नाम क्या है"}:
        prefs = store.db.execute(
            "SELECT rowid AS source,role,body FROM messages WHERE session=? AND role='preference' ORDER BY rowid DESC LIMIT 20",
            (session,),
        )
        name = human_name("Recent messages: " + json.dumps([dict(r) for r in prefs]))
        if text.startswith("मेरा"):
            return "answer", f"आपका नाम {name} है।" if name else "इस सत्र में आपका नाम सहेजा नहीं गया है।"
        if text.startswith("mera"):
            return (
                "answer",
                f"Aapka naam {name} hai." if name else "Is session mein aapka naam saved nahi hai.",
            )
        return (
            "answer",
            f"Your preferred name is {name}."
            if name
            else "I don't have a preferred name saved in this session.",
        )
    if text in {"what time is it", "current time", "today's date", "what is today's date"}:
        return "answer", datetime.now().strftime("%A, %d %B %Y · %H:%M:%S")
    search = re.fullmatch(
        r"(?i)(?:search (?:the )?(?:internet|web) for|search for|look up) (.{1,245})", clean
    )
    if search:
        query = search[1]
        if re.fullmatch(r"(?:the )?(?:best )?(?:free )?python tutorials?", query, re.I):
            return "web-search", query
        return "research", query
    quoted = re.fullmatch(
        r"""open notepad and type (?:"([^"]+)"|'([^']+)'|\u201c([^\u201d]+)\u201d)[.!?]?""",
        raw.strip(),
        re.IGNORECASE,
    )
    if quoted:
        line = next(group for group in quoted.groups() if group)
        if line.strip() and line.isprintable() and len(line) <= 256:
            return "notepad-text", line
    note = re.fullmatch(r"open notepad and type (.{1,256})", raw.strip(), re.IGNORECASE)
    if note and note[1].isprintable() and not re.search(r"(?i)\b(?:then|and)\b", note[1]):
        line = note[1]
        if len(line) >= 2 and (line[0], line[-1]) in [('"', '"'), ("'", "'"), ("“", "”")]:
            line = line[1:-1]
        return "notepad-text", line
    from .lifecycle import command

    window_action = command(text, last)
    if window_action:
        return window_action
    match = re.fullmatch(
        r"(?:set |increase |decrease )?(?:system )?volume (?:to )?(100|[1-9]?\d)\s*(?:%|percent)",
        text,
    )
    if match:
        return "volume", match[1] + "%"
    return "chat", raw
