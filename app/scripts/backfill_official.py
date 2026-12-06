#!/usr/bin/env python3
"""Manual archive capture. Does not start a worker, scheduler, model or cloud job."""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from getinfo.collectors.official_backfill import run_backfill
from getinfo.collectors.official_discovery import CHANNELS


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--start",required=True,type=date.fromisoformat)
    parser.add_argument("--end",required=True,type=date.fromisoformat)
    parser.add_argument("--channels",nargs="+",choices=list(CHANNELS),default=list(CHANNELS))
    parser.add_argument("--dns-mode",choices=["system","google"],default="system")
    parser.add_argument("--article-limit",type=int,default=400)
    parser.add_argument("--document-limit",type=int,default=1200)
    parser.add_argument("--max-index-pages",type=int,default=4)
    parser.add_argument("--image-limit",type=int,default=0,help="Maximum image downloads per channel; all public image URLs are retained")
    parser.add_argument("--interval",type=float,default=1)
    parser.add_argument("--engineering-classics",action="store_true")
    parser.add_argument("--resume",action="store_true")
    args=parser.parse_args()
    receipt=run_backfill(args.output,args.channels,args.start,args.end,dns_mode=args.dns_mode,
        article_limit=args.article_limit,document_limit=args.document_limit,max_pages=args.max_index_pages,
        image_limit=args.image_limit,min_interval=args.interval,include_engineering_classics=args.engineering_classics,
        resume=args.resume,progress=lambda item:print(json.dumps(item),flush=True))
    print(json.dumps(receipt["summary"],indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
