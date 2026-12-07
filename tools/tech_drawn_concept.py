"""Source-checked, fixed visual beats for the Tech, Drawn encryption episode."""
import hashlib
import math
import re

from PIL import Image, ImageDraw

from tools.tech_drawn_authoring import (
    _author_plan, _build_fixture, _check_sources, anchor_index, normalized_words,
)
from tools.tech_drawn_render import (
    BG, BLUE, HEAT, MUTED, WHITE, _check_fixture, _check_provenance,
    blend, ease, font, phrase_time, rgb,
)

BEATS = ('message', 'key_algorithm', 'before_after', 'hard_problem', 'qubit_estimates', 'migrate')
CHIP_POOL = ('2048-BIT RSA', 'A BILLION PHYSICAL QUBITS', '20 MILLION PHYSICAL QUBITS',
             '1 MILLION NOISY QUBITS', 'ONE WEEK', '100 TO 1000 QUBITS')
PLAINTEXT = 'MEET ME AT 9'
KEY_A = '7305'
KEY_B = '7306'
CARD = '#101823'
HEX = '0123456789ABCDEF'


def validate_concept_plan(plan, topic):
    if not isinstance(plan, dict) or set(plan) != {'title', 'question', 'labels', 'scenes'}:
        raise ValueError('Invalid authored plan fields')
    title = plan['title']
    if plan['question'] != topic['question'] or not isinstance(title, str) or not title.strip():
        raise ValueError('Authored plan title or question is invalid')
    if not 3 <= len(title.split()) <= 24 or not title.strip().endswith(('.', '!', '?')):
        raise ValueError('Drawn cover requires a complete factual title of 3–24 words with final punctuation')
    labels = plan['labels']
    if (not isinstance(labels, list) or not 1 <= len(labels) <= 8
            or any(not isinstance(label, str) or not re.fullmatch(r'[A-Z]+(?: [A-Z]+){0,2}', label)
                   for label in labels) or len(labels) != len(set(labels))):
        raise ValueError('Scene labels must be an explicit enum of one to three uppercase words')
    scenes = plan['scenes']
    if not isinstance(scenes, list) or len(scenes) != len(BEATS):
        raise ValueError('Expected six concept scenes')
    for index, (scene, beat) in enumerate(zip(scenes, BEATS), 1):
        if (not isinstance(scene, dict) or set(scene) != {'id', 'narration', 'beat', 'label', 'phrase_anchor'}
                or type(scene['id']) is not int or scene['id'] != index or scene['beat'] != beat):
            raise ValueError('Invalid concept scene fields or beat order')
        if not isinstance(scene['narration'], str) or not scene['narration'].strip():
            raise ValueError('Missing scene narration')
        label, anchor = scene['label'], scene['phrase_anchor']
        if label == 'none':
            if anchor != '':
                raise ValueError('Unlabelled scene cannot carry an anchor')
        elif label not in labels:
            raise ValueError('Undeclared scene label')
        elif not isinstance(anchor, str):
            raise ValueError('Invalid phrase anchor')
        else:
            anchor_index(scene['narration'], anchor)
    if not 90 <= sum(len(scene['narration'].split()) for scene in scenes) <= 200:
        raise ValueError('Narration must contain 90–200 words')
    if '?' not in scenes[0]['narration']:
        raise ValueError('Opening scene must contain a hook question')
    if len(normalized_words(scenes[-1]['narration'])) < 5:
        raise ValueError('Final scene needs an answer clause')
    return plan


def _anchor_count(words, anchor):
    if not anchor:
        return 0
    return sum(words[i:i + len(anchor)] == anchor for i in range(len(words) - len(anchor) + 1))


