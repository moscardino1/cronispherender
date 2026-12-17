#!/usr/bin/env python3
"""A deliberately limited, local-only, deterministic motion-diagram pilot."""
import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FONT = ROOT / 'assets/Roboto-Bold.ttf'
TARGETS = {'phone', 'chip', 'battery', 'router', 'packet', 'server', 'cable', 'game_dot', 'gauge', 'heat_wave', 'arrow', 'protection', 'label'}
PARAMS = {'reveal': {'opacity'}, 'pulse': {'scale'}, 'slide': {'from', 'to'}, 'draw_path': {'points'}, 'cross_section': set(), 'before_after': {'state_from', 'state_to'}}
ACTION_TARGETS = {'reveal': {'label','protection'}, 'pulse': {'chip'}, 'slide': {'phone'}, 'draw_path': {'arrow'}, 'cross_section': {'phone'}, 'before_after': {'chip','gauge','game_dot'}}
STATES = {'chip': {'high', 'low'}, 'gauge': {'low', 'medium', 'high'}, 'game_dot': {'smooth', 'stepped'}}
BG = '#07090D'; WHITE = '#FFFFFF'; BLUE = '#65A9FF'; MUTED = '#B8C6D9'; HEAT = '#FF9B54'


def check_keys(item, required):
    if not isinstance(item, dict) or set(item) != set(required) or any(str(k).startswith('__') for k in item):
        raise ValueError(f'Unexpected or missing keys; expected {sorted(required)}')


def number(value, low=0, high=1):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def video_duration_ok(seconds):
    return number(seconds, 40, 90)


def point(value):
    return isinstance(value, list) and len(value) == 2 and all(number(x) for x in value)


def _check_fixture(data, schema_version):
    from tools.tech_drawn_authoring import validate_source_url
    check_keys(data, {'schema_version','episode_id','title','question','sources','fps','width','height','voice','rate','labels','scenes','authoring'})
    from tools.brand import REEL_VOICE
    for key,value in {'schema_version':schema_version,'fps':24,'width':1080,'height':1920,'voice':REEL_VOICE['id'],'rate':REEL_VOICE['rate']}.items():
        if type(data[key]) is not type(value) or data[key] != value: raise ValueError(f'Invalid {key}')
    if not re.fullmatch(r'[a-z0-9_]{1,64}',str(data['episode_id'])): raise ValueError('Invalid episode id')
    if not isinstance(data['sources'],list) or not data['sources']: raise ValueError('Missing sources')
    for url in data['sources']: validate_source_url(url)


def _check_provenance(data):
    from tools.tech_drawn_authoring import canonical_model, fold_text, supporting_fragments
    provenance=data['authoring']
    if not isinstance(provenance,dict) or provenance.get('topic_id')!=data['episode_id']:
        raise ValueError('Missing authoring provenance')
    verdict=provenance.get('review_verdicts',{})
    if (any(verdict.get(k) is not True for k in ('supported','answers_question','illustration_relevant','title_supported'))
            or verdict.get('issues') != [] or not verdict.get('_review_model') or not provenance.get('model')
            or canonical_model(verdict['_review_model']) == canonical_model(provenance['model'])):
        raise ValueError('Missing successful independent fact review')
    if set(provenance.get('source_hashes',{})) != set(data['sources']): raise ValueError('Missing source hashes')
    if any(not re.fullmatch(r'[a-f0-9]{64}',str(value)) for value in provenance['source_hashes'].values()):
        raise ValueError('Invalid source hash')
    texts=provenance.get('source_texts',{})
    if set(texts)!=set(data['sources']) or any(hashlib.sha256(str(texts[url]).encode()).hexdigest()!=provenance['source_hashes'][url] for url in data['sources']):
        raise ValueError('Stored source text does not match its reviewed hash')
    support=verdict.get('scene_support',[])
    if {p.get('scene') for p in support if isinstance(p,dict)} != set(range(1,len(data['scenes'])+1)):
        raise ValueError('Missing per-scene review evidence')
    for item in support:
        url=item.get('source_url'); quote=item.get('quote','')
        if not isinstance(url, str) or url not in texts or not supporting_fragments(quote, fold_text(texts[url])):
            raise ValueError('Review passage does not match its stored source')


def validate(data):
    from tools.tech_drawn_authoring import NeedsAsset, validate_plan
    if isinstance(data,dict) and data.get('schema_version')==3:
        from tools.tech_drawn_concept import validate_concept
        return validate_concept(data)
    _check_fixture(data,2)
    _check_provenance(data)
    plan={key:data[key] for key in ('title','question','labels','scenes')}
    validate_plan(plan,{'question':data['question']})
    if any(scene['base_state']['persistent_id']!='phone' for scene in data['scenes']):
        raise NeedsAsset('needs_asset: persistent objects other than phone require a reviewed renderer function and tests')
    return data


