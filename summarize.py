import json, sys
from pathlib import Path

raw = Path(sys.argv[1]).read_bytes()
text = raw.decode('utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8', 'replace')
text = text.replace('\r', '').replace('\n', '')
decoder, out, bad = json.JSONDecoder(strict=False), [], 0
count = dict(find=0, find_empty=0, inspect=0, inspect_empty=0, open=0, open_failed=0)
for part in text.split('INFO:agent-search:')[1:]:
    try:
        entry = decoder.raw_decode(part.strip())[0]
        if 'request' not in entry:
            continue
        req, res = entry['request'], json.loads(entry['response'], strict=False)
    except ValueError:
        bad += 1
        continue
    if entry['path'] == '/find':
        items = res.get('results', [])
        count['find'] += 1
        count['find_empty'] += not items
        out.append(f"\nFIND {req.get('query')} [{req.get('role')}] {'SITE' if req.get('source') else 'WEB'}")
        out += [f"   {i['trust']} {i['url'][:110]}" for i in items[:3]]
    elif entry['path'] == '/inspect':
        items = res.get('outline', [])
        codes = [w.get('code') for w in res.get('warnings', [])]
        count['inspect'] += 1
        count['inspect_empty'] += not items
        out.append(f"INSPECT {req.get('url','')[:90]} | {req.get('query','')[:50]} | {len(items)} slices {codes}")
        out += [f"   [{i['kind']}] {i['tokens']} {i['title'][:80]}" for i in items[:3]]
    elif entry['path'] == '/open':
        count['open'] += 1
        count['open_failed'] += entry['status'] != 200
        body = ' '.join((res.get('content') or str(res)).split())
        out.append(f"OPEN {entry['status']} {req.get('url','')[:70]} | {body[:130]}")
report = '\n'.join([f'{count} unreadable={bad}'] + out)
Path('recon/summary.txt').write_text(report, encoding='utf-8')
print(count, 'unreadable =', bad)