def normalize_concept_plan(answer, topic):
    if not isinstance(answer, dict):
        return answer
    answer['question'] = topic['question']
    if isinstance(answer.get('title'), str):
        answer['title'] = answer['title'].strip()
    scenes, labels = answer.get('scenes'), answer.get('labels')
    if not isinstance(scenes, list) or not isinstance(labels, list):
        return answer
    used = set()
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        label, narration = scene.get('label'), scene.get('narration')
        if label == 'none':
            scene['phrase_anchor'] = ''
            continue
        if not isinstance(label, str) or label not in labels or not isinstance(narration, str):
            continue
        words = normalized_words(narration)
        anchor = scene.get('phrase_anchor')
        anchor_words = normalized_words(anchor) if isinstance(anchor, str) else []
        count = _anchor_count(words, anchor_words)
        if count != 1:
            alternatives = []
            if count > 1:
                # Check every candidate against the whole scene before using it.
                for length in range(len(anchor_words) - 1, 0, -1):
                    alternatives.extend((anchor_words[:length], anchor_words[-length:]))
            alternatives.append(normalized_words(label))
            repaired = next((part for part in alternatives if _anchor_count(words, part) == 1), None)
            if repaired:
                scene['phrase_anchor'] = ' '.join(repaired)
            else:
                scene.update(label='none', phrase_anchor='')
                continue
        used.add(label)
    kept = [label for label in labels if isinstance(label, str) and label in used]
    if kept and kept != labels:
        try:
            validate_concept_plan({**answer, 'labels': kept}, topic)
        except ValueError:
            pass
        else:
            answer['labels'] = kept
    return answer


def _normalized(text):
    return ' '.join(text.split()).casefold()


def validate_chip_pool(topic_or_data, source_texts):
    # Version 3 renders a fixed set of chips and carries no extra fixture fields.
    texts = tuple(map(_normalized, source_texts.values()))
    for chip in topic_or_data.get('chip_pool', CHIP_POOL):
        if not any(_normalized(chip) in text for text in texts):
            raise ValueError('Chip not found in source')


def author_concept(topic, sources, writer=None, reviewer=None):
    _check_sources(topic, sources)
    if tuple(map(_normalized, topic['chip_pool'])) != tuple(map(_normalized, CHIP_POOL)):
        raise ValueError('Catalog chip pool differs from the fixed encryption diagram')
    validate_chip_pool(topic, {source['url']: source['text'] for source in sources})
    system = (
        'Write a source-backed Tech, Drawn explainer, targeting 130–170 words across exactly six scenes. '
        'Return JSON with title, question, labels and scenes. Keep the supplied question exactly. Use a factual '
        '3–24 word title with final punctuation. Each scene contains exactly integer id, narration, beat, '
        'label, and phrase_anchor. Declare one to eight distinct labels of one to three uppercase A–Z words. '
        'Each scene uses one of these labels with an anchor occurring exactly once in that scene, or uses '
        'label none and an empty anchor. Never generate visual instructions. '
        'Use, in this order, message (spoken hook question and readable message), key_algorithm (key and '
        'algorithm scramble the demo), before_after (a one-digit key change alters the result), hard_problem '
        '(factoring and why a large enough quantum computer could break 2048-bit RSA), qubit_estimates '
        '(explain the estimates, use only numbers in the sources, and date the 100 to 1000 range to the '
        'May 2025 Google report and its relevant error rates), migrate (answer the question and explain '
        'NIST’s advice). Treat the example cipher as an illustration and make no security claim about it. '
        'Distinguish vulnerable public-key algorithms such as RSA from encryption in general. Never invent '
        'a fact or imply the estimates describe today’s measured capability. Say the Google result is theoretical. '
        'Do not use technical digits or the demo key values unless they occur in the supporting passages. '
        'Return exactly these top-level keys: title, question, labels, scenes. Never leave title empty; the '
        'title is one complete sentence of 3 to 24 words ending with a period, exclamation mark or question mark. '
        'Scene 1 narration must be a spoken hook that contains a question ending with a question mark. The '
        'final scene answers that question. The scenes list has exactly six items with the beats in the stated '
        'order, ids 1 to 6. phrase_anchor is one to three consecutive words copied exactly from that scene’s '
        'narration; they must appear exactly once in that scene; if unsure use label none and an empty phrase_anchor.'
    )
    request = {'topic': topic, 'sources': sources, 'beats': BEATS, 'diagram_chip_facts': CHIP_POOL,
               'required_keys': ['title', 'question', 'labels', 'scenes'],
               'scene_keys': ['id', 'narration', 'beat', 'label', 'phrase_anchor'],
               'beats_in_order': list(BEATS)}
    return _author_plan(topic, sources, system, request, validate_concept_plan,
                        'fixed concept illustration (the first three scenes show a toy cipher)', writer, reviewer,
                        normalize=normalize_concept_plan, scoped_hook_repair=True)


