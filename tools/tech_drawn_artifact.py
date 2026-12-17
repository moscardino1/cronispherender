"""Validate a complete illustrated reel upload before any publish intent."""
from datetime import date
import hashlib
import json
from pathlib import Path

ARTIFACT_VERSION=1
FILES={'video':('tech-drawn.mp4',80_000_000),'cover':('reel_cover.jpg',5_000_000),
       'follow_card':('series_end_card.png',5_000_000),'credits_card':('source_end_card.png',5_000_000),
       'script':('script.json',150_000),'quality':('video_quality.json',150_000),'caption':('caption.txt',20_000)}
MAX_UPLOAD=sum(limit for _,limit in FILES.values())+1_000_000


def capabilities_digest():
    root=Path(__file__).resolve().parents[1]
    paths=[root/'tools'/name for name in ('tech_drawn_authoring.py','tech_drawn_concept.py','tech_drawn_render.py','tech_drawn_artifact.py','prepublish_qa.py','brand.py','white_story.py','white_story_meme.py','white_spoken.py')]
    paths.append(root/'editorial/tech_drawn_topics.json')
    return hashlib.sha256(b''.join(p.read_bytes() for p in sorted(paths))).hexdigest()


def save_upload(files,folder):
    if set(files)!=set(FILES) or any(len(files.getlist(k))!=1 for k in FILES):
        raise ValueError('Upload requires exactly one of each fixed artifact field')
    folder=Path(folder)
    for field,(filename,limit) in FILES.items():
        total=0
        with (folder/filename).open('wb') as target:
            while chunk:=files[field].stream.read(262144):
                total += len(chunk)
                if total>limit: raise ValueError(f'{field} exceeds its upload size limit')
                target.write(chunk)
        if total==0: raise ValueError(f'{field} is empty')


def validate_artifact(folder,day):
    from tools.prepublish_qa import check_drawn_reel
    day=date.fromisoformat(day).isoformat(); folder=Path(folder)
    for filename,limit in FILES.values():
        path=folder/filename
        if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=limit:
            raise ValueError('Missing or oversized drawn artifact: '+filename)
    script=json.loads((folder/'script.json').read_text())
    if script.get('date')!=day: raise ValueError('Drawn artifact date mismatch')
    quality=json.loads((folder/'video_quality.json').read_text())
    check_drawn_reel(folder,quality=quality,script=script)
    return {'video':str(folder/'tech-drawn.mp4'),'cover':str(folder/'reel_cover.jpg'),
            'caption':(folder/'caption.txt').read_text(),'script':script,'quality':quality}



def require_queued_export(artifact, queued):
    from tools.white_story import FORMAT

    script, original = artifact['script'], queued.get('script',{})
    if FORMAT not in (script.get('presentation'), original.get('presentation')):
        return
    quality = artifact['quality']
    if ({key: value for key, value in script.items() if key != 'delivery_queue_id'}
            != {key: value for key, value in original.items() if key != 'delivery_queue_id'}
            or not queued.get('video_sha256') or quality.get('sha256') != queued['video_sha256']
            or not queued.get('cover_sha256') or quality.get('cover_sha256') != queued['cover_sha256']):
        raise ValueError('Queued White Tech, Drawn must use its exact approved export')
