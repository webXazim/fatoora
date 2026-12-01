#!/usr/bin/env python3
from __future__ import annotations
import argparse, datetime as dt, hashlib, json
from pathlib import Path

def main():
    ap=argparse.ArgumentParser(description='Record explicit visual approval of a Rust renderer corpus.')
    ap.add_argument('--manifest', default='releases/renderer-corpus/manifest.json')
    ap.add_argument('--reviewer', required=True)
    ap.add_argument('--confirm', required=True, choices=['I_REVIEWED_PDF_AND_DOCX_VISUALLY'])
    args=ap.parse_args(); path=Path(args.manifest); data=json.loads(path.read_text(encoding='utf-8'))
    artifacts=data.get('artifacts') or []
    if not artifacts: raise SystemExit('Renderer corpus is empty.')
    formats=set()
    for item in artifacts:
        file=Path(item['file'])
        if not file.is_file(): raise SystemExit(f'Missing renderer artifact: {file}')
        actual=hashlib.sha256(file.read_bytes()).hexdigest()
        if actual != item.get('sha256'): raise SystemExit(f'Renderer artifact checksum changed: {file}')
        formats.add(item.get('format'))
    if not {'pdf','docx'}.issubset(formats): raise SystemExit('Renderer corpus must include PDF and DOCX outputs.')
    data['visual_review_required']=False; data['visual_review_approved']=True; data['reviewer']=args.reviewer.strip(); data['approved_at_utc']=dt.datetime.now(dt.timezone.utc).isoformat()
    path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    print(f'Renderer corpus approved: {path}')
    return 0
if __name__=='__main__': raise SystemExit(main())