def build_concept_episode(topic, sources, *, authored_at, writer=None, reviewer=None):
    result = author_concept(topic, sources, writer=writer, reviewer=reviewer)
    return _build_fixture(topic, sources, authored_at, result, schema_version=3)


def validate_concept(data):
    _check_fixture(data, 3)
    _check_provenance(data)
    plan = {key: data[key] for key in ('title', 'question', 'labels', 'scenes')}
    validate_concept_plan(plan, data)
    validate_chip_pool(data, data['authoring']['source_texts'])
    return data


def encrypt(plaintext, key):
    """Apply the reversible toy cipher to ASCII text or ciphertext bytes."""
    data = plaintext.encode('ascii') if isinstance(plaintext, str) else plaintext
    cipher = bytearray()
    for block, start in enumerate(range(0, len(data), 32)):
        stream = hashlib.sha256(f'{key}:{block}'.encode()).digest()
        cipher.extend(byte ^ mask for byte, mask in zip(data[start:start + 32], stream))
    return bytes(cipher)


def display_hex(cipher):
    text = cipher.hex().upper()
    return ' '.join(text[i:i + 4] for i in range(0, len(text), 4))


CIPHER_A = display_hex(encrypt(PLAINTEXT, KEY_A))
CIPHER_B = display_hex(encrypt(PLAINTEXT, KEY_B))


def scramble(display, progress, t):
    phase = int(t * 12)
    if progress >= 1:
        return display
    remaining = progress * (len(display) - display.count(' '))
    result = []
    index = 0
    for value in display:
        if value == ' ':
            result.append(value)
            continue
        digest = hashlib.sha256(f'{index}:{phase}'.encode()).digest()
        result.append(value if remaining > index + 1 else HEX[digest[-1] % 16])
        index += 1
    return ''.join(result)


def _motion(u, start, end):
    return ease((u - start) / (end - start))


def _text(draw, where, text, size, color=WHITE, anchor='mm'):
    draw.text(where, text, font=font(size), fill=color, anchor=anchor)


def _card(draw, x, y, width, height, header=None):
    draw.rounded_rectangle((x - width / 2, y - height / 2, x + width / 2, y + height / 2),
                           radius=23, fill=CARD, outline=WHITE, width=3)
    if header:
        _text(draw, (x - width / 2 + 26, y - height / 2 + 25), header, 24, MUTED, 'lt')


def _message(draw, u, t):
    _card(draw, 540, 720, 760, 240, 'MESSAGE')
    count = int(_motion(u, .05, .6) * len(PLAINTEXT))
    for index, char in enumerate(PLAINTEXT[:count]):
        _text(draw, (295 + 44 * index, 732), char, 64)
    level = .5 + .5 * math.cos(t * 10)
    draw.rectangle((282 + 44 * count, 704, 288 + 44 * count, 760),
                   fill=blend(rgb(CARD), rgb(BLUE), level))
    if u > .7:
        _text(draw, (540, 890), 'readable by anyone', 30, MUTED)


