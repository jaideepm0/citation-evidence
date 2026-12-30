"""Runtime checks use publisher and index records only. No benchmark files are read."""
import re, unicodedata, difflib, json, argparse
from urllib.parse import quote_plus
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from lxml import etree as et
import parse, sources as api

def norm(t):
    return ' '.join(re.findall('[a-z0-9]+',unicodedata.normalize('NFKD',t.lower()).encode('ascii','ignore').decode()))

def tokens(t):
    return {w for w in norm(t).split() if len(w)>3 and w not in {'with','this','from','that','were','have','using','their','these','which','based','study','been','results','article','also','than','into','between','research','analysis','other','there','when','more','they','used','some','shown','such','about','data','journal','among','after','review'}}

def score(a,b):
    a,b=norm(a),norm(b)
    if not a or not b:return 0
    return difflib.SequenceMatcher(None,a,b,autojunk=False).ratio()

def flag(r,category,level,detail,url='',evidence=''):
    r['findings'].append(dict(category=category,level=level,detail=detail,url=url,evidence=evidence))

def verify(r,records,date,search=True):
    pm,dois,oa=records
    r.update(findings=[],records=[],limitations=[])
    def attempt(func,*args):
        try:return func(*args)
        except (api.Unavailable,ValueError,KeyError,IndexError,TypeError) as exc:
            r['limitations'].append(str(exc)[:140]);return None
    p=pm.get(r['pmid'])
    d=dois.get(r['doi'])
    if p and r['doi'] and p['doi'] and r['doi']!=p['doi']:
        flag(r,'Chimera','check','PMID maps to '+p['doi']+' while the reference gives '+r['doi']+'. Check the intended version.',p['url'],p['title'])
    if r["doi"] and not d and r["doi"] not in oa:
        items=attempt(api.crossref,r['doi'])
        if items:d=items[0]
    if r['pmid'] and not p:r['limitations'].append('No MED record retrieved for this PMID.')
    ar=attempt(api.arxiv,r['arxiv']) if r['arxiv'] else None
    linked=[x for x in [p,d,ar,oa.get(r["doi"])] if x]
    if not linked and r['title']:
        matches=[x for x in api.AR_RECORDS.values() if norm(x['title']).replace(' ','')==norm(r['title']).replace(' ','')]
        if len(matches)==1:
            linked=matches
            flag(r,'Recovery','check','Title found in the local arXiv sample. Confirm the intended version.',matches[0]['url'],matches[0]['title'])
    if not linked and search and r['title']:
        candidates=attempt(api.crossref,'',r['title']) or []
        matches=[x for x in candidates if score(r['title'],x['title'])>.96]
        if len(matches)==1:
            item=matches[0]
            flag(r,'Recovery','check','A title match was found. Compare the authors and year before accepting this source.',item['url'],item['title'])
            linked=[item]
    if not linked:
        if re.search(r'\b\d{4}\.X{3,}|\b(?:TODO|TBD)\b',r['raw'],re.I):
            flag(r,'Metadata','check','Placeholder in the citation. Request the intended identifier. It cannot establish fabrication.')
        if re.search(r'\b(?:isbn|tech(?:nical)?\.?\s+rep(?:ort)?|working paper|thesis|report no)\b|https?://(?!doi.org|arxiv.org)',r['raw'],re.I):
            flag(r,'Recovery','check','Check the issuing institution or catalogue for this source. A missing DOI is inconclusive.','https://search.worldcat.org/search?q='+quote_plus((r['title'] or r['raw'])[:140]))
        else:
            flag(r,'Existence','unknown','Unresolved. Request a source or search another index before considering fabrication.','https://scholar.google.com/scholar?q='+quote_plus((r['title'] or r['raw'])[:150]))
        return r
    seen=set()
    for a in linked:
        if a['url'] in seen:continue
        seen.add(a['url'])
        r['records'].append({k:a.get(k,'') for k in ('title','authors','url','years','doi','pmid')})
        t=a['title'];orig=r['title'] or r['raw']
        contained=len(norm(t))>12 and norm(t).replace(' ','') in norm(orig).replace(' ','')
        similarity=score(r['title'],t)
        overlap=len(tokens(t)&tokens(orig))/max(1,len(tokens(t)))
        first=r.get('author','')
        source_author=a.get('authors','').split(',')[0].strip()
        if contained and not first and 'arxiv.org/abs/' in a['url'] and a.get('authors'):
            prefix=norm(r['raw']).split(norm(t))[0]
            names=a['authors'].split(', ')
            if len(names)>=6 and norm(names[0]) in prefix.split() and len(prefix.split())>=6:
                missing=[n for n in (names[2],names[4]) if norm(n) not in prefix]
                if len(missing)==2:
                    flag(r,'Metadata','check','The indexed second and third surnames are missing from the displayed author list. Check truncation and version.',a['url'],a['authors'][:120])
        if first and source_author and (contained or similarity>.96) and 'arxiv.org/abs/' in a['url'] and len(norm(t))>25:
            if norm(source_author) not in norm(first) and norm(first) not in norm(source_author):
                flag(r,'Metadata','check','The first author differs from the arXiv record. Compare editions.',a['url'],a['authors'][:120])
        short_conflict=(r['title'] and len(tokens(orig))>=2 and len(tokens(t))>=2 and overlap==0 and similarity<.49)
        if not contained and (short_conflict or (len(tokens(t))>=3 and overlap<.24 and similarity<.56 and len(tokens(orig))>=4)):
            flag(r,'Chimera','check','The identifier resolves to a different-looking title. Check for a translated or revised version.',a['url'],t)
        elif r['title'] and not contained and .78<=similarity<.97:
            flag(r,'Metadata','check','The title differs from the indexed title.',a['url'],t)
        if (contained or similarity>.92) and r['year'] and a['years'] and r['year'] not in a['years']:
            flag(r,'Metadata','check',f"Year {r['year']} differs from indexed year(s) {', '.join(a['years'])}. Check online and print dates.",a['url'],t)
        if a.get('retracted'):
            notice=pm.get(a['notice'],{})
            nd=notice.get('date','')
            reason='Retraction indexed. Check whether the text acknowledges it.'
            if len(nd)==10 and len(date)==10 and date[:7]!=nd[:7] and not any(v.endswith('-01-01') for v in [nd,date]):
                reason=('Retraction followed publication. Review current reliance.' if date<nd else 'Retraction preceded publication. Check how it was cited.')
            flag(r,'Phoenix','status',reason+(' Notice date '+nd+'.' if nd else ''),notice.get('url') or ('https://pubmed.ncbi.nlm.nih.gov/'+a['notice']+'/' if a['notice'] else a['url']),t)
        ctx=r['context'];abstract=a.get('abstract','')
        if ctx and abstract and (contained or similarity>.92):
            sentences=re.split(r'(?<=[.!?])\s+',abstract)
            evidence=max(sentences,key=lambda s:len(tokens(ctx)&tokens(s)))
            r['passage']=evidence[:420]
            numbers=set(re.findall(r'\b\d+(?:\.\d+)?\s*%',ctx))
            missing=[n for n in sorted(numbers) if n.replace(' ','') not in abstract.replace(' ','')]
            if missing or (len(tokens(ctx))>=12 and len(tokens(abstract))>=30 and not tokens(ctx)&tokens(abstract)):
                detail=('No abstract match for '+', '.join(missing) if missing else 'Little vocabulary in common with the abstract')
                flag(r,'Relevance','check',detail+'. Inspect the full source and citation scope. This does not establish an unsupported claim.',a['url'],r['passage'])
    return r

