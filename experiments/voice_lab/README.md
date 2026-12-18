# Cronisphere voice lab

Make a private voice audition or a captioned preview of the existing Tech, Drawn phone-heat episode. The preview reuses Cronisphere's cartoon renderer and cover and end-card designs. All voice inference runs on the local CPU. Only dependency installation and the initial public model download need internet access. Chatterbox Turbo is English-only and has MIT-licensed weights.

## One-time setup

From the repository root, use Python 3.11 and FFmpeg with `libx264`, `aac` and the `subtitles` filter.

```sh
uv venv --python 3.11 local_output/voice_lab/.venv
source local_output/voice_lab/.venv/bin/activate
uv pip install -r experiments/voice_lab/requirements.txt
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 hf download ResembleAI/chatterbox-turbo \
  ve.safetensors t3_turbo_v1.safetensors s3gen_meanflow.safetensors \
  tokenizer_config.json special_tokens_map.json added_tokens.json vocab.json merges.txt \
  --revision 749d1c1a46eb10492095d68fbcf55691ccf137cd \
  --local-dir local_output/voice_lab/model
```

Place your reference WAV at `local_output/voice_lab/reference.wav`, or point to an existing file. Use a clean recording with one speaker and more than five seconds of speech. `--reference-start` can skip a lead-in. The experiment uses up to 20 seconds of reference audio from that point.

## Render a reel or audition a new script

```sh
HF_HUB_OFFLINE=1 python -m experiments.voice_lab.render \
  --reference local_output/voice_lab/reference.wav
```

The command prints a new directory under `local_output/voice_lab/` containing `voice-reel.mp4`, the lossless `narration.wav`, and `preview.json`. Scene changes use the measured audio lengths. Caption word timing within each scene is estimated because the voice model returns audio without word boundaries.

To try new narration, pass `--text-file /path/to/script.txt` with one short paragraph per line, up to 50 words per paragraph. This produces an audio-only audition. The reference, model files, and exports all stay local. The lab has no production schedule or publishing integration.