def norm(s): return re.sub(r'[^a-z0-9]+', '', s.lower())
def words_of(s): return [norm(x) for x in s.split() if norm(x)]
def validate_words(words, duration, script):
    expected = words_of(' '.join(script)); actual = [norm(w['text']) for w in words]
    if actual != expected: raise ValueError('Word metadata does not exactly cover narration')
    last = 0
    for w in words:
        if not (number(w['start'],0,duration) and number(w['end'],0,duration) and w['start'] >= last-0.001 and w['end'] >= w['start']): raise ValueError('Invalid word timing')
        last = w['end']


def restore_punctuation(words, script):
    # Edge word boundaries omit punctuation. Use the locked script's spelling,
    # retaining only the timing from the provider.
    tokens=' '.join(script).split()
    if [norm(x) for x in tokens] != [norm(w['text']) for w in words]:
        raise ValueError('Cannot map word timings to locked narration')
    return [{**word, 'text': token} for word, token in zip(words, tokens)]


def align(words, duration, script):
    validate_words(words, duration, script)
    starts=[]; offset=0
    for i, sentence in enumerate(script):
        starts.append(0.0 if i == 0 else words[offset]['start'])
        offset += len(words_of(sentence))
    return [{'id':i+1,'start':s,'end':starts[i+1] if i + 1 < len(starts) else duration} for i,s in enumerate(starts)]


def phrase_time(words, scene, phrase):
    target=words_of(phrase); subset=[w for w in words if scene['start'] <= w['start'] < scene['end']]
    for i in range(len(subset)-len(target)+1):
        if [norm(w['text']) for w in subset[i:i+len(target)]] == target: return subset[i]['start']
    raise ValueError(f'Required spoken phrase not found: {phrase}')


def ass_escape(s): return s.replace('\\', r'\\').replace('{',r'\{').replace('}',r'\}').replace('\n',' ')
def ass_time(t):
    cs=max(0,round(t*100)); h,cs=divmod(cs,360000); m,cs=divmod(cs,6000); s,cs=divmod(cs,100)
    return f'{h}:{m:02d}:{s:02d}.{cs:02d}'


def caption_chunks(words, font):
    chunks=[]; group=[]
    for w in words:
        group.append(w)
        if len(group) >= 5 or (len(group) >= 3 and re.search(r'[.!?,;:]$', w['text'])):
            chunks.append(group); group=[]
    if group:
        if len(group)<3 and chunks:
            if len(chunks[-1])+len(group)<=5:
                chunks[-1].extend(group); group=[]
            else:
                while len(group)<3 and len(chunks[-1])>3:
                    group.insert(0,chunks[-1].pop())
        if group: chunks.append(group)
    if any(not 3<=len(chunk)<=5 for chunk in chunks): raise ValueError('Caption chunks must contain three to five words')
    result=[]
    for group in chunks:
        lines=['']
        for item in group:
            text=(lines[-1]+' '+item['text']).strip()
            if font.getlength(text)>740:
                if len(lines)==2: raise ValueError('Caption exceeds safe box')
                lines.append(item['text'])
            else: lines[-1]=text
        if any(font.getlength(line)>740 for line in lines): raise ValueError('Caption word too wide')
        result.append((group[0]['start'],group[-1]['end'],lines))
    if [norm(w['text']) for chunk in chunks for w in chunk] != [norm(w['text']) for w in words]: raise ValueError('Caption coverage mismatch')
    return result


def write_ass(path, words):
    font=ImageFont.truetype(str(FONT),54); chunks=caption_chunks(words,font)
    header='''[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\nScaledBorderAndShadow: yes\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: Default,Roboto,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,3,6,0,2,100,180,430,1\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n'''
    path.write_text(header+''.join(f'Dialogue: 0,{ass_time(a)},{ass_time(b)},Default,,0,0,0,,'+r'\N'.join(ass_escape(x) for x in lines)+'\n' for a,b,lines in chunks))
    return len(chunks)


