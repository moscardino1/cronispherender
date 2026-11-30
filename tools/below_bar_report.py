"""Best-effort audit of accepted footage and narration below the prior bar."""
from pathlib import Path
import json
import os

_ENTRIES = []


def record(lane, date, scene, check, required, observed, detail):
    entry = {'lane': lane, 'editorial_date': date, 'scene': scene, 'check': check,
             'old_bar': required, 'observed': observed, 'detail': detail}
    if entry not in _ENTRIES:
        _ENTRIES.append(entry)
    return entry


def collect(folder, lane, day):
    """Reconstruct only from the final saved script and accepted media."""
    folder = Path(folder)
    def read(name, default):
        try:
            return json.loads((folder / name).read_text())
        except (OSError, ValueError, TypeError):
            return default
    script = read('script.json', {})
    quality = read('video_quality.json', {})
    visuals = quality.get('scene_visuals') or quality.get('source_end_card', {}).get('scene_visuals') or []
    final = quality.get('automated_review', {}).get('final_scenes', [])
    for i, meta in enumerate(visuals):
        review = meta.get('visual_review', {})
        verdicts = [review.get('verdict', {})]
        if i < len(final): verdicts.append(final[i].get('verdict', {}))
        boxes = [item.get('subject_box') for verdict in verdicts for item in verdict.get('evidence', []) if isinstance(item, dict)]
        areas = [(b[2] - b[0]) * (b[3] - b[1]) for b in boxes if isinstance(b, list) and len(b) == 4 and all(type(v) in (int, float) for v in b)]
        url = meta.get('stock_url', '')
        if areas and .03 <= min(areas) < .06:
            record(lane, day, i, 'min_subject_area_vs_old_0.06', .06, min(areas), {'what_passed': 'reviewed visible subject', 'source_url': url})
        marker = meta.get('below_bar')
        if isinstance(marker, dict):
            record(lane, day, i, 'below_bar_footage_score', marker.get('required'), marker.get('observed'),
                   {'what_passed': 'score-3 footage review', 'source_url': url, 'reviewer_reason': marker.get('reviewer_reason', '')})
    for warning in read('visual_diagnostics/visual_subject_warnings.json', []):
        if isinstance(warning, dict) and warning.get('check') == 'generic_visual_subject':
            scene = warning.get('scene')
            record(lane, day, scene - 1 if type(scene) is int else None, 'generic_visual_subject', 'specific supported subject',
                   warning.get('subject'), {'what_passed': 'generic visual subject sent to footage review',
                                            'source_url': script.get('source', {}).get('url', '')})
    try:
        from tools.evening_script import copy_tokens, copied_run_diagnostics, classify_copied_runs
        from tools.tech_video_editor import policy
    except ImportError:
        return  # The independently revertible copied-run change is absent.
    rules = policy()
    if 'copied_run_block_fraction' not in rules or 'copied_run_block_tokens' not in rules:
        return
    copy_bar = {'coverage': rules['copied_run_block_fraction'], 'longest_run': rules['copied_run_block_tokens']}
    sources = script.get('sources', [])
    if isinstance(sources, list) and sources:
        by_id = {s.get('id'): s for s in sources if isinstance(s, dict)}
        per_scene = False
        for i, scene in enumerate(script.get('scenes', [])):
            if not isinstance(scene, dict): continue
            support = [by_id.get(e.get('source_id'), {}) for e in scene.get('evidence', []) if isinstance(e, dict)]
            tokens = copy_tokens(' '.join(str(s.get('text', '')) for s in support))
            scene_windows = {tuple(tokens[j:j+10]) for j in range(len(tokens)-9)}
            scene_diagnostic = copied_run_diagnostics(copy_tokens(scene.get('narration', '')), scene_windows, tokens)
            if classify_copied_runs(scene_diagnostic, rules)[0] == 'warning':
                record(lane, day, i, 'copied_runs_advisory', copy_bar,
                       {'coverage': scene_diagnostic['covered_fraction'], 'longest_run': scene_diagnostic['longest_run']},
                       {'what_passed': 'limited source overlap', 'source_urls': [s.get('url', '') for s in support]})
                per_scene = True
        source_tokens = copy_tokens(' '.join(str(s.get('text', '')) for s in sources if isinstance(s, dict)))
        windows = {tuple(source_tokens[i:i+10]) for i in range(len(source_tokens)-9)}
        spoken = copy_tokens(' '.join(str(s.get('narration', '')) for s in script.get('scenes', []) if isinstance(s, dict)))
        diagnostic = copied_run_diagnostics(spoken, windows, source_tokens)
        if not per_scene and classify_copied_runs(diagnostic, rules)[0] == 'warning':
            record(lane, day, None, 'copied_runs_advisory', copy_bar,
                   {'coverage': diagnostic['covered_fraction'], 'longest_run': diagnostic['longest_run']},
                   {'what_passed': 'limited source overlap', 'source_urls': [s.get('url', '') for s in sources if isinstance(s, dict)]})


def write_report(folder, *, outcome='unknown'):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'shipped_below_bar.json'
    path.write_text(json.dumps(_ENTRIES, indent=2, ensure_ascii=False) + '\n')
    if summary := os.getenv('GITHUB_STEP_SUMMARY'):
        with open(summary, 'a') as stream:
            stream.write(f'\n## Shipped below bar\n\nOutcome: {outcome}. ')
            stream.write(f'{len(_ENTRIES)} recorded quality exceptions.\n')
            for entry in _ENTRIES:
                stream.write(f"- {entry['check']} (scene {entry['scene']}): {entry['observed']}\n")
    return path


def write_outcome_report(slot, day, outcome):
    """Never turn observability problems into a failed publishing run."""
    _ENTRIES.clear()
    try:
        folder = (Path('output/tech_history') / day if slot == 'origins' else
                  Path('output/tech_files') if slot == 'tech_files' else Path('output/evening_briefing'))
        try:
            collect(folder, slot, day)
        except Exception as exc:
            print(f'::warning::Could not collect below-bar audit: {type(exc).__name__}: {exc}', flush=True)
        write_report(folder, outcome=outcome)
    except Exception as exc:
        print(f'::warning::Could not write below-bar audit: {type(exc).__name__}: {exc}', flush=True)
