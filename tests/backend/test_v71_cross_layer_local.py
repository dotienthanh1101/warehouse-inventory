"""Actual backend reports and actual React gate evaluated by Node (no DOM)."""
import json, subprocess, unittest
from pathlib import Path
from test_inventory_trace import TraceFixture
from backend.app.comparison import duplicate_check as checks

class Contract(TraceFixture):
    def evaluate(self, doc, report, decisions):
        source=Path('frontend/src/features/inventory/InventoryWorkspace.jsx').read_text()
        start=source.index('  const checkCurrent =')
        end=source.index('  const canConfirm =', start)
        fragment=source[start:end]
        js="""const {review,duplicateCheck,sessionId,editor,boxDecisions}=JSON.parse(process.argv[1]);
"""+fragment+"\nconsole.log(JSON.stringify({checkCurrent,decisionsComplete}));"
        data={'review':doc,'duplicateCheck':report,'sessionId':self.sid,'editor':{'boxes':doc['human_review']['boxes']},'boxDecisions':decisions}
        return json.loads(subprocess.check_output(['node','-e',js,json.dumps(data)],text=True))
    def test_new_actual_report_can_confirm(self):
        doc,_,decisions=self.prepare(1)
        report=checks.create_check(self.sid,doc)
        choices={x['box_id']: {'decision':'new','reference_instance_id':None,'note':''} for x in report['results']}
        self.assertEqual(self.evaluate(doc,report,choices),{'checkCurrent':True,'decisionsComplete':True})
        self.record((doc,report['check_id'],decisions))
    def test_overlap_first_image_can_confirm_without_duplicate_note(self):
        doc,_,_=self.prepare(2)
        doc['human_review']['boxes'][1]['bounds']=[50,30,130,140]
        report=checks.create_check(self.sid,doc)
        choices={x['box_id']: {'decision':'new','reference_instance_id':None,'note':''} for x in report['results']}
        self.assertEqual(self.evaluate(doc,report,choices),{'checkCurrent':True,'decisionsComplete':True})
        self.record((doc,report['check_id'],[dict(v,box_id=k) for k,v in choices.items()]))
    def test_old_version_and_old_revision_cannot_confirm(self):
        doc,_,_=self.prepare(1)
        report=checks.create_check(self.sid,doc)
        choices={x['box_id']: {'decision':'new','reference_instance_id':None,'note':''} for x in report['results']}
        for change in [{'comparison_version':'dinov2-loftr-scene-regions-v2'},{'review_revision':report['review_revision']-1},{'session_id':'other'}]:
            self.assertEqual(self.evaluate(doc,{**report,**change},choices),{'checkCurrent':False,'decisionsComplete':False})
