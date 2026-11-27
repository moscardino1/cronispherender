"""Bounded in-attempt visual query shape repairs."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.evening_script import repair_visual_metadata, repair_visual_plans
from tools.visual_subject_plan import VisualPlanError


def episode():
    return {'scenes': [
        {'narration': 'Lawmakers passed the law.', 'visual_query': 'lawmakers debating'},
        {'narration': 'The law concerns a chatbot toy.', 'visual_query': 'chatbot toy'},
        {'narration': 'Parents want protection for children.', 'visual_query': 'parents talking'},
        {'narration': 'A calendar shows when the ban begins.', 'visual_query': 'calendar'},
    ]}


def error():
    return VisualPlanError(4, 'calendar', (), 'scene narration', 'visual query must contain 2–6 words')


class RepairShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.draft=episode()
        self.original_narration=[s['narration'] for s in self.draft['scenes']]

    def run_plan(self, answers):
        counters={}
        with patch('tools.openrouter_client.generate_json', side_effect=[{'visual_query':q} for q in answers]) as generate:
            repair_visual_plans(self.draft, 'free:free', self.folder, 0, counters)
        self.assertEqual([s['narration'] for s in self.draft['scenes']], self.original_narration)
        return counters,generate

    def test_one_word_reprompt_uses_one_scene_attempt(self):
        counters,generate=self.run_plan(['calendar','store calendar display'])
        self.assertEqual(counters,{4:1})
        self.assertEqual(generate.call_count,2)
        self.assertIn('2–6',json.loads(generate.call_args_list[1].kwargs['user'])['shape_defect'])
        self.assertIn('2–6',generate.call_args_list[0].kwargs['system'])
        self.assertEqual(self.draft['scenes'][3]['visual_query'],'store calendar display')

    def test_two_seven_word_answers_then_valid(self):
        counters,generate=self.run_plan(['one two three four five six seven']*2+['calendar close up'])
        self.assertEqual(counters,{4:1})
        self.assertEqual(generate.call_count,3)

    def test_duplicate_query_is_normalized_and_reprompted(self):
        counters,generate=self.run_plan(['  LAWMAKERS   debating ', 'calendar close up'])
        self.assertEqual(counters,{4:1})
        self.assertIn('duplicates',json.loads(generate.call_args_list[1].kwargs['user'])['shape_defect'])

    def test_three_bad_answers_raise_and_next_outer_attempt_can_succeed(self):
        with patch('tools.openrouter_client.generate_json',return_value={'visual_query':'calendar'}):
            with self.assertRaisesRegex(VisualPlanError,'repair returned out-of-shape query'):
                repair_visual_metadata(self.draft,error(),'free:free',self.folder,0)
        self.assertEqual(self.draft['scenes'][3]['visual_query'],'calendar')
        counters,generate=self.run_plan(['calendar']*3+['calendar close up'])
        self.assertEqual(counters,{4:2})
        self.assertEqual(generate.call_count,4)

    def test_valid_first_answer_is_accepted(self):
        counters,generate=self.run_plan(['calendar close up'])
        self.assertEqual(counters,{4:1})
        self.assertEqual(generate.call_count,1)

    def test_empty_or_valid_unchanged_retain_existing_error(self):
        for rejected,returned in [('', ''),('calendar close up','calendar close up')]:
            with self.subTest(returned=returned):
                draft=copy.deepcopy(self.draft); draft['scenes'][3]['visual_query']=rejected
                with patch('tools.openrouter_client.generate_json',return_value={'visual_query':returned}) as generate:
                    with self.assertRaisesRegex(VisualPlanError,'repair returned an empty or unchanged query'):
                        repair_visual_metadata(draft,error(),'free:free',self.folder,0)
                    self.assertEqual(generate.call_count,1)

    def test_fixture_completes_without_narration_mutation(self):
        counters,_=self.run_plan(['calendar','calendar close up'])
        self.assertEqual(counters[4],1)
        self.assertEqual(len(list((self.folder/'visual_diagnostics').rglob('*.json'))),2)

if __name__=='__main__': unittest.main()
