"""Regression cases; controlled detector outputs, real SQLite, no learned model."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from test_inventory_trace import TraceFixture
from backend.app.comparison import duplicate_check as checks
from backend.app.inventory import box_inventory_service as records
from backend.app.comparison import visual_similarity as vision
from backend.app.vision.proposal_review_policy import recover

class RiskAudit(TraceFixture):
    def test_drafts_only_show_notice_and_never_supply_comparison_pixels(self):
        current, _, decisions = self.prepare(1)
        draft, _, _ = self.prepare(1)
        folder = self.folder / 'data/reviews'
        for doc in (current, draft, dict(draft, review_id='other', session_id='other-session')):
            (folder / (doc['review_id'] + '.json')).write_text(json.dumps(doc), encoding='utf-8')
        with patch.object(checks, 'comparison_engine', side_effect=AssertionError('draft comparison')):
            report = checks.create_check(self.sid, current)
        self.assertEqual(checks.public_check_report(report)['excluded_draft_count'], 1)
        self.assertEqual(report['reference_image_count'], 0)
        self.assertEqual(report['results'][0]['default_decision'], 'new')
        self.assertEqual(set(report['image_fingerprints']), {current['image_url']})
        # An unrelated draft change cannot invalidate a confirmed-only comparison.
        (folder / (draft['review_id'] + '.json')).unlink()
        self.record((current, report['check_id'], decisions))
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0], 1)

    def test_session_scores_use_masked_threshold_only_for_matching_codes(self):
        # First four scores reproduce 18 Dec. Last two cover a missed repeat and the boundary.
        scores = [(.4197, .4866), (.4758, .4303), (.7814, .8279), (.8144, .8479),
                  (.496, .495), (.22, .40)]
        doc, _, _ = self.prepare(len(scores))
        for box, marker in zip(doc['human_review']['boxes'], [3, 16]):
            box['marker_id'] = marker
        self.record(self.prepare(2))

        def features(original, masked):
            # The two references are orthogonal, so only the first can match.
            def vector(score):
                return np.array([score, 0., np.sqrt(1 - score**2)])
            return dict(original=vector(original), masked=vector(masked), quality={'quality_ok': True})

        def embed(scene, boxes):
            if len(boxes) == len(scores):
                return {b['box_id']: features(*pair) for b, pair in zip(boxes, scores)}
            ordered = sorted(boxes, key=lambda b: b['bounds'][0])
            return {b['box_id']: dict(original=v, masked=v, quality={'quality_ok': True})
                    for b, v in zip(ordered, np.eye(3)[:2])}

        empty = (np.empty((0, 2)), np.empty((0, 2)))
        engine = SimpleNamespace(embed=embed, devices={'fixture'},
                                 match_scenes=lambda a, b: dict(original=empty, masked=empty))
        with patch.object(checks, 'comparison_engine', lambda: nullcontext(engine)):
            rows = checks.create_check(self.sid, doc)['results']
        self.assertEqual([r['default_decision'] for r in rows], ['new'] * 2 + ['pending'] * 4)
        self.assertEqual([r['requires_human_decision'] for r in rows], [False] * 2 + [True] * 4)
        for row in rows[2:]:
            self.assertEqual(row['automatic_reference']['reference_box_id'], 'box-1')
            self.assertIn('new_candidate', [c['outcome'] for c in row['comparisons']])

    def test_old_draft_sees_newer_committed_instance(self):
        early,_,_=self.prepare(1)
        later,_,decisions=self.prepare(1)
        later['created_at']='2026-10-29T00:01:00+00:00'
        self.record((later,checks.create_check(self.sid,later)['check_id'],decisions))
        engine=SimpleNamespace(embed=lambda scene,boxes:{b['box_id']:None for b in boxes},
                               match_scenes=lambda a,b:None,devices={'fixture'})
        with patch.object(checks,'comparison_engine',lambda:nullcontext(engine)),patch.object(checks,'compare_regions',return_value={'outcome':'suspected_duplicate','appearance':{'original':.9,'masked':.9},'quality':{'new':{'quality_ok':True},'recorded':{'quality_ok':True}}}):
            report=checks.create_check(self.sid,early)
        self.assertEqual(report['reference_count'],1)
        self.assertEqual(report['results'][0]['default_decision'],'pending')
        ref=report['results'][0]['comparisons'][0]['reference_instance_id']
        self.record((early,report['check_id'],[{'box_id':'box-1','decision':'duplicate','reference_instance_id':ref,'note':'same'}]))
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0],1)

    def test_same_marker_low_similarity_defaults_new(self):
        doc,_,_=self.prepare(1)
        earlier,check_id,decisions=self.prepare(1)
        self.record((earlier,check_id,decisions))
        engine=SimpleNamespace(embed=lambda scene,boxes:{b['box_id']:None for b in boxes},
                               match_scenes=lambda a,b:None,devices={'fixture'})
        with patch.object(checks,'comparison_engine',lambda:nullcontext(engine)),patch.object(checks,'compare_regions',return_value={'outcome':'new_candidate','appearance':{'original':.2,'masked':.2}}):
            report=checks.create_check(self.sid,doc)
        self.assertEqual(report['results'][0]['default_decision'],'new')
        self.assertFalse(report['results'][0]['requires_human_decision'])
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0],1)

    def test_masked_score_below_threshold_overrides_marker_geometry(self):
        geometry = {'inliers':30,'outcome':'suspected_duplicate'}
        self.assertEqual(vision.choose_outcome(.98,.399,geometry,same_marker=True)[0],'new_candidate')
        self.assertEqual(vision.choose_outcome(.2,.4,geometry,same_marker=True)[0],'suspected_duplicate')
        self.assertEqual(vision.choose_outcome(.2,.4,None,same_marker=True)[0],'not_evaluable')
        self.assertEqual(vision.choose_outcome(.98,.399,geometry)[0],'new_candidate')
        self.assertEqual(vision.choose_outcome(.98,.4,geometry)[0],'not_evaluable')
        self.assertEqual(vision.choose_outcome(.98,.65,geometry)[0],'suspected_duplicate')

    def test_contained_front_keeps_pixels_and_back_has_hole(self):
        back,front=[5,5,95,95],[30,20,70,80]
        for order in ([back,front],[front,back]):
            scene=vision.prepare_scene(np.zeros((100,100,3),np.uint8),[],[])
            vision.prepare_comparison_boxes(scene,[{'box_id':str(i),'bounds':b} for i,b in enumerate(order)])
            for rect in order:
                x,y,r,b=rect
                expected=np.full((100,100),255,np.uint8)
                if rect==back:
                    expected[20:80,30:70]=0
                mask=vision.exclude_shared(np.full_like(expected,255),scene,rect)
                np.testing.assert_array_equal(mask,expected)
                crop=vision.exclude_shared(np.full((b-y,r-x),255,np.uint8),scene,rect,x,y)
                np.testing.assert_array_equal(crop,expected[y:b,x:r])

    def test_nearly_hidden_back_never_reuses_front_pixels(self):
        scene=vision.prepare_scene(np.zeros((100,100,3),np.uint8),[],[])
        back,front=[0,0,100,100],[1,1,99,99]
        vision.prepare_comparison_boxes(scene,[{'box_id':'a','bounds':back},{'box_id':'b','bounds':front}])
        views,quality=vision.appearance_views(scene,back)
        self.assertFalse(quality['quality_ok'])
        for view in views.values():
            self.assertTrue((np.asarray(view)[112,112]==127).all())

    def test_identical_bounds_rejected(self):
        doc,_,_=self.prepare(2)
        doc['human_review']['boxes'][1]['bounds']=doc['human_review']['boxes'][0]['bounds'][:]
        with self.assertRaisesRegex(ValueError,'tọa độ giống nhau'):
            checks.create_check(self.sid,doc)

    def test_marker_outside_rejected(self):
        doc,_,_=self.prepare(1)
        marker={'detection_id':'m','marker_id':23,'corners':[[530,350],[550,350],[550,370],[530,370]]}
        doc['analysis']['markers']=[marker]
        doc['human_review']['assignments']={'m':'box-1'}
        with self.assertRaisesRegex(ValueError,'nằm ngoài'):
            records.validate_review(doc)
        marker['corners']=[[30,30],[40,30],[40,40],[30,40]]
        self.assertEqual(records.validate_review(doc)['box_count'],1)

    def test_shared_pixels_removed_for_both_objects_and_both_views(self):
        a=[10,10,70,70];b=[40,30,90,90]
        scene={'image':np.zeros((100,100,3)), 'comparison_boxes':[a,b]}
        for box,other in [(a,b),(b,a)]:
            mask=np.full((100,100),255,np.uint8)
            vision.exclude_shared(mask,scene,box)
            self.assertTrue((mask[30:70,40:70]==0).all())
            self.assertEqual(np.count_nonzero(mask==0),1200)
        self.assertEqual(list(vision.shared_regions(scene,[0,0,5,5])),[])

    def test_verified_overlapping_boxes_are_new_without_history(self):
        doc,_,_=self.prepare(2)
        doc['human_review']['boxes'][1]['bounds']=[50,30,130,140]
        report=checks.create_check(self.sid,doc)
        self.assertEqual([r['default_decision'] for r in report['results']],['new','new'])

    def test_marker_does_not_disable_recovery(self):
        anchor=(300,250,690,790);candidate=(355,365,650,750)
        rows=[dict(prompt_consensus='kept',bounds=b,score=s,family=f)
              for b,s,f in [(anchor,.6,'box'),(candidate,.4,'primary'),(candidate,.4,'bag')]]
        def predict(view,variant):
            l,t=view[:2]
            return [([candidate[0]-l,candidate[1]-t,candidate[2]-l,candidate[3]-t],.7)]
        added,_=recover([anchor],1000,1000,predict,lambda b:True,lambda b:True,True,diagnostics=rows)
        self.assertEqual(added,[candidate])

    def test_empty_background_not_false_history_error(self):
        doc,_,_=self.prepare(1)
        prior={'review_id':'empty-test','session_id':self.sid,'created_at':'2026-10-28T00:00:00+00:00',
               'analysis':{'boxes':[],'empty_background_detected':True}}
        (self.folder/'data/reviews'/'empty-test.json').write_text(json.dumps(prior))
        report=checks.create_check(self.sid,doc)
        self.assertFalse(report['history_issues'])
        self.assertEqual(report['results'][0]['default_decision'],'new')

    def test_saved_manual_boxes_are_authoritative_despite_unused_suggestions(self):
        doc,_,decisions=self.prepare(1)
        doc['analysis']['scene_review']=[{'region_id':'scene-review-1','bounds':[1,1,639,479]}]
        doc['human_review']['dismissed_scene_regions']=[]
        report=checks.create_check(self.sid,doc)
        self.assertEqual(len(report['results']),1)
        self.assertEqual(report['results'][0]['default_decision'],'new')
        self.record((doc,report['check_id'],decisions))
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0],1)
