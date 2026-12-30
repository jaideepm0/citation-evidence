import re, subprocess
from urllib.parse import urlsplit,parse_qs
from lxml import etree as et
from sources import BASE,fetch,epmc,Unavailable
DOI=r'10\.\d{4,9}/[-._;()/:a-zA-Z0-9+]+'
AR=r'\d{4}\.\d{4,5}(?:v\d+)?'

def text(x):
    return ' '.join(' '.join(x.itertext()).split()) if x is not None else ''

def ref(s,loc,title='',pmid='',doi='',context='',year='',arxiv=''):
    d=re.search(DOI,doi or s,re.I)
    m=re.search(r'PMID\s*:?\s*(\d{5,10})',s,re.I)
    ar=re.search(r'(?:arxiv\s*:?\s*|arxiv.org/(?:abs|pdf)/)('+AR+')',s,re.I)
    y=re.search(r'\b(?:19|20)\d\d\b',re.split('doi:|https?://|arxiv:',s,flags=re.I)[0])
    return dict(location=str(loc),raw=s[:2500],title=title,doi=d[0].lower().rstrip('.,;') if d else '',
          pmid=pmid if pmid.isdigit() else m[1] if m else '',arxiv=arxiv or (ar[1] if ar else ''),
          year=year or (y[0] if y else ''),context=context[:800])

def xml(raw):
    root=et.fromstring(raw,et.XMLParser(resolve_entities=False,no_network=True,recover=False))
    for node in root.iter():
        if isinstance(node.tag,str):node.tag=et.QName(node).localname
    ctx={}
    for p in root.findall('.//body//p'):
        for a in p.findall('.//xref[@ref-type="bibr"]'):
            for rid in a.get('rid','').split():
                if rid not in ctx:
                    # Isolate the current sentence, including citations just after punctuation.
                    copy=et.fromstring(et.tostring(p,with_tail=False))
                    mark=copy.findall('.//xref[@ref-type="bibr"]')[p.findall('.//xref[@ref-type="bibr"]').index(a)]
                    mark.text=' CITATIONMARK '+(mark.text or '')
                    left,_,right=text(copy).partition('CITATIONMARK')
                    prefix=re.split(r'(?<=[.!?])\s+(?=[A-Z])',left.strip())[-1]
                    suffix=re.split(r'(?<=[.!?])\s+(?=[A-Z])',right)[0]
                    ctx[rid]=(prefix[-410:]+' '+suffix[:300]).strip()
    refs=[]
    for x in root.findall('.//back//ref-list/ref'):
        ids={i.get('pub-id-type'):text(i) for i in x.findall('.//pub-id')}
        links={i.get('ext-link-type'):i.get('{http://www.w3.org/1999/xlink}href','') for i in x.findall('.//ext-link')}
        title=text(x.find('.//article-title')) or parse_qs(links.get('google-scholar','')).get('title',[''])[0]
        rid=x.get('id','')
        refs.append(ref(text(x),text(x.find('label')).rstrip('.') or rid or len(refs)+1,title,
            ids.get('pmid') or links.get('pmid',''),ids.get('doi') or links.get('doi',''),ctx.get(rid,''),text(x.find('.//year'))))
        refs[-1]['author']=text(x.find('.//surname'))
    meta=root.find('.//article-meta')
    if meta is None:raise ValueError('Expected a JATS journal article.')
    date=next((d for d in meta.findall('pub-date') if d.get('pub-type')=='epub' or d.get('publication-format')=='electronic'),meta.find('pub-date'))
    when='-'.join(text(date.find(k)).zfill(2) for k in ('year','month','day') if text(date.find(k))) if date is not None else ''
    return dict(title=text(meta.find('.//article-title')),date=when,doi=text(meta.find('article-id[@pub-id-type="doi"]')),
         pmid=text(meta.find('article-id[@pub-id-type="pmid"]')),refs=refs,format='JATS XML')

