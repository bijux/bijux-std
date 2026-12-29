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

    def test_label_census_uses_complete_selected_pages_without_trusting_global_count_as_subset_count(self):
        nodes=[dict(id='timeline-'+str(index),__typename='LabeledEvent') for index in range(3)]
        class Fixture(POLICY['API']):
            repository='bijux/fixture'
            def request(self,path,query=None):
                self.query=query['query']
                return {'data':{'repository':{'pullRequest':{'timelineItems':dict(totalCount=13,
                    nodes=self.nodes,pageInfo=dict(hasNextPage=False,endCursor='last'))}}}}
        api=object.__new__(Fixture);api.nodes=nodes
        actual=api.census(12,'timelineItems')
        self.assertEqual([row['node_id'] for row in actual],['timeline-'+str(index) for index in range(3)])
        self.assertIn('itemTypes:[LABELED_EVENT,UNLABELED_EVENT]',api.query)
        api.nodes=[dict(id='unrelated',__typename='PullRequestReview')]
        with self.assertRaisesRegex(ValueError,'unrelated timeline node'):api.census(12,'timelineItems')

    def test_unrelated_missing_review_timeline_node_does_not_hide_missing_label_evidence(self):
        from .test_decisions import ReviewDecisionTests
        current,comments,events=ReviewDecisionTests().signoff()
        reviews=[review(1,by_owner=True)]
        class Fixture(POLICY['API']):
            repository='bijux/fixture'
            hidden=False
            def request(self,path,query=None):
                if not query:
                    if '/reviews?' in path:return copy.deepcopy(reviews)
                    if '/comments?' in path:return copy.deepcopy(comments)
                    if '/events?' in path:return copy.deepcopy(events)
                    return copy.deepcopy(current)
                text=query['query']
                connection='timelineItems' if 'timelineItems(' in text else 'comments' if 'comments(' in text else 'reviews'
                if connection=='timelineItems':
                    self.query=text
                    nodes=[] if self.hidden else [dict(id=events[0]['node_id'],__typename='LabeledEvent')]
                    total=17  # Includes an unrelated inline-only review absent from timeline nodes.
                else:
                    rows=comments if connection=='comments' else reviews
                    nodes=[dict(id=row['node_id'],fullDatabaseId=str(row['id'])) for row in rows];total=len(nodes)
                    if connection=='comments':
                        for row in nodes:row.update(lastEditedAt=None,editor=None,includesCreatedEdit=False,createdViaEmail=False)
                return {'data':{'repository':{'pullRequest':{connection:dict(totalCount=total,
                    nodes=nodes,pageInfo=dict(hasNextPage=False,endCursor='last'))}}}}
        api=object.__new__(Fixture)
        self.assertEqual(POLICY['observe'](api,12,100)['decision']['kind'],'owner-self-signoff')
        api.hidden=True
        with self.assertRaisesRegex(ValueError,'Native population differs'):
            POLICY['observe'](api,12,100)
        api.hidden=False
        events.append({**events[0],'id':9,'node_id':'event-9','event':'unlabeled'})
        with self.assertRaisesRegex(ValueError,'Native population differs'):
            POLICY['observe'](api,12,100)

    def test_selected_label_pages_refuse_changed_total_duplicates_and_incomplete_cursors(self):
        for mutation in ('valid','total','duplicate','short','cursor'):
            class Fixture(POLICY['API']):
                repository='bijux/fixture'
                def request(self,path,query=None):
                    after=query['variables']['after']
                    nodes=[dict(id='event-'+str(i),__typename='LabeledEvent') for i in range(100)]
                    if after:nodes=[dict(id='event-100',__typename='UnlabeledEvent')]
                    if mutation=='duplicate' and after:nodes=[dict(id='event-0',__typename='LabeledEvent')]
                    if mutation=='short' and not after:nodes=nodes[:-1]
                    return {'data':{'repository':{'pullRequest':{'timelineItems':dict(
                        totalCount=251 if mutation=='total' and after else 250,nodes=nodes,
                        pageInfo=dict(hasNextPage=not after or mutation=='cursor',endCursor='same' if mutation=='cursor' else 'next' if not after else 'last'))}}}}
            api=object.__new__(Fixture)
            if mutation=='valid':self.assertEqual(len(api.census(12,'timelineItems')),101)
            else:
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):api.census(12,'timelineItems')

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