def preflight():
    if sys.version_info < (3,10): raise RuntimeError('Python 3.10+ required')
    import edge_tts
    if not FONT.is_file(): raise RuntimeError('Missing checked-in Roboto font')
    ImageFont.truetype(str(FONT),54)
    for name in ('ffmpeg','ffprobe'):
        if not shutil.which(name): raise RuntimeError(f'{name} not found on PATH')
    enc=subprocess.run(['ffmpeg','-hide_banner','-encoders'],capture_output=True,text=True,check=True).stdout
    filters=subprocess.run(['ffmpeg','-hide_banner','-filters'],capture_output=True,text=True,check=True).stdout
    if not all(re.search(r'\b'+x+r'\b',enc) for x in ('libx264','aac')) or not re.search(r'\bsubtitles\b',filters): raise RuntimeError('Missing FFmpeg encoder or subtitles filter')
    return getattr(edge_tts,'__version__','unknown')


def probe(path):
    return json.loads(subprocess.run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)],capture_output=True,text=True,check=True).stdout)
def duration(path): return float(probe(path)['format']['duration'])
def audio_key(voice, rate, script):
    return hashlib.sha256(json.dumps({'script':script,'voice':voice,'rate':rate,'timing_schema':1},sort_keys=True).encode()).hexdigest()


async def speech(text, path, voice, rate):
    import edge_tts
    words=[]
    with path.open('wb') as out:
        async for part in edge_tts.Communicate(text, voice=voice, rate=rate, boundary='WordBoundary').stream():
            if part['type']=='audio': out.write(part['data'])
            elif part['type']=='WordBoundary': words.append({'text':part['text'],'start':part['offset']/1e7,'end':(part['offset']+part['duration'])/1e7})
    return words


def trim_silence(path, words, output):
    proc=subprocess.run(['ffmpeg','-hide_banner','-i',str(path),'-af','silencedetect=noise=-40dB:d=0.10','-f','null','-'],capture_output=True,text=True)
    matches=re.findall(r'silence_start: ([0-9.]+).*?silence_end: ([0-9.]+)',proc.stderr,re.S)
    trim=0.0; note='no confidently detected initial silence'
    if matches and float(matches[0][0]) < .02 and float(matches[0][1]) > .25:
        proposed=float(matches[0][1])-.05
        if words and proposed < words[0]['start']:
            trim=proposed; note='initial silence trimmed'
        else: note='ambiguous silence; preserved for review'
    if trim:
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-ss',f'{trim:.6f}','-i',str(path),'-codec:a','libmp3lame','-q:a','2',str(output)],check=True)
        for w in words:
            w['start']=max(0,w['start']-trim); w['end']=max(0,w['end']-trim)
    else: shutil.copyfile(path,output)
    return trim,note


def ease(v):
    v=max(0,min(1,v)); return v*v*(3-2*v)


def progress(event, frac): return ease((frac-event['start_fraction'])/(event['end_fraction']-event['start_fraction']))


def visual_state(scene, elapsed, span, absolute, words, bounds):
    frac=max(0,min(1,elapsed/max(span,.001)))
    base=scene['base_state']
    state={'heat':base['heat'],'game':base['game'], 'label':base['label'],
           'label_alpha':0.,'cross':float(base['cross_section']), 'shield':float(base['protection']),
           'arrow':0.,'arrow_points':None,'chip_activity':base['chip_activity'],'scale':1.,'offset':(0.,0.),'game_steps':3.}
    for event in scene['events']:
        p=progress(event,frac); action,target,params=event['action'],event['target'],event['params']
        if action=='reveal': p=ease((elapsed-event['start_fraction']*span)/.35)
        if action=='cross_section' and target=='phone': state['cross']=max(state['cross'],p)
        elif action=='pulse' and target=='chip': state['scale']=1+(params['scale']-1)*(.5+.5*math.sin(absolute*3))*p
        elif action=='draw_path' and target=='arrow': state['arrow']=p; state['arrow_points']=params['points']
        elif action=='slide' and target=='phone': state['offset']=tuple(params['from'][j]+(params['to'][j]-params['from'][j])*p for j in (0,1))
        elif action=='reveal' and target=='protection': state['shield']=max(state['shield'],p*params['opacity'])
        elif action=='reveal' and target=='label':
            if scene.get('phrase_anchor'):
                begin=phrase_time(words,bounds,scene['phrase_anchor']); p=ease((absolute-begin)/.35)
            state['label_alpha']=p*params['opacity']
        elif action=='before_after':
            value=params['state_to'] if p>=.5 else params['state_from']
            if target=='gauge': state['heat']=value
            elif target=='game_dot': state['game']=value; state['game_steps']=3-p*1.5
            elif target=='chip': state['chip_activity']=value
    return state


