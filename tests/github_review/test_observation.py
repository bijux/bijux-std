"""Exercise actual bounded pagination and racing current-head observations."""
from pathlib import Path
import copy
import runpy
import unittest

from .test_decisions import pr,review,ids
ROOT=Path(__file__).resolve().parents[2]
POLICY=runpy.run_path(str(ROOT/'shared/bijux-gh/policy/reviews.py'))


class ObservationTests(unittest.TestCase):
    def test_rest_and_independent_graphql_census_paginate_more_than_one_hundred(self):
        rows=[review(i) for i in range(1,136)]
        requests=[]
        class Fixture(POLICY['API']):
            repository='bijux/fixture'
            def request(self,path,query=None):
                requests.append((path,query))
                if query:
                    after=query['variables']['after'];page=rows[:100] if after is None else rows[100:]
                    return {'data':{'repository':{'pullRequest':{'reviews':{'totalCount':len(rows),
                        'nodes':[dict(id=row['node_id'],fullDatabaseId=str(row['id'])) for row in page],
                        'pageInfo':dict(hasNextPage=after is None,endCursor='next' if after is None else 'last')}}}}}
                return rows[:100] if path.endswith('page=1') else rows[100:]
        api=object.__new__(Fixture)
        actual=api.pages('/pulls/12/reviews');expected=api.census(12)
        self.assertEqual(actual,rows);self.assertEqual(expected,ids(rows));self.assertEqual(len(requests),4)

    def test_missing_page_changed_total_duplicate_and_cursor_loop_block(self):
        for mutation in ('missing','total','duplicate','cursor'):
            class Fixture(POLICY['API']):
                repository='bijux/fixture'
                def request(self,path,query=None):
                    after=query['variables']['after']
                    nodes=[dict(id='r'+str(i),fullDatabaseId=str(i)) for i in range(1,101)]
                    if after:
                        if mutation=='duplicate':nodes=[nodes[0]]
                        else:nodes=[]
                    return {'data':{'repository':{'pullRequest':{'reviews':dict(
                        totalCount=102 if after and mutation=='total' else 101,nodes=nodes,
                        pageInfo=dict(hasNextPage=not after or mutation=='cursor',endCursor='same'))}}}}
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):object.__new__(Fixture).census(12)

    def test_complete_unfiltered_timeline_reconciles_global_total_before_label_selection(self):
        nodes=[dict(id='timeline-'+str(index),__typename='LabeledEvent' if index<3 else 'IssueComment') for index in range(13)]
        class Fixture(POLICY['API']):
            repository='bijux/fixture'
            def request(self,path,query=None):
                self.query=query['query']
                return {'data':{'repository':{'pullRequest':{'timelineItems':dict(totalCount=13,
                    nodes=self.nodes,pageInfo=dict(hasNextPage=False,endCursor='last'))}}}}
        api=object.__new__(Fixture);api.nodes=nodes
        actual=api.census(12,'timelineItems')
        self.assertEqual([row['node_id'] for row in actual],['timeline-'+str(index) for index in range(3)])
        self.assertNotIn('itemTypes:',api.query)
        api.nodes=nodes[:-1]
        with self.assertRaisesRegex(ValueError,'omitted a member'):api.census(12,'timelineItems')
        api.nodes=nodes[:3]
        with self.assertRaisesRegex(ValueError,'omitted a member'):api.census(12,'timelineItems')

    def test_fresh_head_change_during_collection_is_refused(self):
        rows=[review(1,'APPROVED',by_owner=True)]
        class Fixture:
            calls=0
            def rest(self,path):
                self.calls+=1;current=pr()
                if self.calls>1:current['head']['sha']='c'*40
                return current
            def pages(self,path):return rows
            def census(self,number):return ids(rows)
        with self.assertRaises(ValueError):POLICY['observe'](Fixture(),12,100)

    def test_repeated_complete_observation_qualifies_current_head(self):
        rows=[review(1,'APPROVED',by_owner=True)]
        class Fixture:
            def rest(self,path):return pr()
            def pages(self,path):return rows
            def census(self,number):return ids(rows)
        result=POLICY['observe'](Fixture(),12,100)
        self.assertEqual(result['head_sha'],'a'*40)

    def test_renderer_is_deterministic_and_keeps_default_source_unchanged(self):
        module=runpy.run_path(str(ROOT/'shared/bijux-gh/policy/render_approval.py'))
        first=module['render']();self.assertEqual(first,module['render']())
        self.assertEqual(first,(ROOT/'shared/bijux-gh/ci/review-decision.yml').read_text())
        self.assertNotIn('github.event_path',first)
        self.assertIn("os.environ['GITHUB_EVENT_PATH']",first)
        self.assertNotIn('actions/checkout',first)
        self.assertNotIn('id-token:',first)
        self.assertIn('latest_state_by_user',(ROOT/'shared/bijux-gh/workflows/pr-approval-policy.yml').read_text())
