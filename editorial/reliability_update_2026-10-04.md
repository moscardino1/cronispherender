# Reliability and Tech Origins update — 4 October 2026

- Instagram insights has no cron trigger. Its workflow is disabled; it can be
  enabled manually if the owner later wants a one-off collection.
- Carousel copy now uses the same independent Groq Free service when OpenRouter
  fails, including daily quota exhaustion. A preferred OpenRouter model must
  remain in the available free catalog before it is requested.
- The daily carousel workflow passes the existing Actions `GROQ_API_KEY` to the
  authenticated Render POST over HTTPS. Render passes it only to the generation
  subprocess environment. It is not stored in job status, files or server-wide
  environment variables. Initial triggers and recovery triggers both carry it.
  The endpoint accepts this header only after scheduled-job authentication.
- Missing credentials or invalid copy still fail visibly. Provider failure never
  becomes a placeholder post. Terminal exceptions take priority over earlier
  provider warnings in the failure summary.
- Tech Origins stays daily at 15:30 Eastern with existing catch-up and duplicate
  protection. Four appended, source-reviewed episodes extend the queue through
  15 October. This series uses reviewed scripts and free speech, avoiding live
  writing-model availability as a dependency.

The free services can still be unavailable. These changes remove known causes
and add an independent recovery path; they do not guarantee uninterrupted APIs.
