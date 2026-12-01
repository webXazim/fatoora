#!/usr/bin/env python3
"""Read-only acceptance evidence for one real Rust test EGS and environment.

Never sends invoices. A passing test report does not prove production acceptance.
"""
from __future__ import annotations
import argparse, datetime as dt, json, os, subprocess, uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
ENV=ROOT/'.env.production'
COMPOSE=['docker','compose','--env-file',str(ENV),'-f',str(ROOT/'docker-compose.vps.yml')]

def env_values():
 values={}
 for raw in ENV.read_text(encoding='utf-8').splitlines():
  line=raw.strip()
  if line and not line.startswith('#') and '=' in line:
   key,value=line.split('=',1); values[key.strip()]=value.strip().strip('"').strip("'")
 return values

def psql(sql,env):
 return subprocess.check_output(COMPOSE+['exec','-T','db','psql','-X','-v','ON_ERROR_STOP=1','-U',env['DB_USER'],'-d',env['DB_NAME'],'-At','-c',sql],cwd=ROOT,text=True).strip()

def accepted(row):
 if row.get('status')!='succeeded' or row.get('executor')!='rust' or not row.get('sdk_passed'): return False
 http=row.get('http_status')
 if not isinstance(http,int) or not 200<=http<300: return False
 validation=row.get('validation')
 if not isinstance(validation,dict) or str(validation.get('status','')).upper() not in {'PASS','PASSED','WARNING'}: return False
 for key in ('errorMessages','errors'):
  value=validation.get(key)
  if value is not None and (not isinstance(value,list) or value): return False
 if row['action']=='compliance_check': return True
 if not row.get('immutable') or not row.get('artifact_bound'): return False
 if row['action']=='clearance': return row.get('clearance_status')=='CLEARED' and row.get('cleared_xml_retained') is True
 return (row['action']=='reporting' and row.get('reporting_status')=='REPORTED'
         and (row.get('invoice_profile')!='standard' or row.get('clearance_disabled_instruction') is True))

def evaluate(rows,invoice_type):
 lanes=[]
 if invoice_type[0]=='1': lanes.append('standard')
 if invoice_type[1]=='1': lanes.append('simplified')
 required={('compliance_check',lane,kind) for lane in lanes for kind in ('invoice','credit_note','debit_note')}
 required.update((('clearance' if lane=='standard' else 'reporting'),lane,'invoice') for lane in lanes)
 proven={(row['action'],row['invoice_profile'],row['invoice_kind']) for row in rows if accepted(row)}
 proven.update(('clearance','standard',row['invoice_kind']) for row in rows
               if accepted(row) and row['action']=='reporting' and row['invoice_profile']=='standard')
 return sorted(required-proven),[row['id'] for row in rows if row.get('status')=='succeeded' and not accepted(row)]

