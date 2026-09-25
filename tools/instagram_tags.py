"""Small, unique hashtag sets; never manufacture promotional engagement."""
import re

TAG = re.compile(r"(?<!\S)#([^\W\d]\w*)", re.UNICODE)
PROMOTIONAL = {"fyp", "foryou", "foryoupage", "viral", "explorepage", "follow",
               "followme", "followforfollow", "follow4follow", "f4f", "like4like",
               "likeforlike", "l4l", "likes", "instagood"}


def select_hashtags(tags: list[str]) -> list[str]:
    """Preserve model-ranked topic tags, reserve one place for the brand."""
    selected = []
    seen = {"cronisphere"}
    for raw in tags:
        for match in TAG.finditer(str(raw)):
            name = match.group(1)
            key = name.casefold()
            if key in seen or key in PROMOTIONAL:
                continue
            seen.add(key)
            selected.append("#" + name)
            if len(selected) == 4:
                return selected + ["#Cronisphere"]
    return selected + ["#Cronisphere"]


def prepare_instagram_caption(caption: str) -> str:
    """Enforce the same limit for old content and non-generator publishing paths."""
    tags = [match.group(0) for match in TAG.finditer(caption)]
    if not tags:
        return caption
    text = TAG.sub("", caption)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text).strip()
    return text + "\n\n" + " ".join(select_hashtags(tags))