def blend(a,b,alpha): return tuple(round(x*(1-alpha)+y*alpha) for x,y in zip(a,b))
def rgb(h): return tuple(bytes.fromhex(h.lstrip('#')))
FONTS={}
def font(size):
    if size not in FONTS: FONTS[size]=ImageFont.truetype(str(FONT),size)
    return FONTS[size]


def reusable_asset(kind, size=160):
    """Draw unused kit objects from primitives; no external artwork is loaded."""
    im=Image.new('RGBA',(size,size)); d=ImageDraw.Draw(im); s=size/160
    def box(coords): return tuple(int(v*s) for v in coords)
    w=max(1,round(4*s))
    if kind=='battery':
        d.rounded_rectangle(box((28,45,132,115)),radius=8*s,outline=WHITE,width=w); d.rectangle(box((132,65,142,95)),fill=WHITE); d.rectangle(box((38,55,96,105)),fill=BLUE)
    elif kind=='router':
        d.rounded_rectangle(box((20,80,140,125)),radius=8*s,outline=WHITE,width=w)
        d.line(box((40,80,30,35)),fill=WHITE,width=w); d.line(box((120,80,130,35)),fill=WHITE,width=w)
        for x in (55,80,105): d.ellipse(box((x-4,99,x+4,107)),fill=BLUE)
    elif kind=='packet':
        d.rectangle(box((45,45,115,115)),outline=WHITE,width=w); d.line(box((65,80,95,80)),fill=BLUE,width=w)
    elif kind=='server':
        for y in (25,65,105):
            d.rounded_rectangle(box((25,y,135,y+30)),radius=5*s,outline=WHITE,width=w); d.ellipse(box((36,y+11,44,y+19)),fill=BLUE)
    elif kind=='cable':
        pts=[(20*s,110*s),(55*s,110*s),(80*s,45*s),(140*s,45*s)]
        d.line(pts,fill=WHITE,width=w,joint='curve')
        for x,y in (pts[0],pts[-1]): d.ellipse((x-3*s,y-3*s,x+3*s,y+3*s),fill=WHITE)
    else: raise ValueError('Unknown reusable asset')
    return im


def draw_frame(scene,bounds,words,t,size=(1080,1920)):
    """Phone remains fixed at the same coordinates; artwork is locally drawn."""
    s=visual_state(scene,t-bounds['start'],bounds['end']-bounds['start'],t,words,bounds)
    im=Image.new('RGB',(1080,1920),BG); d=ImageDraw.Draw(im)
    d.rounded_rectangle((80,329,295,373),radius=5,fill='#172436')
    d.text((92,336),'TECH, DRAWN',font=font(24),fill=BLUE)
    d.text((748,342),'Illustration',font=font(22),fill=MUTED,anchor='ra')
    # Phone is the same physical object in every scene.
    phone_layer=Image.new('RGBA',im.size); d=ImageDraw.Draw(phone_layer)
    d.rounded_rectangle((285,490,715,1110),radius=62,fill='#101823',outline=WHITE,width=8)
    d.rounded_rectangle((308,529,692,1068),radius=37,fill='#11243A',outline='#53677E',width=3)
    d.rounded_rectangle((437,508,563,518),radius=5,fill=MUTED)
    # Simple in-screen track and animated game ball, never a duplicate device.
    track=blend(rgb('#3A709A'),rgb('#152738'),s['cross']*.65)
    d.arc((350,740,650,1015),0,180,fill=track,width=6)
    phase=t*1.65
    if s['game']=='stepped': phase=math.floor(phase*s['game_steps'])/s['game_steps']
    x=500+125*math.cos(phase); y=873+90*math.sin(phase)
    d.ellipse((x-19,y-19,x+19,y+19),fill=BLUE,outline=WHITE,width=3)
    if s['cross']>.01:
        c=s['cross']; outline=blend(rgb('#11243A'),rgb(WHITE),c)
        halfw=95*s['scale']; halfh=82.5*s['scale']
        chip=(500-halfw,657.5-halfh,500+halfw,657.5+halfh); d.rounded_rectangle(chip,radius=18,fill='#192637',outline=outline,width=5)
        for n in range(4):
            q=430+n*46
            d.line((q,558,q,575),fill=outline,width=5); d.line((q,740,q,756),fill=outline,width=5)
            q=595+n*43
            d.line((389,q,405,q),fill=outline,width=5); d.line((595,q,611,q),fill=outline,width=5)
        d.text((500,657),'CPU/GPU',font=font(29),anchor='mm',fill=outline)
        if s['chip_activity']=='high':
            r=7+3*math.sin(t*3); d.ellipse((500-r,708-r,500+r,708+r),fill=BLUE)
    dx=dy=0
    if any(e['action']=='slide' and e['target']=='phone' for e in scene['events']):
        dx=round(315+370*s['offset'][0]-500); dy=round(780+160*s['offset'][1]-800)
    im.paste(phone_layer,(dx,dy),phone_layer); d=ImageDraw.Draw(im)
    # Qualitative gauge: no numbers or implied temperature measurement.
    level={'low':1,'medium':2,'high':3}[s['heat']]
    for n in range(3):
        yb=960-n*42; d.rounded_rectangle((747,yb,801,yb+26),radius=5,outline=MUTED,width=2,fill=HEAT if n<level else BG)
    # Illustrative heat waves outside phone, animated continuously.
    wave_count={'low':1,'medium':2,'high':3}[s['heat']]
    for n in range(wave_count):
        yy=645+n*48; dx=6*math.sin(t*2+n)
        d.arc((746+dx,yy,806+dx,yy+28),195,345,fill=HEAT,width=5)
    if s['arrow']:
        p=s['arrow']; a,b=s['arrow_points'][0],s['arrow_points'][-1]; x1,y1=100+800*a[0],470+780*a[1]; x2,y2=100+800*b[0],470+780*b[1]
        xe=x1+(x2-x1)*p; ye=y1+(y2-y1)*p
        d.line((x1,y1,xe,ye),fill=HEAT,width=5)
        if p>.9: d.polygon([(xe,ye),(xe-17,ye-1),(xe-8,ye+14)],fill=HEAT)
    if s['shield']>.01:
        c=blend(rgb(BG),rgb(BLUE),s['shield']); d.line([(767,1013),(815,1026),(810,1072),(767,1105),(724,1072),(719,1026),(767,1013)],fill=c,width=5)
        d.line([(745,1053),(760,1068),(790,1037)],fill=c,width=5)
    if s['label']!='none' and s['label_alpha']>.01:
        f=font(38); text=s['label']; width=d.textlength(text,font=f)
        if width>760: raise ValueError('Label exceeds diagram width')
        color=blend(rgb(BG),rgb(WHITE),s['label_alpha']); d.text((500,1200),text,font=f,fill=color,anchor='mm')
    if size != (1080,1920): im=im.resize(size,Image.Resampling.LANCZOS)
    return im


