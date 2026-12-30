"""Public bibliographic records. Only identifiers and optional title queries leave the machine."""
import hashlib, json, re, time, threading, os
from pathlib import Path
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor
import requests
from lxml import html

BASE = 'https://www.ebi.ac.uk/europepmc/webservices/rest/'
CACHE = Path(os.environ.get('CITATION_CACHE', Path(__file__).parent / '.cache'))
CACHE.mkdir(exist_ok=True, parents=True)
lock = threading.Lock()
next_call = {}
from collections import Counter
network=Counter()
hits=Counter()
errors=[]
usage=[]

class Unavailable(Exception):
    pass

def fetch(url, params=None, ttl=86400, limit=24_000_000):
    key = hashlib.sha256((url+json.dumps(params,sort_keys=True)).encode()).hexdigest()
    path = CACHE / key
    if path.exists() and time.time()-path.stat().st_mtime < ttl:
        hits[url.split('/')[2]]+=1
        return path.read_bytes()
    host=url.split('/')[2]
    with lock:
        wait = max(0,next_call.get(host,0)-time.monotonic())
        if wait>6: raise Unavailable(host+' rate limited')
        next_call[host]=time.monotonic()+wait+(.65 if host=='api.crossref.org' else .26)
    time.sleep(wait)
    try:
        network[host]+=1
        with requests.get(url,params=params,stream=True,timeout=(5,14),allow_redirects=False,
                          headers={'User-Agent':'CitationCheck/1.0 (local research tool)'}) as r:
            if r.status_code==429:
                with lock: next_call[host]=time.monotonic()+max(10,int(r.headers.get('Retry-After','30')) if r.headers.get('Retry-After','').isdigit() else 30)
            if r.status_code!=200:raise Unavailable(f'{host} HTTP {r.status_code}')
            buf=bytearray()
            for piece in r.iter_content(65536):
                buf.extend(piece)
                if len(buf)>limit:raise Unavailable('Download exceeds size limit')
            if b'challenge' in buf[:5000].lower() and b'<html' in buf[:1000].lower() and b'citation_title' not in buf:
                raise Unavailable('Publisher requested browser verification')
            if host=="api.openalex.org":
                usage.append(json.loads(buf)["meta"].get("cost_usd"))
            tmp=path.with_suffix('.'+str(threading.get_ident()))
            tmp.write_bytes(buf)
            tmp.replace(path)
            return bytes(buf)
    except requests.RequestException as exc:raise Unavailable(host+' connection failed') from exc

def epmc(q, n=50, core=True):
    params=dict(query=q,format='json',pageSize=n,resultType='core' if core else 'lite')
    return json.loads(fetch(BASE+'search',params))['resultList']['result']

def pm_record(a):
    rel=a.get('commentCorrectionList',{}).get('commentCorrection',[])
    types=a.get('pubTypeList',{}).get('pubType',[])
    notice=next((i.get('id','') for i in rel if i['type']=='Retraction in'),'')
    return dict(title=a.get('title',''),doi=a.get('doi','').lower(),pmid=a.get('pmid',''),
        url='https://europepmc.org/article/'+a['source']+'/'+a['id'],authors=a.get('authorString',''),
        years=sorted(set(str(x) for x in (a.get('pubYear'),a.get('firstPublicationDate','')[:4],
              a.get('journalInfo',{}).get('yearOfPublication')) if x)),
        date=a.get('firstPublicationDate',''),abstract=re.sub('<[^>]+>',' ',a.get('abstractText','')),
        retracted='Retracted Publication' in types or bool(notice),notice=notice,
        updates=[i for i in rel if i.get('type') in ('Erratum in','Retraction in','Expression of concern in')])

def batch(refs):
    bypm,bydoi={},{}
    terms=list(dict.fromkeys([f'EXT_ID:{r["pmid"]}' for r in refs if r['pmid']]+
          ['DOI:"'+r['doi']+'"' for r in refs if r['doi'] and not r['pmid']]))
    def lookup(q):
        try:return [pm_record(a) for a in epmc('SRC:MED AND ('+' OR '.join(q)+')')]
        except (ValueError,KeyError,Unavailable) as e:
            errors.append(str(e));return []
    with ThreadPoolExecutor(3) as pool:
        for group in pool.map(lookup,[terms[i:i+20] for i in range(0,len(terms),20)]):
            for a in group:
                if a['pmid']:bypm[a['pmid']]=a
                if a['doi']:bydoi[a['doi']]=a
        notices=list({v['notice'] for v in bypm.values() if v['notice'].isdigit()})
        for group in pool.map(lookup,[['EXT_ID:'+m for m in notices[i:i+20]] for i in range(0,len(notices),20)]):
            for a in group:bypm[a['pmid']]=a
    return bypm,bydoi

def crossref(doi='',title=''):
    url='https://api.crossref.org/works'
    params=None if doi else {'query.title':title[:230],'rows':3}
    m=json.loads(fetch(url+('/'+quote(doi,safe='/') if doi else ''),params))['message']
    results=[]
    for a in ([m] if doi else m['items']):
        if not a.get('title'):continue
        years=sorted(set(str(a[k]['date-parts'][0][0]) for k in ('published','published-print','published-online') if a.get(k,{}).get('date-parts',[[]])[0]))
        results.append(dict(title=re.sub('<[^>]+>','',a['title'][0]),doi=a['DOI'].lower(),url='https://doi.org/'+a['DOI'],
        authors=', '.join(i.get('family','') for i in a.get('author',[])[:12]),years=years,
        abstract=re.sub('<[^>]+>',' ',a.get('abstract','')),retracted=False,notice='',updates=[]))
    return results

AR_RECORDS={}

def arxiv(aid):
    if aid in AR_RECORDS:
        return dict(AR_RECORDS[aid],abstract='',notice='',retracted=False,updates=[])
    url='https://arxiv.org/abs/'+aid
    tree=html.fromstring(fetch(url).decode('utf8'))
    def vals(n):return tree.xpath('//meta[@name="citation_'+n+'"]/@content')
    if not vals('title'):raise Unavailable('arXiv metadata unavailable')
    return dict(title=vals('title')[0],url=url,years=[x[:4] for x in vals('date')],authors=', '.join(vals('author')),
          abstract=' '.join(tree.xpath('//blockquote[contains(@class,"abstract")]//text()')),notice='',retracted=False,updates=[])

def openalex(refs):
    identifiers=list(dict.fromkeys(r['doi'] for r in refs if r['doi']))
    records={}
    for start in range(0,len(identifiers),20):
        params={'filter':'doi:'+'|'.join(identifiers[start:start+20]),'per_page':20,
                'select':'id,doi,title,publication_year,is_retracted'}
        try:
            data=json.loads(fetch('https://api.openalex.org/works',params))
            for x in data['results']:
                if not x.get('doi') or not x.get('title'):continue
                doi=x['doi'].lower().removeprefix('https://doi.org/')
                records[doi]=dict(title=x['title'],url=x['id'],doi=doi,
                    years=[str(x['publication_year'])] if x.get('publication_year') else [],
                    retracted=x.get('is_retracted'),notice='',authors='',abstract='')
        except (Unavailable,ValueError,KeyError) as exc:
            errors.append('OpenAlex batch: '+str(exc))
    return records
