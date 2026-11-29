from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from tools.dataviz import validate_chart_spec, parse_wikitext_tables, render_chart_frame, render_chart_segment
from tools.preview_dataviz import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def example():
    return (json.loads((ROOT / 'editorial/examples/transistor_counts.json').read_text()),
            (ROOT / 'editorial/examples/transistor_counts_source.txt').read_text())


def test_pinned_example_is_valid(example):
    spec, text = example
    assert len(validate_chart_spec(spec, text)['series'][0]['points']) == 5


@pytest.mark.parametrize('mutation', ['wrong_y', 'hidden_y', 'model_number', 'wrong_quote', 'unordered', 'few', 'computed_title', 'missing_unit'])
def test_source_and_numeric_validation_rejects_invalid(example, mutation):
    spec, text = deepcopy(example)
    points = spec['series'][0]['points']
    if mutation == 'wrong_y': points[0]['y'] = 999999
    elif mutation == 'hidden_y': points[0]['y'] = 2300  # Appears only in a source comment.
    elif mutation == 'model_number': points[0]['y'] = 4004  # Processor name, not its count.
    elif mutation == 'wrong_quote': points[0]['source_quote'] = 'a quote absent from the source'
    elif mutation == 'unordered': points.reverse()
    elif mutation == 'few': del points[2:]
    elif mutation == 'computed_title': spec['title'] = 'Transistors double every two years'
    elif mutation == 'missing_unit': spec['unit'] = 'imaginary units'
    with pytest.raises(ValueError): validate_chart_spec(spec, text)


def test_wikitext_rows_keep_original_cell_and_footnotes():
    tables = parse_wikitext_tables('{| class="wikitable"\n! Year !! Count\n|-\n| 1971\n| 2,250<ref>citation</ref>\n|-\n| 1972 || 3,500\n|}')
    assert tables == [[['1971', '2,250<ref>citation</ref>'], ['1972', '3,500']]]


def test_frames_deterministic_and_chart_appears(example):
    spec, _ = example
    first = render_chart_frame(spec, 0, 120)
    last = render_chart_frame(spec, 119, 120)
    assert hashlib.sha256(first.tobytes()).digest() == hashlib.sha256(render_chart_frame(spec, 0, 120).tobytes()).digest()
    assert first.tobytes() != last.tobytes()


def test_cli_refuses_invalid_spec(example, tmp_path):
    spec, text = example
    spec['unit'] = 'made up units'
    path = tmp_path / 'spec.json'; path.write_text(json.dumps(spec))
    source = tmp_path / 'source.txt'; source.write_text(text)
    with pytest.raises(ValueError, match='Unit missing'):
        main(['--spec', str(path), '--source-text', str(source), '--output', str(tmp_path / 'out')])


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='ffmpeg required')
def test_four_second_chart_render(example, tmp_path):
    import subprocess
    spec, _ = example
    output = render_chart_segment(spec, tmp_path / 'chart.mp4', 4, shutil.which('ffmpeg'), shutil.which('ffprobe'))
    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height:format=duration', '-of', 'json', str(output)], text=True))
    assert (probe['streams'][0]['width'], probe['streams'][0]['height']) == (1080, 1920)
    assert abs(float(probe['format']['duration']) - 4) < .05