def filter_escape(path):
    return str(path).replace('\\','\\\\').replace(':',r'\:').replace("'",r"\'").replace(',',r'\,').replace('[',r'\[').replace(']',r'\]')


def frame_renderer(data):
    if data.get('schema_version')==3:
        from functools import partial
        from tools.tech_drawn_concept import CHIP_POOL, draw_concept_frame
        return partial(draw_concept_frame,chips=CHIP_POOL)
    return draw_frame


def render_video(out, data, words, bounds, length, preview, *, outro=None, narration_duration=None, white=False):
    size=(540,960) if preview else (1080,1920); mp4=out/'pilot.mp4'; log=out/'ffmpeg.log'
    draw=frame_renderer(data)
    sub=filter_escape((out/'captions.ass').resolve()); fonts=filter_escape(FONT.parent.resolve())
    filters=[] if white else ['-vf',f"subtitles=filename='{sub}':fontsdir='{fonts}'"]
    cmd=['ffmpeg','-hide_banner','-loglevel','warning','-y','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{size[0]}x{size[1]}','-framerate','24','-i','pipe:0','-i',str(out/'narration.mp3'),*filters,'-af','apad','-t',f'{length:.6f}','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-movflags','+faststart',str(mp4)]
    started=time.monotonic(); n=math.ceil(length*24)
    try:
        with log.open('wb') as err:
            proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=err,stdout=subprocess.DEVNULL)
            try:
                for index in range(n):
                    t=index/24; i=next((j for j,b in enumerate(bounds) if t < b['end']),len(bounds)-1)
                    frame=(outro if outro is not None and narration_duration is not None and t>=narration_duration
                           else draw(data['scenes'][i],bounds[i],words,t,size))
                    if frame.size!=size: frame=frame.resize(size,Image.Resampling.LANCZOS)
                    proc.stdin.write(frame.tobytes())
                proc.stdin.close(); code=proc.wait()
            except BaseException:
                proc.stdin.close(); proc.wait(); raise
        if code: raise RuntimeError(f'FFmpeg failed ({code}): {log.read_text(errors="replace")[-3000:]}')
    except BaseException as exc:
        mp4.unlink(missing_ok=True)
        if isinstance(exc,BrokenPipeError): raise RuntimeError(f'FFmpeg pipe closed: {log.read_text(errors="replace")[-3000:]}') from exc
        raise
    return time.monotonic()-started