def main():
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('--days',type=int,default=30)
 ap.add_argument('--profile-id',default=os.getenv('ZATCA_REGRESSION_PROFILE_ID',''))
 ap.add_argument('--environment',choices=('sandbox','simulation'),default=os.getenv('ZATCA_REGRESSION_ENVIRONMENT','simulation'))
 ap.add_argument('--output',default='releases/zatca-regression-latest.json'); args=ap.parse_args()
 if not args.profile_id: ap.error('Select one test EGS with --profile-id or ZATCA_REGRESSION_PROFILE_ID; mixed-profile evidence is not accepted')
 try: profile_id=str(uuid.UUID(args.profile_id))
 except ValueError: ap.error('profile-id must be a UUID')
 if args.environment not in {'sandbox','simulation'}: ap.error('environment must be sandbox or simulation')
 days=max(1,min(args.days,30)); env=env_values()
 # SQL inputs are normalized UUIDs, checked enums and integers. No secret/XML fields are selected.
 profile=json.loads(psql(f"SELECT json_build_object('id',id,'environment',environment,'business_id',business_id,'transport_mode',transport_mode,'active',is_active,'phase2_enabled',phase2_enabled,'invoice_type',COALESCE(NULLIF(metadata->>'csr_invoice_type',''),'1100')) FROM zatca_zatcaintegrationprofile WHERE id='{profile_id}'::uuid",env) or 'null')
 if not profile or profile['environment']!=args.environment or profile['transport_mode']!='live' or not profile['active'] or not profile['phase2_enabled']: raise SystemExit('Selected EGS must be active, Phase 2 enabled and live in the selected test environment')
 invoice_type=profile['invoice_type']
 if len(invoice_type)!=4 or invoice_type[:2] not in {'10','01','11'}: raise SystemExit('Selected EGS has an unsupported CSR invoice type')
 rows=json.loads(psql(f"""SELECT COALESCE(json_agg(row_to_json(e)), '[]'::json) FROM (
 SELECT a.id,a.action,a.status,a.transport_executor AS executor,a.http_status_code AS http_status,r.invoice_profile,r.invoice_kind,r.is_immutable AS immutable,
 CASE WHEN a.action='compliance_check' THEN a.request_payload->>'sdk_validation_status'='passed' ELSE r.sdk_validation_status='passed' AND r.sdk_validated_at IS NOT NULL END AS sdk_passed,
 a.response_payload->'validationResults' AS validation,a.response_payload->>'clearanceStatus' AS clearance_status,a.response_payload->>'reportingStatus' AS reporting_status,
 NULLIF(r.cleared_xml_artifact_path,'') IS NOT NULL AND NULLIF(r.cleared_xml_content,'') IS NOT NULL AS cleared_xml_retained,
 EXISTS(SELECT 1 FROM zatca_zatcaorchestrationrun o WHERE o.transport_attempt_id=a.id AND o.compliance_artifact_hash=a.request_hash AND NULLIF(a.request_hash,'') IS NOT NULL AND o.compliance_result->>'sdk_validation_status'='passed') AS artifact_bound,
 EXISTS(SELECT 1 FROM zatca_zatcasubmissionattempt source JOIN zatca_zatcatransportexchange x ON x.submission_attempt_id=source.id
   WHERE source.id::text=a.request_payload#>>'{{clearance_disabled_source,attempt_id}}'
     AND x.id::text=a.request_payload#>>'{{clearance_disabled_source,exchange_id}}'
     AND source.record_id=a.record_id AND source.business_id=a.business_id AND source.action='clearance'
     AND source.transport_executor='rust' AND source.queue_name=a.queue_name AND source.http_status_code=303
     AND source.metadata->>'clearance_disabled_reporting_attempt_id'=a.id::text
     AND x.engine_job_id=source.engine_job_id AND x.environment=a.queue_name AND x.action='clearance'
     AND x.http_status_code=303 AND x.state='failed' AND x.completed_at IS NOT NULL
     AND x.request_hash=a.request_hash AND source.request_hash=a.request_hash) AS clearance_disabled_instruction
 FROM zatca_zatcasubmissionattempt a JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id
 WHERE r.integration_profile_id='{profile_id}'::uuid AND a.business_id='{profile['business_id']}'::uuid AND a.queue_name='{args.environment}'
 AND a.created_at>=now()-interval '{days} days' AND a.action IN ('compliance_check','clearance','reporting')) e""",env))
 missing,suspect=evaluate(rows,invoice_type)
 ambiguous=int(psql(f"SELECT count(*) FROM zatca_zatcatransportexchange x JOIN zatca_zatcasubmissionattempt a ON a.id=x.submission_attempt_id JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id WHERE r.integration_profile_id='{profile_id}'::uuid AND x.environment='{args.environment}' AND x.created_at>=now()-interval '{days} days' AND x.state IN ('ambiguous','manual_review')",env) or 0)
 operations=json.loads(psql(f"SELECT json_build_object('manual_review',count(*) FILTER (WHERE state='manual_review' AND created_at>=now()-interval '{days} days'),'stale_active',count(*) FILTER (WHERE state IN ('queued','reserving','processing','payload_ready','finalizing','transport_queued') AND updated_at<now()-interval '30 minutes')) FROM zatca_zatcaorchestrationrun WHERE profile_id='{profile_id}'::uuid",env))
 failures=[f'Missing acceptance evidence: {action}/{lane}/{kind}' for action,lane,kind in missing]
 if suspect: failures.append(f'{len(suspect)} success label(s) lack SDK/artifact/explicit gateway evidence')
 for label,count in [('ambiguous_transport',ambiguous),*operations.items()]:
  if count: failures.append(f'{count} {label} operation(s) require review')
 report={'schema_version':2,'passed':not failures,'scope':'connected-test-EGS-regression-only','production_acceptance_proven':False,'checked_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'window_days':days,'profile_id':profile_id,'business_id':profile['business_id'],'environment':args.environment,'proven_attempt_ids':[row['id'] for row in rows if accepted(row)],'unproven_success_attempt_ids':suspect,'ambiguous_transport_exchanges':ambiguous,**operations,'failures':failures}
 path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,indent=2));return 1 if failures else 0

if __name__=='__main__': raise SystemExit(main())
