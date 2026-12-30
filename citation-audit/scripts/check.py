"""Run one paper per process. Write only to stdout."""
import argparse,json,time
from pathlib import Path
import audit,parse,sources as api

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('paper',help='Local PDF/JATS, DOI, PMCID, PMID, or supported URL')
    cli.add_argument('--search-titles',action='store_true',help='Send unresolved titles to Crossref')
    cli.add_argument('--extract-only',action='store_true')
    args=cli.parse_args()
    start=time.monotonic()
    path=Path(args.paper)
    if len(args.paper)<240 and path.is_file():
        doc=parse.document(path.read_bytes())
    else:
        doc=parse.paper(args.paper)
    if not args.extract_only:
        audit.audit(doc,args.search_titles)
        doc['warnings'].extend(api.errors)
        doc['summary']['review_entries']=sum(bool(r['findings'] or r['limitations']) for r in doc['refs'])
        doc['summary']['openalex_matches']=sum(any('openalex.org/' in a['url'] for a in r['records']) for r in doc['refs'])
    doc['run']=dict(seconds=round(time.monotonic()-start,2),requests=api.network,cache_hits=api.hits,
        openalex_reported_usd=api.usage,title_search=args.search_titles)
    print(json.dumps(doc,ensure_ascii=False,indent=2))

if __name__=='__main__':
    try:main()
    except (api.Unavailable,ValueError,OSError) as exc:raise SystemExit(str(exc))