def publisher(doc):
    notices=[]
    ident=doc['pmid']
    if not ident.isdigit() and not doc['doi']:return notices
    try:
        q='EXT_ID:'+ident if ident.isdigit() else 'DOI:"'+doc['doi']+'"'
        x=api.epmc('SRC:MED AND '+q,1)
        if not x:return notices
        for item in api.pm_record(x[0])['updates'][:6]:
            mid=item.get('id','')
            if not mid.isdigit():continue
            link='https://pubmed.ncbi.nlm.nih.gov/'+mid+'/'
            notices.append(dict(type=item['type'],url=link))
            hits=api.epmc('SRC:MED AND EXT_ID:'+mid,1,False)
            if not hits or not hits[0].get('pmcid'):continue
            pmc=hits[0]['pmcid'];link='https://pmc.ncbi.nlm.nih.gov/articles/'+pmc+'/'
            try:raw=api.fetch(api.BASE+pmc+'/fullTextXML')
            except api.Unavailable:raw=api.fetch('https://pmc-oa-opendata.s3.amazonaws.com/'+pmc+'.1/'+pmc+'.1.xml')
            root=et.fromstring(raw,et.XMLParser(resolve_entities=False,no_network=True))
            body=parse.text(root.find('.//body'))
            for cat,pattern in [
                ('Fabricated',r'references?\s*\[?([\d, –—-]+)\]?.{0,90}?\bdo(?:es)? not exist\b'),
                ('Fabricated',r'non[- ]existent references?\s*\[([0-9, –—-]+)\]'),
                ('Relevance',r'references?\s*\[?([\d, –—-]+)\]?\s*were identified as unrelated'),
                ('Metadata',r'alteration of volume/issue numbers\s*\[([\d, –—-]+)\]')]:
                for match in re.finditer(pattern,body,re.I):
                    indexes=set()
                    for lo,hi in re.findall(r'(\d+)(?:\s*[-–—]\s*(\d+))?',match[1]):
                        indexes.update(range(int(lo),min(int(lo)+200,int(hi or lo)+1)))
                    for r in doc['refs']:
                        if r['location'].isdigit() and int(r['location']) in indexes:
                            flag(r,cat,'notice','Publisher finding for the earlier reference number. Compare versions before assigning it to the current entry.',link,match[0])
    except (api.Unavailable,ValueError,KeyError,et.XMLSyntaxError) as exc:doc['warnings'].append('Publisher notice lookup incomplete. '+str(exc))
    return notices

def audit(doc,search=True,progress=None):
    refs=doc['refs']
    if not refs:raise ValueError('No references extracted. Try a numbered list or JATS XML.')
    if len(refs)>750:raise ValueError('Over 750 entries. Submit smaller sections for this local run.')
    doc['warnings']=[]
    if doc.get('scope'):doc['warnings'].append(doc['scope'])
    elif doc['format']!='JATS XML':doc['warnings'].append('Partial source. Extraction, dates and citation context may be incomplete.')
    records=(*api.batch(refs),api.openalex(refs))
    with ThreadPoolExecutor(4) as pool:
        jobs=[pool.submit(verify,r,records,doc['date'],search) for r in refs]
        for i,j in enumerate(jobs,1):
            j.result()
            if progress:progress(i,len(refs))
    doc['notices']=publisher(doc)
    doc['summary']={k:sum(any(f['level']==k for f in r['findings']) for r in refs) for k in ('check','notice','status','unknown')}
    doc['summary']['linked']=sum(bool(r['records']) for r in refs)
    doc['summary']['total']=len(refs)
    doc['summary']['limited']=sum(bool(r['limitations']) for r in refs)
    return doc

