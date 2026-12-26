"""Story-led White Meme visual treatment; the reviewed narration stays unchanged."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageOps

from tools import white_spoken

VERSION = 'hot_editorial_v1'
CURRENT = 'hot_editorial_v2'
ENDING = 'voice_meme_question_v1'
ENDING_SECONDS = 3
GRID_SAFE = (62, 330, 1018, 1520)
FIELD = 'hot_editorial'
INK, PAPER, LIME, YELLOW, BLUE, PINK, MINT, CREAM = (
    '#131816', '#f8f6f1', '#d9ff54', '#ffe46a', '#2736be', '#ffa8cc', '#e7f6d4', '#f4e8d3')
SIZE = (1080, 1920)
LABEL = (52, 102)
LOWER_Y = 1722
ART_BOX = (115, 340, 1022, 998)
FIGURE = re.compile(r'(?<![\w.])(?:(?:up to|at least|more than|less than|over|under|about|roughly|nearly|around|approximately)\s+)?(?:[$€£]\s*)?\d+(?:[,.]\d+)*(?:\s*(?:%|percent\b|GB\b|TB\b|MB\b|ms\b|watts?\b|hours?\b|minutes?\b|days?\b|seconds?\b|million\b|billion\b|trillion\b|points?\b|users?\b|people\b))', re.I)
RANGE = re.compile(r'\b(?:between|from)\s+\d|\d\s*(?:to|[-–])\s*\d', re.I)
COMPARE = re.compile(r'\bcombines?\s+(?:an?\s+)?(.+?)\s+with\s+(.+?)\s+in\s+one\s+(?:unified\s+)?package\b', re.I)
RESPONSE = re.compile(r'\b(?:says?|said|denies?|denied|according to|rather than|but|however|only|still needs?)\b', re.I)
GAMING = re.compile(r'\brather than gaming\b', re.I)


def nvidia_gaming_pivot(script):
    text = script['narration'].casefold()
    return all(part in text for part in ('nvidia', 'rtx spark n1x', 'on-device ai and content creation', 'rather than gaming'))


def active(script):
    value = script.get(FIELD)
    if value is None:
        return False
    if value not in (VERSION, CURRENT) or script.get('one_button_hot') != 'white_meme_hot_v1':
        raise ValueError('Unknown or non-Hot editorial layout')
    return True


def v2(script):
    return active(script) and script[FIELD] == CURRENT


def new_ending(script):
    value = script.get('fresh_hot_ending')
    if value is None:
        return False
    if value != ENDING or not v2(script):
        raise ValueError('Unknown or non-Fresh Hot ending')
    return True


def explainer_index(script):
    """Choose a sourced middle beat; prioritize a design/process over a generic summary."""
    if not v2(script):
        return None
    from tools.source_explainer_card import evidence_rows
    scenes = script['scenes']
    # A clean comparison or figure can already serve as the mandatory slide.
    if any(wants_number_card(script, scene, i) or any(COMPARE.search(line) for line in _sentences(scene['narration']))
           for i, scene in enumerate(scenes) if i > 0 and evidence_rows(scene, script.get('sources', []))):
        return None
    choices = [(i, scene) for i, scene in enumerate(scenes[1:], 1)
               if evidence_rows(scene, script.get('sources', []))]
    if not choices:
        raise ValueError('Fresh Hot needs a source-bound explanatory beat after the opener')
    mechanism = re.compile(r'\b(uses?|turns?|converts?|processes?|connects?|controls?|triggers?|changes?|lets?|switches?|runs?)\b', re.I)
    return max(choices, key=lambda item: (item[0] < len(scenes) - 1,
               bool(mechanism.search(item[1]['narration'])), len(_sentences(item[1]['narration'])), -item[0]))[0]


def required_card_indices(script):
    if not active(script):
        return set()
    cards = {i for i, scene in enumerate(script['scenes']) if wants_number_card(script, scene, i)}
    if v2(script):
        # Make a comparison source-bound, too. Visual proof covers the words and facts.
        cards |= {i for i, scene in enumerate(script['scenes']) if i and
                  any(COMPARE.search(line) for line in _sentences(scene['narration']))}
        i = explainer_index(script)
        if i is not None:
            cards.add(i)
    return cards


def story_punchline(script, angle, fallback):
    text = script['narration'].casefold()
    if all(k in text for k in ('guitar', 'qubit', 'pedal')):
        return 'The pedalboard has a physics degree.'
    if angle != 'fallback':
        return fallback
    # Use an existing checked editorial phrase, not a fabricated claim.
    # Prefer the non-opening process label over a subject with no payoff.
    index = explainer_index(script)
    ordered = ([script['scenes'][index]] if index is not None else []) + list(reversed(script['scenes'][1:]))
    for scene in ordered:
        label = str(scene.get('headline') or '').strip().rstrip('.!?')
        if len(label) <= 37 and 2 <= len(label.split()) <= 6:
            return f'“{label}” sounded like the easy part.'
    subject = fallback.split(' has entered the group chat.',1)[0]
    return f'{subject}: there will be a quiz.'


def cover_title(script):
    hook = str(script['scenes'][0].get('headline') or '').strip()
    if 1 < len(hook.split()) <= 9 and len(hook) <= 66:
        return hook.rstrip('.?!')
    return script['headline_claim']['text'].rstrip('.')


def grid_cover(photo, script):
    """B-style front cover with headroom for the observed center 3:4 crop."""
    from PIL import ImageEnhance
    photo = ImageOps.exif_transpose(photo).convert('RGB')
    canvas = ImageOps.fit(photo, SIZE, Image.Resampling.LANCZOS, centering=(.50,.52))
    # Keep the reviewed image recognisable and make the short title read over it.
    canvas = ImageEnhance.Color(canvas).enhance(.86).convert('RGBA')
    shade = Image.new('RGBA',(1, SIZE[1]))
    shade.putdata([(8,14,35,round(152 * max(0,1-y/1450)+35)) for y in range(SIZE[1])])
    canvas.alpha_composite(shade.resize(SIZE)); d=ImageDraw.Draw(canvas)
    chip(d,(GRID_SAFE[0],GRID_SAFE[1]),'CRONISPHERE',fill=LIME,ink=INK,size=42,role='display')
    chip(d,(352,GRID_SAFE[1]),'HOT NEWS',size=31)
    bottom = strips(d,cover_title(script),GRID_SAFE[1]+126,x=GRID_SAFE[0],width=GRID_SAFE[2]-GRID_SAFE[0],
                   fill=LIME,size=153,max_rows=4)
    if bottom > GRID_SAFE[3]:
        raise ValueError('Fresh Hot cover title exceeds the grid-safe crop')
    return canvas.convert('RGB')


def number(text):
    return None if RANGE.search(text) else FIGURE.search(text)


def wants_number_card(script, scene, index):
    return active(script) and index != 0 and any(number(line) for line in _sentences(scene['narration']))


def require_number_cards(script, visuals):
    if active(script):
        from tools.source_explainer_card import KIND
        cards = {meta.get('scene') for meta in visuals if meta.get('kind') == KIND}
        if missing := required_card_indices(script) - cards:
            raise ValueError(f'Editorial scenes {sorted(missing)} require their source-bound cards')

def _sentences(text):
    return re.split(r'(?<=[.!?])\s+(?=[A-Z])', text.strip())


def _watch(text):
    from tools.video_briefing import normalized
    return normalized(text)


def _timeline(words):
    n = 0
    result = []
    for word in words:
        count = len(_watch(word['text']))
        if count:
            result.append((n, n + count, word['start'], word['end']))
            n += count
    return result


def _at(timeline, offset, by_end=False):
    for start, end, t0, t1 in timeline:
        if start <= offset < end:
            return t1 if by_end else t0
    return timeline[-1][3]


def roles(script, words, duration):
    """Bind sub-scene cuts (including a number and response within one scene) to speech."""
    fps = white_spoken.FPS
    if _watch(''.join(w['text'] for w in words)) != _watch(script['narration']):
        raise ValueError('Editorial layout cannot be aligned to changed narration')
    timeline = _timeline(words)
    if not timeline:
        raise ValueError('Editorial layout requires speech timings')
    result = []
    explainer = explainer_index(script)
    offset = 0
    for i, (scene, timing) in enumerate(zip(script['scenes'], script['scene_timing'], strict=True)):
        for j, line in enumerate(_sentences(scene['narration'])):
            kind = ('hook' if i == j == 0 else 'number' if number(line) else 'compare' if COMPARE.search(line)
                    else 'explainer' if i == explainer else 'response' if RESPONSE.search(line) else 'takeaway' if i == len(script['scenes']) - 1 else 'context')
            start = timing['start'] if j == 0 else _at(timeline, offset)
            start = max(timing['start'], min(start, timing['end']))
            result.append({'kind': kind, 'scene': i, 'text': line, 'start': round(start * fps)})
            offset += len(_watch(line))
    if result[0]['start'] != 0 or offset != len(_watch(script['narration'])):
        raise ValueError('Editorial scenes do not cover the approved narration')
    stop = round(duration * fps)
    for i, role in enumerate(result):
        role['end'] = result[i+1]['start'] if i+1 < len(result) else stop
    return [role for role in result if role['start'] < role['end']]


def meme_window(beats, script, words, duration):
    fps = white_spoken.FPS
    fps_end = round(duration * fps)
    if v2(script):
        if new_ending(script):
            return fps_end, fps_end + round(ENDING_SECONDS * fps)
        from tools.white_story import HOLD
        return fps_end, fps_end + round(HOLD * fps)
    timeline = _timeline(words)
    gaming = GAMING.search(script['narration'])
    if gaming:
        start = round(_at(timeline, len(_watch(script['narration'][:gaming.start()]))) * fps)
    else:
        # Prefer the late caveat/pivot; never open over the only key number.
        choices = [b for b in beats if b['kind'] == 'response' and b['end'] > fps_end * .48
                   and b['start'] < fps_end - 3.8*fps]
        anchor = choices[-1]['end'] if choices else next((b['start'] for b in beats if b['kind'] == 'takeaway'), fps_end - 5*fps)
        start = round(anchor - .60*fps)
    start = max(round(3*fps), min(start, round(fps_end - 4.0*fps)))
    end = min(start + round(2.35*fps), round(fps_end - 1.7*fps))
    if end - start < round(1.4*fps):
        raise ValueError('Narration is too short for the White Meme pivot and close')
    return start, end


def _font(size, role):
    from tools.white_story import font
    return font(size, role=role)


def _text(value, role):
    from tools.white_story import display_text
    return display_text(value, role=role)


def chip(draw, xy, value, *, fill=INK, ink=PAPER, size=36, role='mono', pad=(16, 10)):
    x, y = xy
    value = _text(value, role)
    font = _font(size, role)
    w = draw.textbbox((0, 0), value, font=font, anchor='lt')[2]
    h = draw.textbbox((0, 0), value, font=font, anchor='lt')[3]
    draw.rectangle((x, y, x+w+pad[0]*2, y+h+pad[1]*2), fill=fill)
    draw.text((x+pad[0], y+pad[1]), value, fill=ink, font=font, anchor='lt')
    return (w + pad[0]*2, h + pad[1]*2)


def strips(draw, text, y, *, x=52, width=968, fill=PAPER, ink=INK, size=144, max_rows=3, role='display'):
    from tools.brand import wrap
    text = _text(text.upper(), role)
    for point in range(size, 18, -4):
        try:
            rows = wrap(draw, text, _font(point, role), width - 32)
        except ValueError:
            continue
        if len(rows) <= max_rows:
            break
    else:
        raise ValueError('Checked editorial text does not fit the scene')
    for row in rows:
        _, height = chip(draw, (x,y), row, fill=fill, ink=ink, size=point, role=role)
        y += height + 6
    return y


def brand(draw, role, *, accent=LIME):
    w, _ = chip(draw, LABEL, 'CRONISPHERE', fill=accent, ink=INK, size=45, role='display', pad=(14,12))
    chip(draw, (LABEL[0]+w+14,LABEL[1]), role, size=28, pad=(14,13))


def small(draw, credit):
    from tools.white_story import has_glyph
    credit = ''.join(c for c in credit.upper() if c.isspace() or has_glyph(c, role='mono'))
    strips(draw, credit, LOWER_Y, fill=INK, ink=PAPER, size=25, max_rows=2, role='mono')


def editorial_credit(record, publishers):
    if record.get('locked_archive') or record.get('stock_context') in {'Archive footage','Archive photo'}:
        bits = ('ARCHIVE', record.get('stock_author'), record.get('stock_provider'))
    elif record.get('stock_author'):
        bits = ('STOCK', record.get('stock_author'), record.get('stock_provider'))
    else:
        bits = ('SOURCE', ' / '.join(publishers))
    return '  |  '.join(str(bit) for bit in bits if bit)


def plate(beat, script, publishers, record):
    kind, text, i = (beat[k] for k in ('kind','text','scene'))
    scene = script['scenes'][i]
    title = scene.get('headline') or script['title']
    from tools import manual_reel_still, source_explainer_card
    photo_hook = kind == 'hook' and record.get('kind') == manual_reel_still.KIND
    if v2(script) and (kind == 'explainer' or record.get('kind') == source_explainer_card.KIND
                       and kind not in {'hook', 'number', 'compare'}):
        return process_plate(scene, publishers)
    solid = {'number': CREAM, 'response': BLUE, **({'compare': BLUE} if v2(script) else {})}.get(kind)
    if solid is None and record.get('kind') == source_explainer_card.KIND:
        solid = CREAM
    canvas = Image.new('RGBA', SIZE, solid or (7, 13, 15, 76))
    d = ImageDraw.Draw(canvas)
    brand(d, {'hook':'HOT NEWS','number':'THE NUMBER','compare':'THE DESIGN','response':'THE PITCH',
              'takeaway':'WHAT CHANGES','context':'THE STORY'}[kind])
    if kind == 'number':
        for y in range(219,1637,72):
            d.line((52,y,1022,y), fill='#dfd2b7', width=2)
        match = number(text)
        value = match[0]
        split = re.match(r'^(up to|at least|more than|less than|over|under|about|roughly|nearly|around|approximately)\s+(.*)$', value, re.I)
        if split:
            chip(d,(52,320),split[1].upper(),size=59)
            value = split[2]
        bottom = strips(d,value,510,size=312,max_rows=1,fill=CREAM)
        strips(d,text,max(946,bottom+68),fill=YELLOW,role='display',size=71,max_rows=3)
        small(d, 'SOURCE  |  ' + ' / '.join(publishers))
    elif kind == 'compare':
        left, right = COMPARE.search(text).groups()
        strips(d,('Two jobs. One chip.' if re.search(r'\b(?:chip|superchip|semiconductor)\b', text, re.I)
                  else 'Two parts. One package.'),308, size=143, max_rows=2)
        chip(d,(52,770),'01',fill=LIME,ink=INK,size=48)
        chip(d,(558,770),'02',fill=PAPER,ink=INK,size=48)
        strips(d,left,858,x=52,width=465,fill=LIME,size=80,max_rows=3)
        strips(d,right,858,x=558,width=465,fill=PAPER,size=80,max_rows=3)
        chip(d,(52,1170),'ONE UNIFIED PACKAGE',size=34)
        small(d, ('SOURCE  |  ' + ' / '.join(publishers)) if v2(script) else editorial_credit(record,publishers))
    elif kind == 'response':
        if nvidia_gaming_pivot(script) and GAMING.search(text):
            top = strips(d,'Nvidia says it is built for',331,size=124,max_rows=2)
            top = strips(d,'On-device AI and content creation',max(top+85,722),size=125,fill=LIME,max_rows=3)
            strips(d,'Rather than gaming',top+48,size=55,fill=INK,ink=PAPER,max_rows=1)
        else:
            top = strips(d,title,323,size=130,max_rows=2)
            strips(d,text,max(top+80,727),size=67,fill=LIME,max_rows=4)
        small(d,'SOURCE  |  ' + ' / '.join(publishers))
    else:
        if photo_hook:
            # Leave the receiver's licensed-photo proof window unmodified.
            canvas.paste((0,0,0,0), (36,470,1044,830))
            strips(d,title,880,fill=LIME,size=123,max_rows=3)
        else:
            strips(d,title,310 if kind == 'hook' else 340,fill=LIME if kind == 'hook' else PAPER,size=146,max_rows=3)
        small(d,editorial_credit(record,publishers))
    return canvas


def process_plate(scene, publishers):
    canvas = Image.new('RGBA', SIZE, CREAM)
    d = ImageDraw.Draw(canvas)
    brand(d, 'HOW IT WORKS')
    title = (scene.get('headline') or 'How it works').rstrip('.!?')
    title_end = strips(d,title,267,fill=CREAM,size=145,max_rows=2)
    lines = _sentences(scene['narration'])
    # Split only on an existing clause boundary, without inventing a new claim/label.
    if len(lines) == 1:
        top = re.split(r'(?<=, )(?=(?:and |then |while ))|(?<=;)\s+', lines[0], maxsplit=1, flags=re.I)
        lines = top if len(top) > 1 else lines
    if len(lines) > 2:
        lines = [lines[0], ' '.join(lines[1:])]
    d.line((64,title_end+38,1016,title_end+38),fill='#ac9a6f',width=3)
    from tools.white_story import card
    top = max(title_end+75,530)
    region = (1394-top) // len(lines)
    if region < 275:
        raise ValueError('Source explainer cannot fit above the subtitle rail')
    for i,line in enumerate(lines,1):
        y = top+(i-1)*region
        chip(d,(55,y),f'{i:02d}',fill=BLUE,ink=PAPER,size=46)
        card(canvas, line, (55,y+78,1018,y+region-24), background=LIME if i==1 else PAPER,
             ink=INK, size=74 if len(lines)>1 else 86, role='headline')
    small(d,'SOURCE  |  ' + ' / '.join(publishers))
    return canvas


def meme_plate(plan, *, on_screen_credit=True):
    from tools import white_story, white_story_meme
    asset, path, digest = white_story_meme.asset_for(plan['art'], white_story.ROOT)
    if digest != plan['art_sha256'] or asset['focal_point'] != plan['focal_point']:
        white_story_meme.fail('planned_art_changed')
    canvas = Image.new('RGBA',SIZE,MINT)
    d = ImageDraw.Draw(canvas)
    brand(d,'MEME TIME',accent=PINK)
    with Image.open(path) as art:
        x,y,r,b = ART_BOX
        canvas.paste(ImageOps.fit(art.convert('RGB'),(r-x,b-y),centering=tuple(asset['focal_point'])),(x,y))
    strips(d,plan['punchline'],1012,fill=PINK,size=128,max_rows=3)
    if on_screen_credit:
        small(d,asset['credit'])
    return canvas, asset


def follow_plate(script,publishers,record):
    canvas = Image.new('RGBA',SIZE,BLUE if v2(script) else (23,32,116,148))
    d = ImageDraw.Draw(canvas)
    brand(d,'HOT NEWS',accent=PINK)
    if nvidia_gaming_pivot(script):
        strips(d,'What would you run on it?',388,size=145,max_rows=2)
    else:
        end_scene = script['scenes'][-1].get('headline') or script['title']
        question = script.get('question') or ''
        if question.rstrip().endswith('?') and len(question.split()) <= 12:
            strips(d,question,370,size=125,max_rows=3)
        elif v2(script):
            top = strips(d,end_scene,344,size=134,max_rows=3)
            strips(d,'What do you think?',max(778,top+48),size=76,max_rows=1,fill=LIME)
        else:
            top = strips(d,'What happens next?',370,size=133,max_rows=2)
            strips(d,end_scene,top+48,size=64,max_rows=2,fill=INK,ink=PAPER)
    chip(d,(52,1036),'FOLLOW',fill=PINK,ink=INK,size=78,role='display')
    chip(d,(52,1158),'@cronispherenews',fill=YELLOW,ink=INK,size=38)
    small(d,('SOURCE  |  ' + ' / '.join(publishers)) if v2(script) else editorial_credit(record,publishers))
    return canvas


def caption_plate(text=None):
    w,h = white_spoken.SIZE
    canvas = Image.new('RGBA',(w,h))
    if not text:
        return canvas
    from tools.brand import wrap
    d = ImageDraw.Draw(canvas)
    text = _text(text,'subtitles')
    for size in (48,45,42,39,36):
        rows = wrap(d,text,_font(size,'subtitles'),w-48)
        if len(rows) <= 2:
            break
    else:
        raise ValueError('Editorial caption cannot fit within two lines')
    y = (h-len(rows)*(size+10))//2
    for line in rows:
        width = d.textbbox((0,0),line,font=_font(size,'subtitles'),anchor='lt')[2]
        chip(d,((w-width-30)//2,y),line,size=size,role='subtitles',pad=(15,6))
        y += size+10
    return canvas


def visuals(script, plan, words, duration, publishers, footage):
    fps = white_spoken.FPS
    end = round(duration*fps)
    records = {record['scene']: record for record in footage}
    beats = roles(script,words,duration)
    meme, art = meme_plate(plan)
    m0,m1 = plan['start_frame'],plan['end_frame']
    last_meme = v2(script)
    if last_meme and (m0, m1) != meme_window(beats, script, words, duration):
        raise ValueError('Fresh Hot needs the meme as its last beat')
    close = (end if new_ending(script) else max(beats[-1]['start'],end-round(2.8*fps))) if last_meme else max(m1, end-round(4.0*fps))
    question = follow_plate(script,publishers,records.get(len(script['scenes'])-1,{}))
    # Split at all boundaries. Nonoverlap makes the composition auditable.
    cuts = sorted(set([0,end,close,*(b['start'] for b in beats),*(() if last_meme else (m0,m1))]))
    panels = []
    for a,b in zip(cuts,cuts[1:]):
        if m0 <= a < m1:
            img, kind = meme, 'meme'
        elif a >= close:
            img, kind = question, 'close'
        else:
            beat = next(p for p in beats if p['start'] <= a < p['end'])
            img, kind = plate(beat,script,publishers,records.get(beat['scene'],{})),beat['kind']
        if panels and panels[-1][2] == kind and panels[-1][3].tobytes() == img.tobytes():
            panels[-1] = (panels[-1][0],b,kind,img)
        else:
            panels.append((a,b,kind,img))
    return panels, (question if new_ending(script) else meme if last_meme else question), art


def render(video,folder,script,words,duration,ffmpeg,panels,follow,footage):
    from tools.news_card_render import encoder
    from tools.white_story import HOLD, labeled_stills
    from tools.manual_reel_still import label
    fps = white_spoken.FPS
    count = round(duration*fps)
    fresh_end = new_ending(script)
    tail = round((ENDING_SECONDS if fresh_end else HOLD)*fps)
    if count <= tail:
        raise ValueError('Editorial video has no body for closing motion')
    args = ['-threads',2,'-reinit_filter:v',0,'-i',video]
    filters = [f'[0:v]fps={fps},tpad=stop_mode=clone:stop=2,trim=end_frame={count},'
               f'setsar=1,settb=1/{fps},setpts=N[v0];']
    _, stop, _, _ = panels[-1]
    if stop != count:
        raise ValueError('Editorial close does not cover the last speech frame')
    strips_to_render = [(start,stop,img) for start,stop,_,img in panels]
    for record in labeled_stills(script,footage):
        slot = script['scene_timing'][record['scene']]
        strips_to_render.append((round(slot['start']*fps),round(slot['end']*fps),label(record)))
    for i,(a,b,img) in enumerate(strips_to_render,1):
        path = folder / f'editorial-overlay-{i}.png'
        img.save(path)
        args += ['-framerate',fps,'-threads',1,'-i',path]
        filters.append(f"[v{i-1}][{i}:v]overlay=eof_action=repeat:enable='gte(t,{(a-.25)/fps:.6f})*lt(t,{(b-.25)/fps:.6f})'[v{i}];")
    body, moving, output = (folder / name for name in
                            ('editorial-body.mp4','editorial-close.mp4','editorial-finished.mp4'))
    close_path = folder / 'editorial-close-layer.png'
    follow.save(close_path)
    tuning = ['-c:v','libx264','-threads',2,'-preset','veryfast','-crf',17,'-pix_fmt','yuv420p']
    encoder(ffmpeg,*args,'-filter_complex_threads',1,'-filter_complex',''.join(filters).rstrip(';'),
            '-map',f'[v{len(strips_to_render)}]','-map','0:a:0','-c:a','copy',*tuning,body)
    white_spoken.burn(body,script,words,duration,ffmpeg,plate_renderer=caption_plate)
    # Reverse the last 2.5 seconds of the underlying shot for a continuous motion close.
    # Encode it independently so a caption or overlay EOF cannot shorten the tail.
    if v2(script):
        if fresh_end:
            meme, _ = meme_plate(script['white_story_meme'], on_screen_credit=False)
            meme_path = folder / 'editorial-meme-layer.png'
            meme.save(meme_path)
            encoder(ffmpeg,'-loop',1,'-framerate',fps,'-i',meme_path,'-vf','setsar=1',
                    '-frames:v',tail,'-an',*tuning,moving)
            question_path = folder / 'editorial-question.mp4'
            encoder(ffmpeg,'-loop',1,'-framerate',fps,'-i',close_path,'-vf','setsar=1',
                    '-frames:v',tail,'-an',*tuning,question_path)
        else:
            encoder(ffmpeg,'-loop',1,'-framerate',fps,'-i',close_path,'-vf','setsar=1',
                    '-frames:v',tail,'-an',*tuning,moving)
    else:
        encoder(ffmpeg,'-threads',2,'-ss',f'{(count-tail)/fps:.6f}','-i',video,'-i',close_path,
                '-filter_complex_threads',1,'-filter_complex',
                f'[0:v]fps={fps},tpad=stop_mode=clone:stop=2,trim=end_frame={tail},'
                f'reverse,setsar=1,settb=1/{fps},setpts=N[tail];[tail][1:v]overlay=eof_action=repeat[v]',
                '-map','[v]','-an',*tuning,moving)
    inputs = ['-threads',2,'-i',body,'-threads',2,'-i',moving]
    if fresh_end:
        inputs += ['-threads',2,'-i',question_path]
    concat = (f'[0:v]settb=1/{fps},setpts=N[body];[1:v]settb=1/{fps},setpts=N[meme];'
              f'[2:v]settb=1/{fps},setpts=N[question];[body][meme][question]concat=n=3:v=1:a=0[v]'
              if fresh_end else '[0:v]setpts=PTS-STARTPTS[body];[1:v]setpts=PTS-STARTPTS[tail];'
              '[body][tail]concat=n=2:v=1:a=0[v]')
    total = (count + tail * (2 if fresh_end else 1))/fps
    voice = (f'atrim=end={count/fps:.8f},asetpts=PTS-STARTPTS,'
             f'apad=whole_dur={total}' if fresh_end else f'apad=whole_dur={total}')
    encoder(ffmpeg,*inputs,'-filter_complex_threads',1,
            '-filter_complex',concat, '-map','[v]','-map','0:a:0',
            '-af',voice, '-t',total,
            *tuning,'-c:a','aac','-movflags','+faststart',output)
    require_complete_video(output, duration, script)
    output.replace(video)
    body.unlink()
    moving.unlink()
    if fresh_end:
        question_path.unlink()


def require_complete_video(path, duration, script=None):
    from tools.white_story import HOLD
    ffprobe = shutil.which('ffprobe')
    if ffprobe is None:
        raise RuntimeError('Editorial export requires ffprobe for its frame-count check')
    result = subprocess.run([ffprobe,'-v','error','-select_streams','v:0','-show_entries',
                             'stream=nb_frames,r_frame_rate,duration','-of','json',str(path)],
                            check=True, capture_output=True, timeout=15)
    streams = json.loads(result.stdout)['streams']
    fps = white_spoken.FPS
    target = round(duration*fps) + (2*round(ENDING_SECONDS*fps) if script and new_ending(script) else round(HOLD*fps))
    if (len(streams) != 1 or streams[0].get('nb_frames') != str(target)
            or streams[0].get('r_frame_rate') != f'{fps}/1'
            or abs(float(streams[0].get('duration', 0)) - target/fps) > 1/fps + .001):
        raise ValueError('Editorial export does not contain the complete frame-locked body and close')


def backdrop(subject_box=None, *, modern=False):
    """Use full portrait when the source/verified focal region fits; panel otherwise."""
    if subject_box is not None:
        left, top, right, bottom = subject_box
        left, top = max(0,left-.08), max(0,top-.08)
        right, bottom = min(1,right+.08), min(1,bottom+.08)
        cx, cy = (left+right)/2, (top+bottom)/2
        focus = (f"iw*{cx:.6f}-ow/2", f"ih*{cy:.6f}-oh/2")
        # Express safe crop in output coordinates, never slice a verified wide device.
        if right-left <= .30:
            return (f"[0:v]crop=w='min(iw,ih*9/16)':h='min(ih,iw*16/9)':"
                    f"x='max(0,min(iw-ow,{focus[0]}))':y='max(0,min(ih-oh,{focus[1]}))',"
                    'scale=1080:1920,setsar=1[bg];')
    if modern:
        # Keep the whole verified wide subject, but replace flat top/bottom gutters
        # with a dark wash from that same shot. The foreground remains sharp.
        return ('[0:v]split=2[wash_src][main_src];'
                '[wash_src]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,'
                'boxblur=14:2,scale=1080:1920,eq=brightness=-0.22:saturation=0.68[wash];'
                '[main_src]scale=1080:1920:force_original_aspect_ratio=decrease[main];'
                '[wash][main]overlay=(W-w)/2:(H-h)/2,setsar=1[bg];')
    # Preserve a landscape subject in a deliberate window. For portrait footage
    # the window itself is the full frame and no matte is visible.
    return ("[0:v]scale=w=1080:h=1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x121914,setsar=1[bg];")
