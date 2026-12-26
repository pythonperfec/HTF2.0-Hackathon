import hashlib
import re
from selectolax.lexbor import LexborHTMLParser
from clean import clean_html

def _tokens(text): return max(1,len(text)//4)
def _id(pos,path,content): return f'{pos}-{hashlib.sha256((path+"\0"+content).encode()).hexdigest()[:12]}'

def slice_html(html):
    cleaned=clean_html(html); tree=LexborHTMLParser(cleaned['html']); slices=[]; path=[]
    nodes=tree.css('h1,h2,h3,h4,p,ul,ol,table,blockquote,article,.review,.reply,[data-reply]')
    for node in nodes:
        tag=node.tag
        if tag.startswith('h') and len(tag)==2:
            level=int(tag[1]); path=path[:level-1]+[node.text(strip=True)]; continue
        if tag in ('article','blockquote') or 'review' in (node.attributes.get('class','')) or 'reply' in (node.attributes.get('class','')) or 'data-reply' in node.attributes:
            if tag=='article' and node.css_first('h1,h2,h3,h4,p,ul,ol,table,blockquote,article,.review,.reply,[data-reply]'):
                continue
            kind='reply' if tag in ('article','blockquote') or 'reply' in node.attributes.get('class','') or 'data-reply' in node.attributes else 'review'
        elif tag=='table': kind='table'
        elif tag in ('ul','ol'): kind='list'
        else: kind='section'
        if tag=='table':
            caption=node.css_first('caption'); cap=caption.text(strip=True) if caption else ''
            head=node.css_first('thead'); header=' | '.join(c.text(strip=True) for c in head.css('th,td')) if head else ''
            rows=[]
            for row in node.css('tr'):
                parent=row.parent; table_depth=0
                while parent:
                    if parent.tag=='table': table_depth+=1
                    parent=parent.parent
                if table_depth!=1: continue
                if head and row.parent and row.parent.tag=='thead': continue
                direct=[]
                child=row.child
                while child:
                    if child.tag in ('th','td'):
                        cell_html=re.sub(r'<table\b.*?</table\s*>','',child.html,re.I|re.S)
                        direct.append(LexborHTMLParser(cell_html).text(strip=True))
                    child=child.next
                cells=' | '.join(direct)
                if cells and cells!=header: rows.append(cells)
            content='\n'.join(x for x in [cap,header,*rows] if x)
        else: content=node.text(separator='\n',strip=False)
        content=re.sub(r'\s+',' ',content).strip()
        if not content.strip(): continue
        title=path[-1] if path else (content.strip().splitlines()[0][:120])
        prefix=' > '.join(path)
        max_chars=1800
        chunks=[content[i:i+max_chars] for i in range(0,len(content),max_chars)]
        for chunk in chunks:
            full=prefix+' > '+chunk if prefix else chunk
            pos=len(slices)+1
            slices.append({'slice_id':_id(pos,prefix,full),'kind':kind,'title':title,'tokens':_tokens(full),'content':full,'date':None,'warnings':list(cleaned['warnings'])})
    return slices,cleaned['warnings']

def rank_slices(slices,query):
    terms=set(re.findall(r'\w+',query.lower()))
    return sorted(slices,key=lambda s:sum(1 for t in terms if t in s['content'].lower()),reverse=True)[:25]

def slice_page(html,query=''):
    slices,warnings=slice_html(html)
    return rank_slices(slices,query),warnings