def _key_algorithm(draw, u, t):
    _card(draw, 540, 720, 360, 260)
    _text(draw, (540, 720), 'ALGORITHM', 34)
    dx = -155 * (1 - _motion(u, .1, .45))
    draw.ellipse((176 + dx, 686, 244 + dx, 754), outline=BLUE, width=10)
    draw.line([(244 + dx, 720), (390 + dx, 720)], fill=BLUE, width=10)
    for x in (329, 367):
        draw.line((x + dx, 722, x + dx, 744), fill=BLUE, width=10)
    _text(draw, (210 + dx, 795), f'KEY {KEY_A}', 30, MUTED)
    _card(draw, 160, 980, 140, 74)
    _text(draw, (160, 980), 'MESSAGE', 22, MUTED)
    draw.line([(242, 980), (530, 980), (530, 852)], fill=MUTED, width=3)
    draw.polygon([(530, 850), (520, 866), (540, 866)], fill=MUTED)
    for index, char in enumerate(PLAINTEXT):
        travel = _motion(u, .3 + index * .009, .55 + index * .009)
        if 0 < travel < 1:
            x = 250 + 280 * min(1, travel * 1.45)
            y = 980 - 127 * max(0, (travel - .69) / .31)
            draw.rounded_rectangle((x - 16, y - 16, x + 16, y + 16), radius=4, fill='#172436', outline=WHITE)
            _text(draw, (x, y), char, 30)
    progress = _motion(u, .55, .95)
    if progress:
        groups = scramble(CIPHER_A, progress, t).split()
        for index, group in enumerate(groups):
            x = 733 + 140 * progress + (index % 2) * 83
            y = 856 + 75 * progress + (index // 2) * 40
            draw.rounded_rectangle((x - 36, y - 16, x + 36, y + 16), radius=5, fill=CARD, outline=BLUE)
            _text(draw, (x, y), group, 24, BLUE)


def _before_after(draw, u, t):
    _card(draw, 540, 640, 800, 200, 'MESSAGE')
    _text(draw, (540, 652), PLAINTEXT, 54)
    changed = u >= .575
    key, cipher, interval = (KEY_B, CIPHER_B, (.55, .95)) if changed else (KEY_A, CIPHER_A, (.05, .45))
    _card(draw, 540, 940, 800, 200, f'KEY {key}')
    _text(draw, (540, 957), scramble(cipher, _motion(u, *interval), t), 46, BLUE)


_DIGITS = ''.join(str(byte % 10) for byte in hashlib.sha256(b'factoring illustration').digest()
                  + hashlib.sha256(b'factoring illustration continued').digest())


def _hard_problem(draw, u, t, chips):
    _card(draw, 540, 620, 860, 200)
    if u > .1:
        _text(draw, (540, 490), chips[0], 34, blend(rgb(BG), rgb(WHITE), _motion(u, .1, .25)))
    # Fixed advance keeps the digit stream inside the card in every frame.
    shift = int(t * 4) % len(_DIGITS)
    stream = (_DIGITS * 2)[shift:shift + 36]
    for index, digit in enumerate(stream):
        _text(draw, (145 + 22 * index, 620), digit, 40, MUTED)
    glow = blend(rgb(CARD), rgb(HEAT), .7 + .3 * math.sin(t * 3))
    for x in (367, 713):
        _card(draw, x, 900, 220, 160)
        _text(draw, (x, 900), '?', 90, glow)
    _text(draw, (540, 900), 'x', 56)
    for index in range(8):
        x = 409 + 37 * index
        draw.rounded_rectangle((x, 1030, x + 22, 1041), radius=3,
                               fill=BLUE if index <= int(t * 6) % 8 else '#172436')


def _qubit_estimates(draw, u, chips):
    for index, (year, width, text) in enumerate(zip(
            ('2012', '2019', '2025', 'TODAY'), (760, 420, 160, 24),
            (chips[1], chips[2], chips[3], chips[5]))):
        y = 520 + index * 150
        progress = _motion(u, .05 + index * .18, .36 + index * .18)
        _text(draw, (120, y - 9), year, 30, MUTED, 'lb')
        if index == 3:
            _text(draw, (240, y - 9), 'AS REPORTED IN MAY 2025', 24, MUTED, 'lb')
        bar = round(width * progress)
        if bar > 0:
            fill = round(width + (840 - width) * (1 - progress)) if index < 2 else bar
            color = BLUE if index == 3 else HEAT
            draw.rounded_rectangle((120, y, 120 + fill, y + 70), radius=4, fill=color)
            draw.rounded_rectangle((120, y, 120 + bar, y + 70), radius=4,
                                   outline=BLUE if index == 3 else WHITE, width=2)
        if progress > .32:
            _text(draw, (120, y + 84), text, 34, WHITE, 'lt')
            if index == 2:
                _text(draw, (555, y + 84), chips[4], 34, HEAT, 'lt')
    _text(draw, (540, 1130), 'Illustrative scale', 24, MUTED)


def _padlock(draw, x, y, color, scale=1.):
    draw.arc((x - 60 * scale, y - 135 * scale, x + 60 * scale, y + 12 * scale),
             180, 360, fill=color, width=max(1, int(10 * scale)))
    draw.rounded_rectangle((x - 90 * scale, y - 46 * scale, x + 90 * scale, y + 104 * scale),
                           radius=16, fill=CARD, outline=color, width=7)
    draw.ellipse((x - 9 * scale, y + 14 * scale, x + 9 * scale, y + 32 * scale), fill=color)


def _migrate(draw, u):
    _padlock(draw, 380, 760, MUTED)
    strike = _motion(u, .1, .4)
    if strike:
        draw.line((267, 890, 267 + 226 * strike, 890 - 269 * strike), fill=HEAT, width=9)
    _padlock(draw, 700, 760, BLUE, .6 + .4 * _motion(u, .35, .75))
    if u > .75:
        draw.line([(661, 906), (689, 934), (749, 881)], fill=BLUE, width=9, joint='curve')


def draw_concept_frame(scene, bounds, words, t, size=(1080, 1920), *, chips=CHIP_POOL):
    frame = Image.new('RGB', (1080, 1920), BG)
    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle((80, 329, 295, 373), radius=5, fill='#172436')
    _text(draw, (92, 336), 'TECH, DRAWN', 24, BLUE, 'lt')
    _text(draw, (748, 342), 'Illustration', 22, MUTED, 'ra')
    elapsed = max(0, t - bounds['start'])
    u = min(1, elapsed / (bounds['end'] - bounds['start']))
    # The moving cursor makes each beat active before its first diagram event.
    draw.line((120, 458, 960, 458), fill='#172436', width=2)
    x = 120 + (int(elapsed * 160) % 820)
    draw.rounded_rectangle((x, 455, x + 20, 461), radius=2, fill=BLUE)
    beat = scene['beat']
    if beat == 'message':
        _message(draw, u, t)
    elif beat == 'key_algorithm':
        _key_algorithm(draw, u, t)
    elif beat == 'before_after':
        _before_after(draw, u, t)
    elif beat == 'hard_problem':
        _hard_problem(draw, u, t, chips)
    elif beat == 'qubit_estimates':
        _qubit_estimates(draw, u, chips)
    elif beat == 'migrate':
        _migrate(draw, u)
    else:
        raise ValueError('Unknown concept beat')
    if beat in BEATS[:3]:
        _text(draw, (540, 1760), 'DEMO CIPHER FOR ILLUSTRATION. REAL SYSTEMS USE AES AND RSA.', 22, MUTED)
    label = scene['label']
    if label != 'none':
        if draw.textlength(label, font=font(38)) > 760:
            raise ValueError('Label exceeds diagram width')
        begin = phrase_time(words, bounds, scene['phrase_anchor'])
        _text(draw, (500, 1200), label, 38, blend(rgb(BG), rgb(WHITE), ease((t - begin) / .35)))
    return frame if frame.size == size else frame.resize(size, Image.Resampling.LANCZOS)
