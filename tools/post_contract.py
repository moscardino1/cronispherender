"""One caption skeleton and stored headline evidence for every lane."""
from __future__ import annotations

import re
from tools.brand import first_sentence


def caption(hook, facts, why, question, publishers, *, marker="", credits=()):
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
    if not names or not why.strip():
        raise ValueError("Caption requires stored publishers and a why-it-matters line")
    lines = [hook.strip(), *facts, "Why it matters: " + why.strip()]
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
