"""Is it really a Christmas episode?

A word isn't enough: "Santa Ana Street Fight" is Storage Wars, a trip to the North Pole is Avatar, and
MythBusters can talk about Christmas lights without it being a Christmas show. Each candidate gets a verdict:

- "yes": clearly Christmas (the title says so, or the story does and it first aired around Christmas).
- "maybe": one of the words is there, but nothing backs it up. Kept off the Christmas channels until you say.
- "": nothing to do with Christmas.

and the reason, in words, for the "What counts as Christmas" list on the 25 Days page.
"""
from __future__ import annotations

import re

_PLACES = (r"barbara|fe|monica|ana|anna|cruz|maria|rosa|clara|clarita|catalina|lucia|teresa|marta|rita|margarita|"
           r"paula|susanna|ynez|muerte|sangre|domingo|isabel|elena|marinella")
# In a title, these settle it.
_TITLE = re.compile(
    r"christmas(?! island)|\bx-?mas\b|chrismuk+ah|hanukk?ah|chanukk?ah|kwanzaa|festivus|"
    rf"\bsanta\b(?!\s+(?:{_PLACES})\b)(?!['’]s little helper)|\bsantas\b|\bclaus\b|\bkringle\b|mistletoe|"
    r"jingle bells?\b|\bho[ ,-]+ho[ ,-]+ho\b|\btwas the\b|silent night|holly[ -]jolly|deck the halls|navidad\b|"
    r"\bmerry \w+mas\b|holiday (?:special|episode|spectacular|party|in handcuffs)|grinch|nutcracker|"
    r"\btis the season|frosty the snowman|polar express", re.I)
# In a title, these might mean it: they need the story or the air date to agree.
_HINT = re.compile(r"\b(holidays?|elf|elves|scrooged?|snowm[ae]n|frosty|rudolph|stockings?|reindeers?|sleigh|"
                   r"gingerbread|jingle|winter wonderland|noel|yule|yuletide|north pole)\b", re.I)
# In the story, mentions that only look back, or name an object, don't count.
_ASIDE = re.compile(r"\b(?:last|after|since|like|past|previous|following) christmas\b|christmas in july|christmas island|"
                    r"christmas (?:lights?|turkey|sweater|album|cactus|jumper|bonus)\b|santa['’]?s little helper|"
                    r"\bwho stole christmas\b", re.I)
_MENTION = re.compile(r"christmas|\bxmas\b|\bsanta claus\b|hanukk?ah|chanukk?ah|kwanzaa", re.I)
_STORY = re.compile(
    r"christmas[- ]?(?:eve|day|time|part(?:y|ies)|pageant|play|special|spirit|shopping|presents?|gifts?|trees?|"
    r"holidays?|season|dinner|vacation|break|morning|story|celebrations?|decorations?|concert|lists?|wish(?:es)?|"
    r"miracle|show|parade|surprise|cards?|traditions?|toys?|plans?|caroling|rush)\b|"
    r"\b(?:for|at|during|before|on|to|save|saves|saving|ruins?|ruined|celebrat\w+|spend(?:s|ing)?|this|it['’]?s|first|"
    r"meaning of|without|hates?|loves?|cancel\w*|steals?|stealing|tough|perfect|best|worst|every|family|skip) "
    r"(?:a |the )?christmas\b|\bchristmas (?:is|comes|has|approaches|nears|with|together)\b|\bsanta claus\b|"
    r"hanukk?ah|chanukk?ah|kwanzaa", re.I)
_OTHER_HOLIDAY = re.compile(r"hallowe['’]?en|thanksgiving|\beaster\b|valentine|new year", re.I)
_EXTRAS = re.compile(r"best bits|\bbest of\b|clip show|bloopers?|outtakes|behind the scenes|making of|deleted scenes|"
                     r"featurette|gag reel|top (?:ten|10)\b", re.I)
# Nothing without one of these is worth a closer look (most episodes: a scan has thousands to get through).
_ANY = ("christmas", "xmas", "x-mas", "chrismuk", "hanuk", "hannuk", "hanukk", "chanuk", "kwanzaa", "festivus", "santa",
        "claus", "kringle", "mistletoe", "jingle", "ho ho", "ho, ho", "ho-ho", "twas the", "silent night", "jolly",
        "deck the", "navidad", "merry ", "holiday", "grinch", "nutcracker", "tis the", "frosty", "polar express", "elf",
        "elves", "scrooge", "snowm", "rudolph", "stocking", "reindeer", "sleigh", "gingerbread", "winter wonder", "noel",
        "yule", "north pole")
