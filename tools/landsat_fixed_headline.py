"""Fixed, source-checked Landsat headline paired with a fresh exact NASA passage.

This never decides whether an arbitrary title is supported. No fuzzy matches,
caller-supplied mappings, or approval for publishing are produced here.
"""
from __future__ import annotations

from tools.post_contract import require_headline

FORMAT = 'landsat-fixed-nasa-passage-v1'
HEADLINE = "Landsat 1's backup scanner became its main instrument."
PUBLISHER = 'NASA Science'
URL = 'https://science.nasa.gov/mission/landsat-1/'
# Source-verified Dec. 21. The NASA page identifies Landsat 1 in the same
# overview and names the MSS as its experimental secondary instrument.
PASSAGE = 'The MSS instrument\u2014an experimental, secondary instrument\u2014became the primary instrument.'


def tracked_episode(episode):
    return (episode.get('id') == 'archive-preview-landsat-1'
            and episode.get('archive_preview', {}).get('id') == 'landsat-1'
            and episode.get('source') == {'name': PUBLISHER, 'url': URL})


def bind(title, episode, *, source_reader=None):
    if title != HEADLINE or not tracked_episode(episode):
        raise ValueError('Only the fixed source-reviewed Landsat headline is eligible')
    if source_reader is None:
        from tools.post_evidence import historical_source
        source_reader = lambda source: historical_source(source, exact_url=True)
    source = source_reader({'name': PUBLISHER, 'url': URL})
    text = source.get('text')
    if (source.get('publisher') != PUBLISHER or source.get('url') != URL
            or not isinstance(text, str) or not 40 < len(text) <= 24000
            or 'Landsat 1' not in text or 'Multispectral Scanner System (MSS)' not in text
            or PASSAGE not in text):
        raise ValueError('Fresh NASA mission text does not contain the exact fixed Landsat evidence')
    return require_headline({'text': HEADLINE, 'reviewed': True, 'model': None,
                             'method': FORMAT, 'evidence': [{'publisher': PUBLISHER,
                             'url': URL, 'passage': PASSAGE, 'source_text': text}]})


def require_fresh(claim, episode, *, source_reader=None):
    if not isinstance(claim, dict):
        raise ValueError('Missing fixed Landsat headline evidence')
    actual = bind(claim.get('text'), episode, source_reader=source_reader)
    # Treat the receiver lookup as fresh, independent corroboration, not an
    # obligation for the owning source to keep unrelated page copy unchanged.
    expected = actual['evidence'][0]
    evidence = claim.get('evidence')
    if (set(claim) != set(actual) or claim.get('method') != FORMAT or claim.get('model') is not None
            or not isinstance(evidence, list) or len(evidence) != 1 or not isinstance(evidence[0], dict)
            or set(evidence[0]) != set(expected)
            or any(evidence[0].get(k) != expected[k] for k in ('publisher','url','passage'))):
        raise ValueError('Landsat headline receipt does not match the pinned source passage')
    return require_headline(claim)
