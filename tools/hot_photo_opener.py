"""One rights-cleared photo as the one-button Hot opener when video cannot fit."""
from dataclasses import replace
from pathlib import Path
import re
import shutil
import subprocess
from io import BytesIO

FILENAME = 'hot_opener_photo.jpg'
LIMIT = 5_000_000


def plan(script):
    from tools.evening_render import footage_scene_plan
    from tools.white_footage import (STOCK_NOUNS, WEAK_STOCK_NOUNS, WHITE_METADATA_METHOD,
                                     concrete_subject_plan, _required_subjects)
    from tools.white_opening_preflight import opening_reference, valid_white_opening

    scene = script['scenes'][0]
    story, visual = footage_scene_plan(script, scene, 0, metadata_method=WHITE_METADATA_METHOD)
    if valid_white_opening(script):
        return story, visual
    # The moving-footage preflight can reject a specific physical subject that
    # still works as an illustrative photo. Accept it only when the same
    # concrete metadata subject is named in the spoken beat or its evidence.
    plans = concrete_subject_plan(visual, method=WHITE_METADATA_METHOD)
    scope = " ".join((scene["narration"], opening_reference(script, scene))).casefold()
    grounded = {term for term in _required_subjects(plans)
                if re.search(r"\b" + re.escape(term) + r"\b", scope)}
    if grounded:
        return story, visual
    # If the generated search text is abstract, recover a physical subject
    # only from a noun repeated in both the opening narration and its cited
    # source passage. The still-photo validator then binds the image to that
    # exact subject and its license.
    reference = opening_reference(script, scene).casefold()
    candidates = []
    narration = scene["narration"].casefold()
    for noun in STOCK_NOUNS - WEAK_STOCK_NOUNS:
        pattern = r"\b" + re.escape(noun) + (r"\b" if noun.endswith("s") else r"(?:s|es)?\b")
        mention = re.search(pattern, narration)
        if mention and re.search(pattern, reference):
            candidates.append((mention.start(), -len(noun), noun))
    if candidates:
        _, _, noun = min(candidates)
        visual_queries = [(noun, (noun,))]
        print(f"WHITE_PHOTO_FALLBACK scene=0 outcome=subject_planned query={noun} source=opening_evidence", flush=True)
        return replace(story, visual_queries=visual_queries), {**visual, "visual_queries": visual_queries}
    # When a software-action query cannot compile, accept a literal device
    # phrase from the same spoken beat and its bound reporting, not an
    # imagined screenshot, generic necklace, or a source-page hero image.
    phrase = r'\bai[ -]+pendant\b'
    if re.search(phrase, scene['narration'], re.I) and re.search(phrase, opening_reference(script, scene), re.I):
        queries = [('AI pendant', ('ai pendant',))]
        return replace(story, visual_queries=queries), {**visual, 'visual_queries': queries}
    return None


def prepare(script, folder):
    from tools.manual_reel_still import select_subject_photo, validate
    from tools.white_opening_preflight import OpeningVisualUnfilmable

    subject = plan(script)
    if not subject:
        print("WHITE_PHOTO_FALLBACK scene=0 outcome=unavailable reason=no_grounded_concrete_subject", flush=True)
        raise OpeningVisualUnfilmable()
    still = select_subject_photo(*subject, 0, folder, set())
    if not still:
        print("WHITE_PHOTO_FALLBACK scene=0 outcome=unavailable reason=no_relevant_licensed_photo", flush=True)
        raise OpeningVisualUnfilmable()
    _, photo, record = still
    if not 0 < photo.stat().st_size <= LIMIT:
        print("WHITE_PHOTO_FALLBACK scene=0 outcome=unavailable reason=photo_size_limit", flush=True)
        raise OpeningVisualUnfilmable()
    path = Path(folder) / FILENAME
    shutil.copyfile(photo, path)
    validate(subject[1], record, 0, path=path)
    print(f"WHITE_PHOTO_FALLBACK scene=0 outcome=selected provider={record['photo']['provider']} "
          f"query={record['photo']['query']}", flush=True)
    return still[0], path, record


def verify_pixels(photo, video, ffmpeg):
    from PIL import Image, ImageChops, ImageStat
    from tools.manual_reel_still import ZOOM
    from tools.reel_credits import decoded_frame

    result = subprocess.run([ffmpeg, '-v', 'error', '-threads', '1', '-i', str(photo), '-vf',
                             ZOOM.format(frames=1), '-frames:v', '1', '-threads', '1', '-c:v', 'png',
                             '-f', 'image2pipe', 'pipe:1'], check=True, capture_output=True, timeout=20)
    # The center of the first frame is clear of the headline, caption and
    # photo label. Check the encoded body against the bound photo, not a label.
    box = (36, 470, 1044, 830)
    with Image.open(BytesIO(result.stdout)) as expected:
        diff = ImageChops.difference(decoded_frame(video, ffmpeg, 0).crop(box), expected.convert('RGB').crop(box))
    if max(ImageStat.Stat(diff).mean) > 8 or any(high > 55 for _, high in diff.resize((22, 12), Image.Resampling.BOX).getextrema()):
        raise ValueError('Encoded Hot opener differs from its licensed photo')
