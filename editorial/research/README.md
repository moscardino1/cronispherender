# Wikipedia technology story pool

`wikipedia_technology_stories.json` holds 200 distinct technology story leads
collected from the English Wikipedia API, balanced across 12 subject areas. Each
record includes a short Wikipedia lead excerpt, its page URL and permanent
revision URL, the revision timestamp, retrieval date, and attribution and
license information. The text is an **excerpt from the cited page**, not an
original script or a claim that all facts have been independently checked.

To rebuild the pool, with no model/API key required:

```sh
python -m tools.wikipedia_tech_stories --count 200 --resume
```

Use `--topics path.json` to choose another grouped topic list, or `--output
path.json` for a different destination. The collector interleaves categories,
resolves redirects and excludes duplicate pages, disambiguation pages, and
known existing Origins topics. Requests are batched; temporary network and
rate-limit failures use bounded backoff. A `.partial` file is written after each
batch and `--resume` continues it when the topic list and requested count match.
A complete output file is replaced only after the requested count is collected.
Set `WIKIPEDIA_USER_AGENT` to a descriptive app name and contact if using a
different deployment.

Wikipedia text is reusable under its applicable license, generally Creative
Commons Attribution-ShareAlike 4.0. Keep the page attribution, revision link and
license notice with any reuse or adaptation. See the [Wikimedia terms of use](https://foundation.wikimedia.org/wiki/Terms_of_Use)
and [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Images and
video have separate licenses and are not collected by this script.

These records are **source leads**, not completed videos, and the current Origins
scheduler does not automatically consume this research file. To make a Reel,
the automated production workflow must still create an original, coherent
script, check claims against the article, select licensed relevant moving
footage, and run the existing pre-publish checks. This collector does not publish,
change schedules, require human approval, or alter the reviewed catalog.
