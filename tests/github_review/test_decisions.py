"""Reject incomplete stale or nonhuman review and self-signoff populations."""
from pathlib import Path
import copy
import runpy
import unittest

ROOT=Path(__file__).resolve().parents[2]
POLICY=runpy.run_path(str(ROOT/'shared/bijux-gh/policy/reviews.py'))


def user(owner=False):return dict(id=222414480 if owner else 99,login='bijux' if owner else 'contributor',type='User')

def pr(owner=False):
    return dict(number=12,user=user(owner),state='open',draft=False,labels=[],
                head=dict(sha='a'*40,ref='feature',repo=dict(id=100)),
                base=dict(sha='b'*40,ref='main',repo=dict(id=100)))

def review(identifier,state='COMMENTED',*,by_owner=False,head='a'*40):
    return dict(id=identifier,node_id='review-'+str(identifier),state=state,user=user(by_owner),
                submitted_at='2026-12-27T10:00:00Z',commit_id=head)

def ids(rows):return [{key:row[key] for key in ('id','node_id')} for row in rows]


class ReviewDecisionTests(unittest.TestCase):
    def test_owner_on_later_page_and_later_comment_preserve_decisive_approval(self):
        rows=[review(i) for i in range(1,135)]+[review(135,'APPROVED',by_owner=True),review(136,by_owner=True)]
        decision=POLICY['evaluate'](pr(),list(reversed(rows)),ids(rows))
        self.assertEqual(decision['decision'],dict(kind='independent-owner-review',review_id=135))
        self.assertEqual(len(decision['expected_review_ids']),136)

    def test_changes_requested_dismissal_new_head_and_incomplete_pages_block(self):
        rows=[review(1,'APPROVED',by_owner=True)]
        for state in ('CHANGES_REQUESTED','DISMISSED'):
            population=rows+[review(2,state,by_owner=True),review(3,by_owner=True)]
            with self.subTest(state=state),self.assertRaises(ValueError):POLICY['evaluate'](pr(),population,ids(population))
        current=pr();current['head']['sha']='c'*40
        with self.assertRaises(ValueError):POLICY['evaluate'](current,rows,ids(rows))
        with self.assertRaises(ValueError):POLICY['evaluate'](pr(),[],ids(rows))
        with self.assertRaises(ValueError):POLICY['evaluate'](pr(),rows,ids(rows)+[dict(id=2,node_id='review-2')])
        with self.assertRaises(ValueError):POLICY['evaluate'](pr(),rows+rows,ids(rows))

    def test_draft_or_bot_dependency_proposals_never_produce_human_approval(self):
        rows=[review(1,'APPROVED',by_owner=True)]
        for key,value in [('draft',True),('state','closed'),('user',dict(id=99,login='dependabot[bot]',type='Bot'))]:
            current=pr();current[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):POLICY['evaluate'](current,rows,ids(rows))
        rows[0]['user']['id']=99
        with self.assertRaises(ValueError):POLICY['evaluate'](pr(),rows,ids(rows))

    def signoff(self):
        current=pr(True);current['labels']=[dict(name='owner-self-signoff')]
        comments=[dict(id=7,node_id='comment-7',user=user(True),body='owner-self-signoff: '+'a'*40,
                       created_at='2026-12-27T10:00:00Z',updated_at='2026-12-27T10:00:00Z',performed_via_github_app=None)]
        events=[dict(id=8,node_id='event-8',event='labeled',label=dict(name='owner-self-signoff'),
                     actor=user(True),created_at='2026-12-27T10:00:01Z')]
        return current,comments,events

    def decide_signoff(self,current,comments,events,*,expected_comments=None,expected_events=None):
        return POLICY['evaluate'](current,[],[],comments=comments,events=events,
            expected_comments=[{**row,'edit_history_clear':True} for row in ids(comments)] if expected_comments is None else expected_comments,
            expected_events=[dict(node_id=row['node_id']) for row in events] if expected_events is None else expected_events)

    def test_explicit_head_bound_owner_signoff_is_distinct_from_independent_review(self):
        current,comments,events=self.signoff()
        decision=self.decide_signoff(current,comments,events)
        self.assertEqual(decision['decision'],dict(kind='owner-self-signoff',comment_id=7,label_event_id=8))
        with self.assertRaises(ValueError):self.decide_signoff(current,[],events)

    def test_spoofed_edited_revoked_or_stale_owner_signoff_is_refused(self):
        for mutation in ('head','label','actor','edited','comment-author','revoked','unlabeled','hidden-comment','hidden-event','coarse-timestamp-edit'):
            current,comments,events=self.signoff();options={}
            if mutation=='head':current['head']['sha']='c'*40
            elif mutation=='label':current['labels']=[]
            elif mutation=='actor':events[0]['actor']=user()
            elif mutation=='edited':comments[0]['updated_at']='2026-12-27T10:00:01Z'
            elif mutation=='comment-author':comments[0]['user']=user()
            elif mutation=='revoked':comments.append({**comments[0], 'id':9,'node_id':'comment-9','body':'revoke-owner-self-signoff: '+'a'*40})
            elif mutation=='unlabeled':events.append({**events[0], 'id':9,'node_id':'event-9','event':'unlabeled'})
            elif mutation=='hidden-comment':options['expected_comments']=ids(comments)+[dict(id=10,node_id='comment-10')]
            elif mutation=='coarse-timestamp-edit':options['expected_comments']=[{**row,'edit_history_clear':False} for row in ids(comments)]
            elif mutation=='hidden-event':options['expected_events']=[dict(node_id='event-8'),dict(node_id='event-10')]
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.decide_signoff(current,comments,events,**options)