_FACTUAL = {"documentary", "reality", "news", "talk", "talk show", "game show", "food", "home and garden", "travel",
            "sport", "sports"}


def in_season(date: str) -> bool | None:
    """Did it first air around Christmas (November 15 to January 5)? None when there's no date."""
    md = (date or "")[5:10]
    if not re.fullmatch(r"\d\d-\d\d", md):
        return None
    return md >= "11-15" or md <= "01-05"


def _day(date: str) -> str:
    names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]
    try:
        return f"{names[int(date[5:7]) - 1]} {int(date[8:10])}"
    except (ValueError, IndexError):
        return "on an unknown day"


def judge(title: str, summary: str = "", date: str = "", *, movie: bool = False, show: str = "", genres=(),
          words: list[str] | None = None) -> tuple[str, str]:
    """(verdict, why). `show` is the series' own title and summary: a word that belongs to the series (Scrooge in
    DuckTales) says nothing about one episode. `words` are the extra words from the Holidays page."""
    title, summary = title or "", summary or ""
    both = f"{title} {summary}".lower()
    if not words and not any(w in both for w in _ANY):
        return "", ""
    text = _ASIDE.sub(" ", summary)
    genres = {str(g).lower() for g in genres or ()}
    own = _own(words, title) or _own(words, summary or "")
    if own:
        return "yes", f"has your word “{own}”"
    other = _OTHER_HOLIDAY.search(title)
    m = _TITLE.search(title)
    if m:
        if other and not re.search(r"christmas", title, re.I):
            return "maybe", f"the title is about {other[0]}"
        if re.search(r"christmas in july", title, re.I) and not movie:
            return "maybe", "“Christmas in July”"
        parts = [p for p in re.split(r" [/&+] ", title) if p.strip()]
        if " / " in title and not all(_TITLE.search(p) for p in parts) and not in_season(date):
            return "maybe", "two episodes in one, and only one of them is Christmas"
        return "yes", f"“{m[0].strip()}” in the title"
    hints = [h for h in _HINT.findall(title) if not re.search(rf"\b{re.escape(h)}\b", show or "", re.I)]
    if not hints and not _MENTION.search(summary or ""):
        return "", ""
    if other:
        return "maybe", f"the title is about {other[0]}"
    if _EXTRAS.search(title):
        return "maybe", "looks like clips or an extra, not an episode"
    mentions, story, season = _MENTION.findall(text), _STORY.search(text), in_season(date)
    if hints:
        h = hints[0]
        if story:
            return "yes", f"“{h}” in the title, and the story is Christmas (“{story[0]}”)"
        if season and not movie and ("holiday" not in h.lower() or re.search(r"\bholiday", summary or "", re.I)):
            return "yes", f"“{h}” in the title, and it first aired {_day(date)}"
        return "maybe", f"“{h}” in the title, but nothing else says Christmas"
    if not story:
        return "maybe", "Christmas is only mentioned in passing"
    if movie and "horror" in genres:
        return "maybe", "a horror movie set at Christmas"
    if movie:
        return "yes", f"the story is set at Christmas (“{story[0]}”)"
    if genres & _FACTUAL:
        return "maybe", f"a {sorted(genres & _FACTUAL)[0]} show that mentions “{story[0]}”"
    if season is False and len(mentions) < 2:
        return "maybe", f"the description says “{story[0]}”, but it first aired {_day(date)}"
    if season:
        return "yes", f"the description says “{story[0]}”, and it first aired {_day(date)}"
    return "yes", f"the description says “{story[0]}”"


def _own(words, text: str) -> str:
    for w in words or ():
        w = w.strip()
        if w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text or "", re.I):
            return w
    return ""


_ADULT = {"tv-ma", "r", "nc-17", "x", "18", "18+"}


def adult(cat, item: dict) -> bool:
    """Rated for adults only: never stands in, or fills a gap, on ABC Family."""
    rating = item.get("rating") or cat.shows.get(item.get("show"), {}).get("rating") or ""
    return str(rating).strip().lower() in _ADULT
