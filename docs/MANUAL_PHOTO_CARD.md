# Manual White Meme cover colors

The local photo-card preview keeps the existing 1080×1920 frame, separate real subject photo, blue series chip, dark headline block and photo credit. Only the paper color rotates. White stays in the bright six-color palette with hot pink, black, yellow, red and green. The shuffle skips the two most recent colors and favors colors not seen in the last four manual photo-cards.

From the repository root, use a cleared subject photo and the exact reviewed facts and credit:

```sh
python -m tools.manual_photo_card --story-id example-story --recent white \
  --photo /path/to/cleared-photo.jpg --headline 'Reviewed headline' \
  --credit 'Archive photo: source' --out /path/to/new-review-directory
```

Use the latest confirmed manual photo-card colors first in `--recent`. The two matching SpaceX and Webb covers were both white, so `--recent white white` is the initial history after Webb unless a newer eligible cover is confirmed. Review `grid_preview.png`, the centered 3:4 crop of the exported `reel_cover.jpg`. Keep both with `cover_color.json` in the review folder. Use the same files on retries. A changed cover needs its own review. Add a color to history only after the Instagram post is confirmed; failed previews, discarded drafts and retries do not consume a color. If another manual photo-card is published before an approved draft goes live, check the sequence again rather than silently changing the reviewed JPEG. This command cannot post anything.

## Scheduled reels are separate

Scheduled White Story and the current hand-picked News workflow use the full-bleed `tools.white_story.cover_image`, not this manual photo card. The opening, cover, clip evidence and QA are routes with separate contracts. Never recolor the saved JPEG after QA or swap a cover into an already-rendered or approved checkpoint.

For a separate automated rollout, put the photo-card choice in the new-export route only, using the same reviewed topic-frame or another independently approved, rights-cleared image if available. Teach QA to validate the new composition, 3:4 crop, source evidence and exact digest while retaining the legacy validator for queued exports. Keep the video and Origins unchanged. Before promising no repeats across manual and automated posts, use one confirmed cover-color history or reconcile each publication into the same history. The existing automated clock does not include the manual Instagram posts. Use the pre-rendered color in the publish receipt and recheck against current history; hold or explicitly re-review a conflict rather than re-color an approved export. Verify the destination's separate-cover path, since resumable uploads cannot be assumed to preserve a standalone JPEG.
