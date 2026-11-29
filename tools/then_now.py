"""Local-only real archival / modern comparison segment."""
from pathlib import Path
import re
import shutil
import subprocess

from tools.brand import FONT_FILE


def archival_label(media):
    date = str(media.get('date') or '').strip()
    return 'Then: ' + date if re.fullmatch(r'[0-9]{4}(?:-[0-9]{1,2}(?:-[0-9]{1,2})?)?', date) else 'Archival photograph'


def render_then_now(then_media, now_clip, destination, seconds, align):
    if not (isinstance(align, dict) and align.get('anchor') in {'center', 'left', 'right'} and align.get('crop') == 'fill'):
        raise ValueError('Expected center, left, or right fill crop')
    if seconds <= 2: raise ValueError('Segment must exceed two seconds')
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg: raise RuntimeError('ffmpeg unavailable')
    path = Path(then_media['path'])
    is_still = str(then_media.get('media_type', '')).startswith('image/')
    now_clip = Path(now_clip)
    ffprobe = shutil.which('ffprobe')
    if not ffprobe: raise RuntimeError('ffprobe unavailable')
    source_seconds = float(subprocess.check_output([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(now_clip)], text=True).strip())
    split = seconds * .6
    if source_seconds < split: raise ValueError('Modern clip is too short; looping is forbidden')
    if not is_still:
        duration = float(subprocess.check_output([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(path)], text=True).strip())
        if duration < split: raise ValueError('Archival clip is too short; looping is forbidden')
    x = {'left': '0', 'center': '(iw-ow)/2', 'right': 'iw-ow'}[align['anchor']]
    label = archival_label(then_media).replace(':', r'\:')
    font = str(FONT_FILE).replace('\\', r'\\').replace(':', r'\:').replace("'", r"\'")
    fade = seconds * .2
    offset = seconds * .4
    scale = f'scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:{x}:(ih-oh)/2,setsar=1,fps=24,format=yuv420p'
    # For a photograph only, zoompan makes a restrained 6% push.
    zoom = f",zoompan=z='min(1.06,1+0.06*on/({split}*24))':d=1:s=1080x1920:fps=24" if is_still else ''
    graph = (f"[0:v]{scale}{zoom},trim=duration={split},fps=24,settb=1/24,setpts=N,"
             f"drawtext=fontfile='{font}':text='{label}':x=64:y=80:fontsize=40:fontcolor=white:box=1:boxcolor=black@0.8:boxborderw=12,fps=24[a];"
             f"[1:v]{scale},trim=duration={split},fps=24,settb=1/24,setpts=N,"
             f"drawtext=fontfile='{font}':text='Now':x=64:y=80:fontsize=40:fontcolor=white:box=1:boxcolor=black@0.8:boxborderw=12,fps=24[b];"
             f"[a][b]xfade=transition=fade:duration={fade}:offset={offset},format=yuv420p[out]")
    command = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error']
    if is_still: command += ['-loop', '1', '-framerate', '24']
    command += ['-i', str(path), '-i', str(now_clip), '-filter_complex', graph, '-map', '[out]',
                '-t', str(seconds), '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(destination)]
    subprocess.run(command, check=True)
    return Path(destination)
