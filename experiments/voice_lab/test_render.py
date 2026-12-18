from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from experiments.voice_lab import render
from tools import tech_drawn_render as drawn


class VoiceLabTimingTests(unittest.TestCase):
    def test_scene_and_caption_timing_uses_generated_sample_counts(self):
        script = ["Your phone gets hot.", "Then it slows down."]
        words, scenes = render.time_script(script, [72000, 96000], 24000)

        self.assertEqual(scenes, [
            {"id": 1, "start": 0.0, "end": 3.0},
            {"id": 2, "start": 3.0, "end": 7.0},
        ])
        self.assertEqual(words[4], {"text": "Then", "start": 3.0, "end": 3.0 + 16 / 15})
        self.assertEqual(words[-1]["end"], 7.0)
        drawn.validate_words(words, 7.0, script)
        with TemporaryDirectory() as directory:
            captions = Path(directory) / "captions.ass"
            self.assertEqual(drawn.write_ass(captions, words, scene_bounds=scenes), 2)
            cues = [line for line in captions.read_text().splitlines() if line.startswith("Dialogue:")]
            self.assertIn("0:00:00.00,0:00:03.00", cues[0])
            self.assertIn("0:00:03.00,0:00:07.00", cues[1])
