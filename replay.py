import argparse
import asyncio
import hashlib
import json
import re
import statistics
from pathlib import Path
from urllib.parse import urlparse

import httpx

CONTRACT='agent-search/1'
BASE_URL='http://127.0.0.1:8790'


def find_requests(log_path):
    text=Path(log_path).read_text(encoding='utf-8',errors='replace')
    decoder=json.JSONDecoder(); unique={}
    for match in re.finditer(r'INFO:agent-search:(?=\{)',text):
        try: entry,_=decoder.raw_decode(text,match.end())
        except json.JSONDecodeError: continue
        request=entry.get('request') if isinstance(entry,dict) else None
        if entry.get('path')!='/find' or not isinstance(request,dict): continue
        query=request.get('query'); role=request.get('role')
        if not isinstance(query,str) or (role is not None and not isinstance(role,str)): continue
        source=request.get('source') or {}
        host=(urlparse(source.get('search_url','')).hostname or '').lower()
        if host.endswith('.sites.hack.produck.dev'): continue
        key=(query,role)
        unique.setdefault(key,{'query':query,'role':role})
    return list(unique.values())


def query_id(query,role):
    value=json.dumps([query,role],ensure_ascii=False,separators=(',',':')).encode()
    return hashlib.sha256(value).hexdigest()[:12]


async def find_one(client,request):
    body={'contract':CONTRACT,'query':request['query'],'role':request['role'],'freshness':None}
    start=asyncio.get_running_loop().time()
    try:
        response=await client.post(BASE_URL+'/find',json=body,timeout=25)
        elapsed=asyncio.get_running_loop().time()-start
        data=response.json()
        results=data.get('results',[]) if response.is_success and isinstance(data,dict) else []
        return {'status':response.status_code,'seconds':elapsed,'results':results[:3]}
    except Exception as error:
        return {'status':0,'seconds':asyncio.get_running_loop().time()-start,'results':[],
                'error':type(error).__name__}


async def inspect_and_open(client,result):
    url=result.get('url')
    page={'url':url,'find_title':result.get('title',''),'slices':[]}
    start=asyncio.get_running_loop().time()
    try:
        response=await client.post(BASE_URL+'/inspect',json={'contract':CONTRACT,'url':url,'query':result.get('title','')},timeout=25)
        page['inspect_status']=response.status_code
        body=response.json() if response.is_success else {}
        outline=body.get('outline',[]) if isinstance(body,dict) else []
        page['slices']=[{'slice_id':item.get('slice_id'),'kind':item.get('kind'),'title':item.get('title',''),
                         'tokens':item.get('tokens',0)} for item in outline if isinstance(item,dict)]
        if page['slices']:
            item=page['slices'][0]
            opened=await client.post(BASE_URL+'/open',json={'contract':CONTRACT,'url':url,'slice_id':item['slice_id']},timeout=25)
            item['open_status']=opened.status_code
            if opened.is_success:
                content=opened.json(); item['content']=content.get('content',''); item['date']=content.get('date')
            else:
                item['content']=''
        return page
    except Exception as error:
        page['inspect_status']=0; page['error']=type(error).__name__
        return page
    finally:
        page['seconds']=asyncio.get_running_loop().time()-start


async def replay(log_path):
    requests=find_requests(log_path); records=[]
    async with httpx.AsyncClient() as client:
        for offset in range(0,len(requests),3):
            batch=requests[offset:offset+3]
            found=await asyncio.gather(*(find_one(client,item) for item in batch))
            for request,result in zip(batch,found):
                pages=await asyncio.gather(*(inspect_and_open(client,item) for item in result['results']))
                records.append({'query_id':query_id(request['query'],request['role']),**request,
                                'find':result,'pages':pages})
    result={'source_log':Path(log_path).name,'records':records}
    result['summary']=summarize(result)
    return result


def summarize(data):
    records=data.get('records',[])
    times=[record.get('find',{}).get('seconds',0) for record in records]
    return {'find_calls':len(records),'find_max_seconds':max(times,default=0),
            'find_median_seconds':statistics.median(times) if times else 0,
            'empty_results':sum(not record.get('find',{}).get('results') for record in records),
            'open_404s':sum(slice_.get('open_status')==404 for record in records
                            for page in record.get('pages',[]) for slice_ in page.get('slices',[]))}


def compare_replays(before,after):
    old={record['query_id']:record for record in before.get('records',[])}
    new={record['query_id']:record for record in after.get('records',[])}
    changed=[]
    for identifier in sorted(old.keys()|new.keys()):
        left,right=old.get(identifier),new.get(identifier)
        def view(record):
            if record is None: return None
            pages=[]
            for page in record.get('pages',[]):
                pages.append({'url':page.get('url'),'inspect_status':page.get('inspect_status'),
                              'slices':[{'title':item.get('title'),'kind':item.get('kind'),
                                         'open_status':item.get('open_status'),'content':item.get('content')}
                                        for item in page.get('slices',[])]})
            return {'find':record.get('find',{}).get('results',[]),'pages':pages}
        left_view,right_view=view(left),view(right)
        if left_view!=right_view:
            changed.append({'query_id':identifier,'change':'added' if left is None else 'removed' if right is None else 'output_changed'})
    return {'changed_queries':changed,'changed_count':len(changed),
            'before_summary':before.get('summary') or summarize(before),
            'after_summary':after.get('summary') or summarize(after)}


def save_json(path,data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def main():
    parser=argparse.ArgumentParser(description='Replay recorded non-test-site /find requests against localhost.')
    parser.add_argument('input',help='run log path, or "compare"')
    parser.add_argument('second',nargs='?',help='first replay JSON file in compare mode')
    parser.add_argument('third',nargs='?',help='second replay JSON file in compare mode')
    args=parser.parse_args()
    if args.input=='compare':
        if not args.second or not args.third: parser.error('compare mode requires two replay JSON files')
        before=json.loads(Path(args.second).read_text(encoding='utf-8'))
        after=json.loads(Path(args.third).read_text(encoding='utf-8'))
        result=compare_replays(before,after)
        path=save_json(Path('recon')/f'compare_{Path(args.second).stem}_{Path(args.third).stem}.json',result)
        ids=', '.join(item['query_id'] for item in result['changed_queries']) or 'none'
        print(f'Saved {path}: changed={result["changed_count"]}; query IDs={ids}')
        return
    if args.third: parser.error('replay mode accepts one run log')
    output=asyncio.run(replay(args.input))
    path=save_json(Path('recon')/f'replay_{Path(args.input).stem}.json',output)
    summary=output['summary']
    print(f'Saved {path}: calls={summary["find_calls"]}, max={summary["find_max_seconds"]:.2f}s, '
          f'median={summary["find_median_seconds"]:.2f}s, empty={summary["empty_results"]}, open_404s={summary["open_404s"]}')


if __name__=='__main__':
    main()
