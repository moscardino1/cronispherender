# Private Origins archive pilot

This change proves that a tracked story can start with archive footage and still use the existing Tech Origins editor, voice, caption timings, video renderer, opening title, follow card and QA. It does not edit the calendar, discovery, the delivery queue, Render, or the Instagram publisher. The one test episode does not exist in the production calendar, and the production receiver rejects it even before looking up an assignment. No free-text archives, external manifests or publication options are accepted.

## Local review

From the repo root, with the dependencies in `requirements-evening.txt`, FFmpeg and FFprobe installed:

```sh
python -m tools.origins_archive_preview --pilot tiros-1 --allow-network --output /tmp/tiros-private-review
```

Choose a new output path. This narrowly opted-in command downloads two pinned public NASA assets and uses the existing free review and Edge voice providers. It reads review credentials only from the process environment (`OPENROUTER_API_KEY`, `OPENROUTERKEY`, or `GROQ_API_KEY`); it does not load a repo `.env`. Do not put credentials into a command line, commit, log, or artifacts. If the free reviewer is unavailable, the command stops and writes `archive_result.json` with the failed stage. A failed or mocked review is not publication approval. The downloaded master, finished export and reports stay in the local 0700 output directory.

- `archive/preflight.json`: archive asset bytes, segment crops, sampled frames and source basis, before the editor runs.
- `archive_result.json`: status and `published: false`, including if independent review is unavailable.
- `prepublish_qa.json`: ordinary encoded video checks plus local-only archive evidence when the run finishes.
- `tech-history.mp4`, `reel_cover.jpg`, `caption.txt`: the reviewed private result only if the command completes. The cover uses the pinned NASA photograph and brown pilot treatment; the moving reel does not open on a still. The final card says "stories behind the tech", not "new story every day". No other lane changes.

The TIROS reel is already on Instagram. Do not publish this pilot, remove its marker, reuse its artifact, or add it to the catalog. The NASA retrospective specifically attributes historical TIROS material to NOAA Central Library, but NOAA's blanket image-use policy does not cover videos. The pilot records only an internal-review basis for its excerpts. The next production candidate must be an unpublished story with documented release rights, a matched assignment, real independent editorial review and a successful no-post test of the current receiver, dedupe and pacing. Automatic archive discovery and the three-slot calendar are separate changes.

```sh
python -m pytest -q tests/test_origins_archive_preview.py
```

## Diagnostics and possible future resume

The pilot logs only fixed stage names, so a provider error can be placed at the writer/repair, independent critic, or headline-source check without logging prompts, source text or model responses. The tracked TIROS why-it-matters sentence starts as a draft, saving a separate drafting call. It still goes through the same caption checks and the independent critic. The separate headline/source match still runs before speech. HTTP 200 is not an editorial verdict; HTTP 429 without explicit provider reset details is not proof of either a minute or daily cap.

A later change can make the existing validated editorial plan and headline evidence resumable in an approved private, agent-controlled directory. A pending draft may be stored separately, but must never authorize rendering. Bind atomic checkpoint records to the exact pilot, private-preview mode, episode/date, source text and candidate/title hashes, footage/plan and policy/prompt hashes, stage, model eligibility and remaining attempts. Run the existing validators on restore, including the independent critic's approved scene evidence and the exact headline/source passage match. An episode, asset, correction, prompt, source or applicable policy change invalidates that stage and its downstream records. Never use a 429, malformed verdict, mocked review, public workflow artifact or arbitrary caller file as approval. This patch does not add resume storage or recover files from a completed Actions job.
