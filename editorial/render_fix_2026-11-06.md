# November 6: mixed stock clips restarted the opening-card timeline

The failed Tech Files run 42302229124 reached the export-duration guard. Its
50.182-second narrated body should export to 59.182 seconds with the silent
three-second opening and six-second ending. It instead exported 35.433 seconds.
The Origins backup and the November 5 news recovery failed at the same guard.

The production body concatenates 25fps stock clips with different colour
metadata (smpte170m and bt709). FFmpeg reinitialized the final filter graph at
those boundaries, resetting STARTPTS and tpad state. The previous continuous
30fps test source could not expose this production input condition.

The card export now disables video-filter reinitialization for its fixed-size
portrait body, preserving timing across colour metadata changes. The duration
guard remains strict and reports expected/measured/body/opening/ending seconds.
No speech, frame verification or evidence checks are bypassed.

A new encoded regression concatenates two 25fps clips with different colour
matrices, a fractional duration and 96kHz audio. It fails with the original
exporter and passes with the fix, including silence during the cover, the first
captioned frame after the cover, and the final series card. It runs in CI.
The actual failed Tech Files body also exports successfully at 59.182 seconds.

Production was also floating on ubuntu-latest (the failed run used Ubuntu 26.04
and FFmpeg 8), while render validation uses Ubuntu 22.04. The four production
Reel workflows now use the same named runner image as validation. Existing
ffmpeg/ffprobe installations are reused instead of updating packages every run.