def plain(s,kind='Reference text'):
    s=s.replace('\r','').replace('\u00ad','')
    heading=re.search(r'(?im)^\s*(?:\d+\.?\s*)?(?:r *eferences|bibliography|literature cited)\s*$',s)
    body=s[:heading.start()] if heading else ''
    block=s[heading.end():] if heading else s
    if kind=='PDF' and not heading:raise ValueError('No bibliography heading found. Paste the references in the text tab.')
    block=re.split(r'(?im)^\s*(?:appendix|supplementary materials?)\b',block)[0]
    if kind=='PDF':
        block=block.replace('\f','\n')
        block=re.split(r'(?im)^[ \t]*(?:technical appendices|appendices|a\s{3,}[A-Z])',block)[0]
        block=re.sub(r'(?im)^[ \t]*(?:preprint|\d{1,3}|under review as a conference paper[^\n]*)[ \t]*$','',block.replace('\f','\n'))
        block=re.sub(r'(10\.\d{4,9}/\S+[./-])\n +(?=\w)',r'\1',block)
    pat=r'(?m)^\s*(?:\[(\d{1,4})\]|(\d{1,3})[.)])\s+'
    if kind=='PDF' and re.search(r'(?m)^\s*\[\d{1,4}\]',block):pat=r'(?m)^\s*\[(\d{1,4})\]()\s+'
    marks=list(re.finditer(pat,block))
    if kind=='PDF' and marks:
        bracketed=any(m[1] for m in marks)
        marks=[m for m in marks if m[1] or (not bracketed and int(m[2])<1000)]
        if len(marks)<2 and len(block)>1600:marks=[]
    refs=[]
    if marks:
        contexts={}
        body=body.replace('\n',' ')
        for marker in re.finditer(r'\[([0-9 ,;–—-]+)\]',body):
            for lo,hi in re.findall(r'(\d{1,4})(?:\s*[-–—]\s*(\d{1,4}))?',marker[1]):
                for number in range(int(lo), min(int(hi or lo),int(lo)+99)+1):
                    contexts.setdefault(str(number),body[max(0,marker.start()-220):marker.end()+110])
        for i,m in enumerate(marks):
            no=m[1] or m[2];s1=block[m.end():marks[i+1].start() if i+1<len(marks) else None]
            refs.append(ref(' '.join(s1.split()),no,context=contexts.get(no,'')))
    else:
        parts=re.split(r'\n\s*\n',block.strip()) if kind=='PDF' or '\n\n' in block else block.splitlines()
        if kind=='PDF' and len(re.findall(r'(?m)^[A-Z][a-zA-Z]+ ',block))>=5:
            parts=re.split(r'\n(?=[A-Z][a-zA-Z.-]+ )',block.strip())
        if kind=='PDF' and (len(parts)<2 or any(len(i)>2100 for i in parts)):raise ValueError('Ambiguous PDF layout. Paste one citation per line.')
        refs=[ref(' '.join(v.split()),i+1) for i,v in enumerate(parts) if len(v.strip())>9]
    for r in refs:
        m=re.search(r'[“\"]([^”\"]{12,250})[”\"]',r['raw'])
        if m:r['title']=m[1]
    return dict(title=' '.join(body.split())[:110] or 'Submitted references',format=kind,refs=refs,doi='',pmid='',date='')

def document(raw):
    if raw.startswith(b'%PDF'):
        p=subprocess.run(['pdftotext','-layout','-f','1','-l','180','-','-'],input=raw,capture_output=True,timeout=25)
        if p.returncode:raise ValueError('Unable to read PDF.')
        return plain(p.stdout.decode(errors='replace'),'PDF')
    return xml(raw)

def paper(value):
    value=value.strip()
    url=urlsplit(value)
    host=(url.hostname or '').lower()
    path=url.path
    if host in ('doi.org','dx.doi.org') and path.lower().startswith('/10.48550/arxiv.'):
        return paper('https://arxiv.org/abs/'+path.split('.')[-2][-4:]+'.'+path.split('.')[-1])
    if host in ('arxiv.org','www.arxiv.org'):
        m=re.fullmatch(r'/(?:pdf|abs)/('+AR+r')(?:\.pdf)?/?',path)
        if m:return document(fetch('https://arxiv.org/pdf/'+m[1]))
    if host=='openreview.net':
        i=parse_qs(url.query).get('id',[''])[0]
        if re.fullmatch(r'[\w-]{6,30}',i):return document(fetch('https://openreview.net/pdf?id='+i))
    if host in ('pubmed.ncbi.nlm.nih.gov','pmc.ncbi.nlm.nih.gov','www.ncbi.nlm.nih.gov','europepmc.org') or not host:
        m=re.search(r'\bPMC\d+\b',value,re.I)
        if m:value=m[0].upper()
        elif host=='pubmed.ncbi.nlm.nih.gov':value=path.strip('/')
    if re.fullmatch(r'PMC\d+',value,re.I):pmc=value.upper()
    else:
        d=re.search(DOI,re.sub(r'/(full|pdf|xml)/?$','',value),re.I)
        if d:q='DOI:"'+d[0].rstrip('/')+'"'
        elif value.isdigit():q='EXT_ID:'+value+' AND SRC:MED'
        else:raise ValueError('Use a PMC, PubMed, arXiv or OpenReview URL, a DOI, or upload a PDF or JATS file.')
        try:hits=epmc(q,5,False)
        except Unavailable:
            if d:return deposited(d[0])
            raise
        pmc=next((a['pmcid'] for a in hits if a.get('pmcid')),None)
        if not pmc:
            if d:return deposited(d[0])
            raise Unavailable('No public full text found. Upload the PDF or XML.')
    try:return xml(fetch(BASE+pmc+'/fullTextXML'))
    except (Unavailable,et.XMLSyntaxError):
        return xml(fetch('https://pmc-oa-opendata.s3.amazonaws.com/'+pmc+'.1/'+pmc+'.1.xml'))

def deposited(d):
    import json
    from urllib.parse import quote
    a=json.loads(fetch('https://api.crossref.org/works/'+quote(d,safe='/')))['message']
    refs=[ref(x.get('unstructured') or ' '.join(str(x.get(k,'')) for k in ('author','article-title','journal-title','year','DOI')),x.get('key') or i,x.get('article-title',''),doi=x.get('DOI',''),year=x.get('year','')) for i,x in enumerate(a.get('reference',[]),1)]
    return dict(title=a.get('title',[d])[0],date=str(a.get('published',{}).get('date-parts',[['']])[0][0]),pmid='',doi=d,refs=refs,format='Crossref deposit only')

