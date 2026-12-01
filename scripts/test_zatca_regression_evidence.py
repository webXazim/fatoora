#!/usr/bin/env python3
"""Offline negative tests for connected EGS evidence classification."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('audit', Path(__file__).with_name('zatca-regression-audit.py'))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def evidence(action='reporting', lane='simplified', kind='invoice'):
    return {'id':'test', 'action':action, 'invoice_profile':lane, 'invoice_kind':kind,
        'status':'succeeded', 'executor':'rust', 'http_status':200, 'sdk_passed':True,
        'validation':{'status':'PASS','errorMessages':[]}, 'immutable':True, 'artifact_bound':True,
        'reporting_status':'REPORTED', 'clearance_status':'CLEARED', 'cleared_xml_retained':True}


class EvidenceTests(unittest.TestCase):
    def test_standard_reporting_requires_a_retained_clearance_disabled_instruction(self):
        row=evidence('reporting','standard')
        self.assertFalse(audit.accepted(row))
        row['clearance_disabled_instruction']=True
        self.assertTrue(audit.accepted(row))
        rows=[row]+[evidence('compliance_check','standard',kind) for kind in ('invoice','credit_note','debit_note')]
        self.assertEqual(audit.evaluate(rows,'1000'),([],[]))

    def test_success_labels_cannot_replace_proof(self):
        for field, value in [('validation',None),('validation',{'status':'PASS','errorMessages':[{'severity':'INFO'}]}),
            ('validation',{'status':'PASS','errorMessages':{}}),('http_status',500),('sdk_passed',False),
            ('executor','python'),('immutable',False),('artifact_bound',False),('reporting_status','CLEARED')]:
            row=evidence();row[field]=value
            with self.subTest(field=field,value=value): self.assertFalse(audit.accepted(row))
        row=evidence('clearance','standard');row['cleared_xml_retained']=False
        self.assertFalse(audit.accepted(row))

    def test_every_enabled_lane_requires_its_three_compliance_scenarios(self):
        rows=[evidence('clearance','standard'),evidence()]
        missing,_=audit.evaluate(rows,'1100')
        self.assertEqual(len(missing),6)
        rows += [evidence('compliance_check',lane,kind) for lane in ('standard','simplified') for kind in ('invoice','credit_note','debit_note')]
        self.assertEqual(audit.evaluate(rows,'1100'),([],[]))
        row=copy.deepcopy(rows[-1]);row['validation']={};row['id']='forged'
        rows[-1]=row
        missing,suspect=audit.evaluate(rows,'1100')
        self.assertEqual(missing,[('compliance_check','simplified','debit_note')])
        self.assertEqual(suspect,['forged'])

    def test_single_capability_does_not_claim_the_other_lane(self):
        rows=[evidence('clearance','standard')]+[evidence('compliance_check','standard',kind) for kind in ('invoice','credit_note','debit_note')]
        self.assertEqual(audit.evaluate(rows,'1000'),([],[]))
        self.assertTrue(audit.evaluate(rows,'0100')[0])


if __name__=='__main__': unittest.main()