def sheet(out, bounds, length):
    times=sorted(set([0,.5,1,1.5,2,*[max(0,b['start']-.05) for b in bounds[1:]],*[b['start']+.05 for b in bounds[1:]],max(0,length-.09)]))
    canvas=Image.new('RGB',(4*270,math.ceil(len(times)/4)*510),'#181818'); d=ImageDraw.Draw(canvas)
    for i,t in enumerate(times):
        raw=subprocess.run(['ffmpeg','-v','error','-ss',f'{t:.3f}','-i',str(out/'pilot.mp4'),'-frames:v','1','-f','image2pipe','-vcodec','mjpeg','pipe:1'],capture_output=True,check=True).stdout
        import io
        image=Image.open(io.BytesIO(raw)).convert('RGB'); image.thumbnail((260,465))
        x=(i%4)*270; y=(i//4)*510; canvas.paste(image,(x,y)); d.text((x+4,y+470),f'{t:.2f}s',font=font(20),fill='white')
    canvas.save(out/'contact_sheet.jpg',quality=88)


def tts_retry_delay(exc, attempt):
    headers=getattr(exc,'headers',None) or getattr(getattr(exc,'response',None),'headers',None) or {}
    try:
        delay=float(headers.get('Retry-After',2**(attempt+1)))
        if not math.isfinite(delay): raise ValueError('Invalid retry delay')
    except (ValueError,TypeError):
        delay=2**(attempt+1)
    return max(0,min(delay,30))


def get_audio(out,data,reuse,natural_rate=False):
    from tools.brand import reel_voice
    reel_voice(data['voice'])
    script=[scene['narration'] for scene in data['scenes']]
    audio=out/'narration.mp3'; wordfile=out/'words.json'; cache=out/'audio_manifest.json'
    if reuse:
        if not all(p.exists() for p in (audio,wordfile,cache)): raise ValueError('Audio cache incomplete')
        saved=json.loads(cache.read_text()); rate=saved['rate']
        if natural_rate and rate != '+0%': raise ValueError('Cached audio does not use the requested natural rate')
        if not re.fullmatch(r'[+-]\d{1,2}%', rate) or abs(int(rate[:-1])) > 15: raise ValueError('Invalid cached voice rate')
        if saved.get('hash') != audio_key(data['voice'],rate,script) or saved.get('audio_sha256') != hashlib.sha256(audio.read_bytes()).hexdigest() or saved.get('words_sha256') != hashlib.sha256(wordfile.read_bytes()).hexdigest(): raise ValueError('Audio cache does not match narration, voice, rate or timing')
        words=json.loads(wordfile.read_text()); validate_words(words,duration(audio),script); return words,saved,saved.get('network_requests',[])
    if any(p.exists() for p in (audio,wordfile,cache)): raise ValueError('Audio already exists; use --reuse-audio or a new run directory')
    text=' '.join(script); attempts=[]; rate='+0%'; requests_made=[]
    for synthesis in range(2):
        tmp=out/f'_speech_{synthesis}.mp3'
        for retry in range(3):
            try:
                requests_made.append({'kind':'edge_tts','rate':rate,'attempt':retry+1})
                words=asyncio.run(speech(text,tmp,data['voice'],rate)); break
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                # Retry only ordinary connection or server/rate-limit failures.
                msg=str(exc).lower(); retryable=isinstance(exc,(ConnectionError,TimeoutError,OSError)) or any(x in msg for x in ('429','503','502','500','connection','timeout'))
                if not retryable or retry==2: raise RuntimeError(f'Edge TTS unavailable: {exc}') from exc
                time.sleep(tts_retry_delay(exc,retry))
        tmp_trim=out/f'_trimmed_{synthesis}.mp3'; trim,note=trim_silence(tmp,words,tmp_trim); tmp.unlink(missing_ok=True)
        dur=duration(tmp_trim); validate_words(words,dur,script)
        attempts.append({'rate':rate,'duration':dur,'initial_trim':trim,'trim_note':note})
        # Reserve 1.5 seconds for the series card in the 40–90 second cut.
        if 38.5 <= dur <= 88.4:
            tmp_trim.replace(audio); wordfile.write_text(json.dumps(words,indent=2)+'\n')
            manifest={'hash':audio_key(data['voice'],rate,script),'audio_sha256':hashlib.sha256(audio.read_bytes()).hexdigest(),'words_sha256':hashlib.sha256(wordfile.read_bytes()).hexdigest(),'rate':rate,'voice':data['voice'],'attempts':attempts,'network_requests':requests_made}
            cache.write_text(json.dumps(manifest,indent=2)+'\n'); return words,manifest,requests_made
        tmp_trim.unlink(missing_ok=True)
        if natural_rate:
            break
        adjustment=max(-15,min(15,round((dur/60-1)*100))); rate=f'{adjustment:+d}%'
    (out/'audio_diagnostics.json').write_text(json.dumps({'attempts':attempts,'network_requests':requests_made},indent=2))
    raise RuntimeError('Narration remained outside the 40–90 second video window after one rate adjustment')


def source_publishers(urls):
    from urllib.parse import urlsplit
    names={'developer.android.com':'Android Developers','support.apple.com':'Apple Support',
           'support.google.com':'Google Android Help', 'www.nist.gov':'NIST', 'csrc.nist.gov':'NIST',
           'blog.google':'Google', 'research.google':'Google Research', 'arxiv.org':'arXiv'}
    return list(dict.fromkeys(names[urlsplit(url).hostname] for url in urls))


def build_caption(data, day, *, credits=()):
    from tools.post_contract import caption
    from tools.reel_formats import marker_for
    scenes=data['scenes']
    return caption(scenes[0]['narration'], [s['narration'] for s in scenes[1:-1]],
                   scenes[-1]['narration'],data['question'],source_publishers(data['sources']),
                   marker=marker_for(day,'tech_drawn'),credits=credits)


def opening_art(data, bounds, words):
    return frame_renderer(data)(data["scenes"][0], bounds[0], words, .25, (1080, 1920))


def render(fixture_path, output_dir, *, preview=False, reuse_audio=False, overwrite=False, white=False):
    from datetime import date
    from tools import brand, white_spoken, white_story

    if white and preview:
        raise ValueError("White Tech, Drawn requires the full-resolution render")
    fixture_path=Path(fixture_path); data=validate(json.loads(fixture_path.read_text())); preflight()
    out=Path(output_dir).resolve(); out.mkdir(parents=True,exist_ok=True)
    if (out/'tech-drawn.mp4').exists() and not overwrite: raise RuntimeError('Output exists; use a new directory')
    day=date.fromisoformat(out.name).isoformat()
    caption_text=build_caption(data,day)
    publishers=source_publishers(data['sources'])
    cover=out/'reel_cover.jpg'
    end=out/'source_end_card.png'
    outro=None
    if not white:
        brand.render_drawn_cover(cover,data['title'])
        brand.render_drawn_end(end,'Source: '+', '.join(publishers))
        brand.render_drawn_end(out/'series_end_card.png','Source: '+', '.join(publishers))
        with Image.open(end) as image: outro=image.convert('RGB')
    script=[scene['narration'] for scene in data['scenes']]
    words,manifest,requests_made=get_audio(out,data,reuse_audio)
    words=restore_punctuation(words,script)
    audioduration=duration(out/'narration.mp3'); bounds=align(words,audioduration,script)
    for scene,bound in zip(data['scenes'],bounds):
        if scene['phrase_anchor']: phrase_time(words,bound,scene['phrase_anchor'])
    (out/'aligned_scenes.json').write_text(json.dumps(bounds,indent=2)+'\n')
    chunks=write_ass(out/'captions.ass',words)
    disclosure='The cipher shown is a toy demonstration, not real encryption strength. ' if data['schema_version']==3 else ''
    (out/'sources.md').write_text('# Sources\n\n'+''.join(f'- {url}\n' for url in data['sources'])
                                 +'\n'+disclosure+'Diagram elements are qualitative illustrations.\n')
    script_record={'date':day,'edition':'tech_drawn','narration':' '.join(script),'title':data['title'],
                   'question':data['question'],'sources':[{'url':url,'publisher':source_publishers([url])[0]} for url in data['sources']],
                   'episode':data,'fixture_json':fixture_path.read_text(), 'words':words,'captions_ass':(out/'captions.ass').read_text(),
                   'scene_timing':bounds}
    length=math.ceil((audioduration+(0 if white else 1.5))*24)/24
    wall=render_video(out,data,words,bounds,length,preview,outro=outro,narration_duration=audioduration,**({"white": True} if white else {}))
    if white:
        script_record.update(presentation=white_story.FORMAT, white_spoken=white_spoken.VERSION,
                             headline_claim={'text':data['title']}, scenes=data['scenes'])
        script_record['white_story_meme']=white_story.plan_meme(script_record,audioduration)
        art=out/'drawn-opening.png'
        opening_art(data,bounds,words).save(art)
        end_card=white_story.finish(out/'pilot.mp4',out,script_record,art,words,audioduration,'ffmpeg')
        script_record['visual_credits']=end_card['caption_credits']
        caption_text=build_caption(data,day,credits=script_record['visual_credits'])
        length=round(audioduration*white_spoken.FPS)/white_spoken.FPS+white_story.HOLD
    info=probe(out/'pilot.mp4')
    video=next(s for s in info['streams'] if s['codec_type']=='video'); audio=next(s for s in info['streams'] if s['codec_type']=='audio')
    expected=(540,960) if preview else (1080,1920)
    if (video['width'],video['height'])!=expected or not video_duration_ok(float(info['format']['duration'])) or video['codec_name']!='h264' or video['pix_fmt']!='yuv420p' or video['r_frame_rate']!=('30/1' if white else '24/1') or audio['codec_name']!='aac' or any(s['codec_type']=='subtitle' for s in info['streams']):
        raise RuntimeError('Output duration, dimensions or codec validation failed')
    volume=subprocess.run(['ffmpeg','-hide_banner','-i',str(out/'pilot.mp4'),'-af','volumedetect','-f','null','-'],capture_output=True,text=True,check=True).stderr
    peak=re.search(r'max_volume:\s*(-?[\d.]+) dB',volume)
    if not peak or float(peak.group(1)) < -60: raise RuntimeError('Rendered narration is silent or inaudible')
    sheet(out,bounds,length)
    (out/'pilot.mp4').replace(out/'tech-drawn.mp4')
    (out/'script.json').write_text(json.dumps(script_record,ensure_ascii=False,indent=2)+'\n')
    (out/'caption.txt').write_text(caption_text,encoding='utf-8')
    report={'fixture_sha256':hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
            'script_sha256':hashlib.sha256(' '.join(script).encode()).hexdigest(), 'voice':data['voice'],
            'rate':manifest['rate'],'tts_attempts':manifest['attempts'],'network_requests':requests_made,
            'audio_seconds':audioduration,'video_seconds':float(info['format']['duration']),
            'width':video['width'],'height':video['height'],'fps':video['r_frame_rate'],
            'video_codec':video['codec_name'],'pixel_format':video['pix_fmt'],'audio_codec':audio['codec_name'],
            'audio_peak_db':float(peak.group(1)),'scenes':bounds,'caption_chunks':chunks,
            'caption_word_coverage':len(words),'render_wall_seconds':wall,'peak_memory_bytes':None,
            'peak_memory_note':'Not measured','model_calls':0,
            'token_usage':{'input':0,'output':0,'cached_input':0},'authoring':data['authoring'],
            'technical_checks':{'word_coverage':'passed','codec_and_caption_stream':'passed',
                                'audio_not_silent':'passed','human_visual_audio_review':'PENDING'}}
    (out/'run_report.json').write_text(json.dumps(report,indent=2)+'\n')
    quality={'passed':True,'edition':'tech_drawn','render_run_id':os.getenv('GITHUB_RUN_ID',''),
             'sha256':hashlib.sha256((out/'tech-drawn.mp4').read_bytes()).hexdigest(),
             'script_sha256':hashlib.sha256((out/'script.json').read_bytes()).hexdigest(),
             'caption_sha256':hashlib.sha256((out/'caption.txt').read_bytes()).hexdigest(),
             'series_card_sha256':hashlib.sha256((out/'series_end_card.png').read_bytes()).hexdigest(),
             'run_report':report}
    if white:
        quality.update(body_layout=white_story.FORMAT, white_words=words, source_end_card=end_card,
                       cover_sha256=brand.sha(cover), narration_duration=audioduration)
    else:
        quality['brand']={'cover':brand.manifest(cover),'end':brand.manifest(end),'caption_tokens':brand.tokens()}
    (out/'video_quality.json').write_text(json.dumps(quality,indent=2)+'\n')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',nargs='?'); parser.add_argument('--output',type=Path)
    parser.add_argument('--check',action='store_true'); parser.add_argument('--preview',action='store_true')
    parser.add_argument('--reuse-audio',action='store_true'); parser.add_argument('--overwrite',action='store_true')
    args=parser.parse_args()
    if args.check: print('Preflight OK:', preflight()); return
    if not args.fixture or not args.output: parser.error('fixture and --output are required')
    render(args.fixture,args.output,preview=args.preview,reuse_audio=args.reuse_audio,overwrite=args.overwrite)


if __name__=='__main__':
    try: main()
    except (ValueError,RuntimeError,subprocess.CalledProcessError,OSError) as exc:
        print(f'ERROR: {exc}',file=sys.stderr); sys.exit(1)
