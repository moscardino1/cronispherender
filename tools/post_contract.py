"""One caption skeleton and stored headline evidence for every lane."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from tools.brand import first_sentence


def require_distinct_why(fact, why):
    """Reject a paraphrase that mostly repeats the preceding caption paragraph."""
    def tokens(value):
        return re.findall(r"\w+", str(value).casefold())
    previous, candidate = tokens(fact), tokens(why)
    if not previous or not candidate:
        raise ValueError("Caption needs a distinct why-it-matters sentence")
    matches = sum(block.size for block in SequenceMatcher(None, candidate, previous, autojunk=False).get_matching_blocks())
    if matches / len(candidate) > .70:
        raise ValueError("Why-it-matters repeats the previous fact paragraph; generate a distinct supported consequence")
    # Detect a repeated individual sentence even when the paragraph contains
    # other sentences and the rewrite adds a few extra words.
    from tools.spoken_text import complete_sentences
    stop = {"a", "an", "and", "are", "as", "at", "by", "for", "from", "his", "in", "is", "it", "of", "on", "or", "still", "the", "to", "was", "with"}
    aliases = {"merge": "show", "merg": "show", "combine": "show", "combin": "show", "display": "show"}
    def meaningful(text):
        result = set()
        for word in tokens(text):
            if word in stop:
                continue
            stem = word[:-1] if len(word) > 3 and word.endswith("s") else word
            result.add(aliases.get(stem, stem))
        return result
    new = meaningful(why)
    for sentence in complete_sentences(fact):
        old = meaningful(sentence)
        shared = new & old
        if len(shared) >= 4 and len(shared) / min(len(new), len(old)) > .70:
            raise ValueError("Why-it-matters repeats the previous fact paragraph; generate a distinct supported consequence")


def require_unique_content(blocks):
    normalized = [" ".join(re.findall(r"\w+", str(block).casefold())) for block in blocks]
    if any(not text for text in normalized) or len(normalized) != len(set(normalized)):
        raise ValueError("Caption contains duplicate content paragraphs")


CAPTION_FALLBACK_EDITIONS = frozenset({"daily_news", "tech_files", "tech_backup"})


def omits_caption_why(script, edition):
    return (
        edition in CAPTION_FALLBACK_EDITIONS
        and script.get("caption_fallback") in ("attribution", "repeats_paragraph", "empty")
        and script.get("caption") == script.get("why_it_matters") == ""
    )


def caption(hook, facts, why, question, publishers, *, marker="", credits=(), omit_why=False):
    facts = [re.sub(r"\s+", " ", fact).strip() for fact in facts if str(fact).strip()]
    spoken_hook = hook.strip().splitlines()[-1]
    if facts and facts[0].startswith(spoken_hook):
        facts[0] = facts[0][len(spoken_hook):].strip()
        facts = [fact for fact in facts if fact]
    if len(facts) < 3:
        from tools.spoken_text import complete_sentences
        sentences = complete_sentences(" ".join(facts))
        if len(sentences) >= 3:
            cuts = [0, len(sentences) // 3, 2 * len(sentences) // 3, len(sentences)]
            facts = [" ".join(sentences[cuts[i]:cuts[i+1]]) for i in range(3)]
    if len(facts) == 3:
        pass
    elif len(facts) >= 4:
        facts = facts[:3] + [" ".join(facts[3:])]
    else:
        raise ValueError("Caption needs three or four short fact paragraphs")
    question = question.strip()
    if not question.endswith("?"):
        raise ValueError("Caption needs one direct viewer question")
    names = list(dict.fromkeys(name.strip() for name in publishers if name.strip()))
    if not names or (not omit_why and not why.strip()):
        raise ValueError("Caption requires stored publishers and a why-it-matters line")
    content = [hook.strip(), *facts]
    lines = content.copy()
    if not omit_why:
        require_distinct_why(facts[-1], why)
        content.append(why.strip())
        lines.append("Why it matters: " + why.strip())
    require_unique_content(content)
    if marker:
        lines.append(marker)
    lines += [line for line in credits if str(line).strip()]
    lines += [question, "Source: " + "; ".join(names)]
    result = "\n\n".join(lines)
    if len(result) > 2200:
        raise ValueError("Complete caption exceeds Instagram's limit; do not truncate evidence or the ending")
    return result


def require_caption(text, *, publishers=None):
    blocks = text.strip().split("\n\n")
    why = next((i for i, block in enumerate(blocks) if block.startswith("Why it matters: ")), -1)
    if (not 7 <= len(blocks) or not blocks[-2].endswith("?") or not blocks[-1].startswith("Source: ")
            or why not in (4, 5)):
        raise ValueError("Caption must end with a viewer question and verified Source line")
    require_distinct_why(blocks[why - 1], blocks[why][len("Why it matters: "):])
    require_unique_content([*blocks[:why], blocks[why][len("Why it matters: "):]])
    if publishers is not None:
        expected = "Source: " + "; ".join(dict.fromkeys(publishers))
        if blocks[-1] != expected:
            raise ValueError("Caption publisher differs from the stored verified sources")


def news_headline(script):
    title = (script["title"] if script.get("cover_headline_version") == "reviewed_short_v1"
             else first_sentence(script["scenes"][0]["narration"]))
    refs = script["scenes"][0].get("evidence", [])
    evidence = []
    for ref in refs:
        source = next((source for source in script["sources"] if source["id"] == ref["source_id"]), None)
        if source and ref.get("quote") and ref["quote"] in source["text"]:
            evidence.append({"publisher": source["newsroom"], "url": source["url"],
                             "passage": ref["quote"], "source_text": source["text"]})
    return {"text": title, "evidence": evidence, "reviewed": script.get("fact_review", {}).get("supported") is True}


def require_headline(claim):
    if not claim or claim.get("reviewed") is not True or not claim.get("text") or not claim.get("evidence"):
        raise ValueError("Headline has no reviewed, stored source passage")
    for ref in claim["evidence"]:
        if (not all(ref.get(key) for key in ("publisher", "url", "passage", "source_text"))
                or not ref["url"].startswith("https://") or len(ref["passage"].split()) < 5
                or ref["passage"] not in ref["source_text"]):
            raise ValueError("Headline passage is missing from its stored verified source")
    return claim
