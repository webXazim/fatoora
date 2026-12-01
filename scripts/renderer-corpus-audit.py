#!/usr/bin/env python3
"""Generate a production-shaped non-promoted PDF/DOCX corpus for visual review."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, subprocess, sys
from pathlib import Path

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--base-url',required=True); ap.add_argument('--token',required=True); ap.add_argument('--business-id',required=True); ap.add_argument('--document-id',action='append',required=True); ap.add_argument('--output-dir',default='releases/renderer-corpus'); ap.add_argument('--timeout-seconds',type=int,default=180); args=ap.parse_args()
    out=Path(args.output_dir); out.mkdir(parents=True,exist_ok=True); records=[]
    variants=[('pdf','standard','standard.pdf'),('pdf','letterhead','letterhead.pdf'),('docx','standard','document.docx')]
    for doc in args.document_id:
        doc_dir=out/doc; doc_dir.mkdir(parents=True,exist_ok=True)
        for fmt,variant,name in variants:
            target=doc_dir/name
            cmd=[sys.executable,'scripts/check-rust-renderer-runtime.py','--base-url',args.base_url,'--token',args.token,'--business-id',args.business_id,'--document-id',doc,'--format',fmt,'--variant',variant,'--timeout-seconds',str(args.timeout_seconds),'--output-file',str(target)]
            proc=subprocess.run(cmd,text=True,capture_output=True)
            if proc.returncode:
                print(proc.stdout); print(proc.stderr,file=sys.stderr); return proc.returncode
            payload=json.loads(proc.stdout); records.append({'document_id':doc,'format':fmt,'variant':variant,'file':str(target),'size_bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'job_id':payload.get('job_id'),'artifact_id':payload.get('artifact_id')})
    manifest={'schema_version':1,'generated_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'business_id':args.business_id,'artifacts':records,'visual_review_required':True}
    path=out/'manifest.json'; path.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(manifest,indent=2)); return 0
if __name__=='__main__': raise SystemExit(main())
