"""Scene-local subject evidence for illustrative video searches."""
from dataclasses import dataclass
import re
import json
import os
from pathlib import Path


@dataclass(frozen=True)
class SubjectPlan:
    subject: str
    scene_reference: str
    relationship: str = "literal"
    source_reference: str = ""


class VisualPlanError(ValueError):
    def __init__(self, scene, subject, tokens, evidence_scope, reason):
        self.scene, self.subject, self.tokens = scene, subject, tuple(tokens)
        self.evidence_scope, self.reason = evidence_scope, reason
        super().__init__(f"Scene {scene} visual subject {subject!r}: {reason}; tokens={list(tokens)!r}; evidence={evidence_scope}")


def allowed_visual_words(text, limit=12):
    """Return ordered literal candidate words; these are not a semantic approval."""
    from tools.evening_render import concrete_query_tokens
    stop = {'the', 'and', 'for', 'with', 'from', 'showing', 'shows', 'using', 'video',
            'that', 'this', 'these', 'those', 'their', 'there', 'when', 'where', 'what',
            'will', 'would', 'could', 'should', 'have', 'has', 'had', 'was', 'were',
            'are', 'been', 'being', 'into', 'onto', 'than', 'then', 'while', 'they',
            'its', 'his', 'her', 'our', 'you', 'your', 'but', 'not', 'about', 'after',
            'before', 'also', 'more', 'most', 'some', 'can', 'may', 'new', 'now',
            'how', 'why', 'which', 'each', 'other', 'over', 'through', 'says', 'said',
            'saying', 'show', 'shows', 'begins', 'begin', 'went', 'made', 'makes',
            'used', 'use', 'only', 'all', 'any', 'text', 'code', 'data', 'system', 'ban',
            'first', 'second', 'third', 'early', 'later', 'one', 'two', 'three', 'many',
            'every', 'another', 'such', 'same', 'different', 'often', 'usually', 'just',
            'able', 'possible', 'important', 'well', 'still', 'across', 'between', 'without'}
    result = []
    for word in concrete_query_tokens(text):
        if word not in stop and word not in result:
            result.append(word)
            if len(result) == limit:
                break
    return result


def subject_defect(error, allowed_words, rule):
    return {'reason': error.reason, 'rejected_subject': error.subject,
            'rejected_tokens': list(error.tokens), 'rule': rule, 'allowed_words': allowed_words}


def save_visual_diagnostic(folder, name, data):
    run = re.sub(r'[^A-Za-z0-9_-]', '_', os.getenv('GITHUB_RUN_ID', 'local'))
    directory = Path(folder) / 'visual_diagnostics' / run
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    # Preserve earlier checkpoint evidence if this same run resumes.
    index = 1
    while path.exists():
        path = directory / f'{Path(name).stem}_{index}.json'
        index += 1
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return path


def domain_browser_plan(scene_text, source_text, contract):
    """Map a named browser in the shot to a DNS scene, without requiring UI text."""
    if (re.search(r"\b(?:dns|domain|internet|web|website|name|ip address)\b", scene_text, re.I)
            and re.search(r"\b(?:domain name system|dns)\b", source_text, re.I)
            and re.search(r"\b(?:browser|webpage|web page|website|web address|domain name)\b", contract, re.I)):
        return SubjectPlan("web browser", scene_text, "illustrative browser for domain naming", source_text)
    return None
