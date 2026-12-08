"""Check that an explicitly credited claim appears near its speaker in the reports."""

import math
import re

from tools.daily_news_sources import ignored_words
from tools.spoken_text import complete_sentences

GROUPS = r"analysts|experts|regulators|officials|lawmakers|critics|researchers|investors|sources|authorities"
CAPITALIZED = r"[A-Z][A-Za-z]*(?:[-'][A-Z][A-Za-z]*)*"
JOINERS = {"of", "and", "for", "the"}
NAME = rf"{CAPITALIZED}(?: (?:{CAPITALIZED}|of|and|for|the)){{0,4}}"
ATTRIBUTEE = rf"(?P<who>(?:(?:{CAPITALIZED})['’]s )?{NAME}|(?i:{GROUPS}))"
SPEECH = (r"said|says|say|noted|notes|warned|warns|argued|argues|claimed|claims|stated|states|told|expects"
          r"|expected|estimates|estimated|believes|called|calls|described|confirmed|denied|alleged"
          r"|alleges|found|reported|reports|announced|flagged")
ATTRIBUTIONS = tuple(map(re.compile, (
    rf"\b(?i:according to (?:the )?){ATTRIBUTEE}\b",
    rf"\b(?i:(?:a |an |the )?(?:concern|warning|claim|finding|estimate|view|statement|plan|forecast|conclusion|assessment)"
    rf" (?:noted|raised|voiced|expressed|issued|made|stated|shared|flagged) by (?:the )?){ATTRIBUTEE}\b",
    rf"\b{ATTRIBUTEE}(?:['’]s)? (?i:{SPEECH})\b",
    rf"\b(?i:(?:according to|say|says|said|warn|warns|warned) (?:the )?(?P<who>{GROUPS}))\b",
)))
CONSEQUENCE = re.compile(
    r"\b(?:could|may|might|will|would|can|likely to|set to|poised to)\s+(?:\w+\s+){0,2}?"
    r"(?P<verb>impact|affect|disrupt|slow|hurt|delay|threaten|raise|lower|cut|harm|boost|drive|trigger|worsen"
    r"|deepen|constrain|shape|reshape|curb|limit|squeeze|weaken|strengthen)\w*"
    r"|\b(?P<explain>show(?:s|ed)?|highlight\w*|signal\w*|suggest\w*) how\b"
    r"|\b(?P<lead>lead)(?:s|ing)? to\b|\b(?P<result>result)(?:s|ing)? in\b", re.I)
SUBJECT_WORD = re.compile(r"[a-z]{3,}")
NON_NAMES = {"i", "you", "he", "she", "it", "we", "they", "company", "report"}
STRUCTURAL_NAMES = {"general", "department", "administration", "regulation", "commission",
                    "committee", "agency", "office", "market", "court", "government"}
NAME_SPAN = re.compile(rf"(?=\b({NAME})\b)")


def _name(value):
    value = re.sub(r"^the\s+", "", value.strip(), flags=re.I)
    value = re.sub(rf"^{CAPITALIZED}['’]s ", "", value)
    return " ".join(value.split())


def _initials(name):
    words = [word for word in name.split() if word[0].isupper() and word.casefold() not in JOINERS]
    return "".join(word[0] for word in words) if len(words) >= 2 else ""


def _alias_pattern(name):
    aliases = {name}
    if initials := _initials(name):
        aliases.add(initials)
    if name.casefold() in {"attorney general", "ag"}:
        aliases.update({"Attorney General", "AG"})
    last = name.split()[-1]
    if name.count(" ") == 1 and last.isalpha() and last.casefold() not in STRUCTURAL_NAMES:
        aliases.add(last)
    return re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(aliases))) + r")\b", re.I)


def _matches_name(sentence, name, aliases):
    if aliases.search(sentence):
        return True
    # An attribution may use an acronym that the article always spells out.
    if name.isupper() and 2 <= len(name) <= 5:
        for match in NAME_SPAN.finditer(sentence):
            parts = match[1].split()
            if any(_initials(" ".join(parts[:end])) == name for end in range(2, len(parts) + 1)):
                return True
    return False


def _stem(word):
    return re.sub(r"(?:ing|ed|es|s)$", "", word) if re.search(r"^.{3,}(?:ing|ed|es|s)$", word) else word


def _tokens(text, ignored):
    return {_stem(word) for word in SUBJECT_WORD.findall(text.lower()) if word not in ignored}


def _consequences(text):
    return {re.sub(r"(?:ing|ed|es|s|e)$", "", match[match.lastgroup].lower())
            for match in CONSEQUENCE.finditer(text)}


def attribution_defects(text, sources):
    if not isinstance(text, str) or not text.strip():
        return []
    reports = [source for source in sources if isinstance(source, dict)] if isinstance(sources, (list, tuple)) else []
    newsrooms = {value.casefold() for source in reports if isinstance(value := source.get("newsroom"), str)}
    windows = [complete_sentences(value) or [value] for source in reports
               if isinstance(value := source.get("text"), str) and value.strip()]
    defects = []
    ignored = ignored_words()
    for sentence in complete_sentences(text) or [text.strip()]:
        seen = set()
        for pattern in ATTRIBUTIONS:
            for match in pattern.finditer(sentence):
                raw_name = match["who"]
                name = _name(raw_name)
                key = name.casefold()
                if not key or key in seen or key in NON_NAMES or key in newsrooms:
                    continue
                seen.add(key)
                claim = sentence[:match.start()] + " " + sentence[match.end():]
                claim_tokens = _tokens(claim, ignored) - _tokens(raw_name, ignored)
                aliases = _alias_pattern(name)
                qualifying = [s + " " + " ".join(report[i + 1:i + 2]) for report in windows
                              for i, s in enumerate(report) if _matches_name(s, name, aliases)]
                if not qualifying:
                    error = f"Attributed to {raw_name}, who is not named in the reports."
                elif len(claim_tokens) >= 4 and not any(
                        len(claim_tokens & _tokens(window, ignored)) >= max(2, math.ceil(.4 * len(claim_tokens)))
                        for window in qualifying):
                    error = f"Claim attributed to {raw_name} is not what the reports attribute to {raw_name}."
                elif (consequences := _consequences(claim)) and not any(
                        re.search(r"\b" + re.escape(stem) + r"\w*\b", window, re.I)
                        for stem in consequences for window in qualifying):
                    error = f"Consequence credited to {raw_name} does not appear in the reports."
                else:
                    continue
                defects.append(f'{error} Sentence: "{sentence}"')
    return defects
