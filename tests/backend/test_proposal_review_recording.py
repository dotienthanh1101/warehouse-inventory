"""Exercise the actual receipt / SQLite workflow with a deferred analysis row."""
from test_inventory_trace import TraceFixture
from backend.app.comparison.duplicate_check import create_check


class DeferredRecording(TraceFixture):
    def test_deferred_region_does_not_count_and_repeat_is_idempotent(self):
        document,_,decisions=self.prepare(1)
        document['analysis']['scene_review']=[
            {'region_id':'scene-review-1','reason':'near_full_frame','bounds':[1,1,639,479]}]
        document['human_review']['dismissed_scene_regions']=[]
        check=create_check(self.sid,document)
        prepared=(document,check['check_id'],decisions)
        self.assertEqual(self.record(prepared)['new_box_count'],1)
        self.assertTrue(self.record(prepared)['already_recorded'])
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0],1)

    def test_restored_unreviewed_region_stops_before_duplicate_check(self):
        document,_,_=self.prepare(1)
        document['analysis']['scene_review']=[
            {'region_id':'scene-review-1','reason':'near_full_frame','bounds':[1,1,639,479]}]
        document['human_review']['boxes'].append(
            {'box_id':'scene-review-1','bounds':[1,1,639,479],'marker_id':23,'reviewed':False})
        with self.assertRaisesRegex(ValueError,'chưa được đánh dấu'):
            create_check(self.sid,document)
        self.assertEqual(self.sql('SELECT count(*) FROM inventory_box_instances')[0][0],0)
