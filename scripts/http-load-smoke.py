#!/usr/bin/env python3
"""Small dependency-free HTTP latency/load smoke test for production acceptance."""
from __future__ import annotations
import argparse, concurrent.futures, json, math, statistics, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def percentile(values, p):
    if not values: return 0.0
    data=sorted(values); idx=max(0, min(len(data)-1, math.ceil((p/100)*len(data))-1)); return data[idx]


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--url', required=True); ap.add_argument('--requests', type=int, default=300); ap.add_argument('--concurrency', type=int, default=20); ap.add_argument('--timeout', type=float, default=10); ap.add_argument('--token', default=''); ap.add_argument('--business-id', default=''); ap.add_argument('--max-p95-ms', type=float, default=500); ap.add_argument('--max-error-rate', type=float, default=0.01); ap.add_argument('--output', default=''); args=ap.parse_args()
    if args.requests < 1 or args.concurrency < 1: ap.error('--requests and --concurrency must be positive')
    headers={'Accept':'application/json'}
    if args.token: headers['Authorization']=f'Bearer {args.token}'
    if args.business_id: headers['X-Business-ID']=args.business_id
    def one(_):
        start=time.perf_counter()
        try:
            req=Request(args.url, headers=headers, method='GET')
            with urlopen(req, timeout=args.timeout) as r:
                r.read(64); status=r.status
            ok=200 <= status < 400; err=''
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            ok=False; status=getattr(exc,'code',0) or 0; err=str(exc)
        return (time.perf_counter()-start)*1000, ok, status, err
    started=time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        rows=list(pool.map(one, range(args.requests)))
    elapsed=time.perf_counter()-started; lat=[r[0] for r in rows]; failures=[r for r in rows if not r[1]]; error_rate=len(failures)/max(1,len(rows))
    report={'schema_version':1,'url':args.url,'requests':len(rows),'concurrency':args.concurrency,'elapsed_seconds':round(elapsed,3),'requests_per_second':round(len(rows)/elapsed,2),'latency_ms':{'min':round(min(lat),2),'mean':round(statistics.fmean(lat),2),'p50':round(percentile(lat,50),2),'p95':round(percentile(lat,95),2),'p99':round(percentile(lat,99),2),'max':round(max(lat),2)},'errors':len(failures),'error_rate':round(error_rate,6),'sample_errors':[{'status':r[2],'error':r[3]} for r in failures[:5]]}
    failed = report['latency_ms']['p95'] > args.max_p95_ms or error_rate > args.max_error_rate
    report['passed'] = not failed
    if args.output:
        from pathlib import Path
        output=Path(args.output); output.parent.mkdir(parents=True, exist_ok=True); output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 1 if failed else 0
if __name__=='__main__': raise SystemExit(main())
