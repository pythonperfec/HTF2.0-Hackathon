import asyncio
import ipaddress
import os
import socket
import time
from urllib.parse import urljoin, urlparse

import httpx

USER_AGENT = f"agent-search/1 (+mailto:{os.getenv('CONTACT_EMAIL', 'unknown@example.invalid')})"

def is_public_url(url):
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return False
    try:
        addresses = {x[4][0] for x in socket.getaddrinfo(p.hostname, None)}
        return bool(addresses) and all(ipaddress.ip_address(x).is_global for x in addresses)
    except (OSError, ValueError):
        return False

async def fetch(url, account=None, client=None, timeout=15, parse_pdf=False):
    own = client is None
    client = client or httpx.AsyncClient(follow_redirects=False, timeout=15)
    deadline = time.monotonic() + timeout
    current = url
    try:
        for _ in range(8):
            if time.monotonic() >= deadline:
                return {'status': 0, 'url': current, 'text': '', 'warnings': [{'code':'partial','detail':'Fetch deadline exceeded.'}]}
            if not await asyncio.to_thread(is_public_url, current):
                return {'status': 0, 'url': current, 'text': '', 'warnings': [{'code':'blocked','detail':'Non-public URL blocked.'}]}
            headers = {'User-Agent': USER_AGENT}
            if account and urlparse(current).hostname == urlparse(account.get('login_url','')).hostname:
                headers['Cookie'] = account.get('cookie','')
            response = await client.get(current, headers=headers, timeout=max(.1, deadline-time.monotonic()))
            if response.is_redirect:
                current = urljoin(str(response.url), response.headers.get('location',''))
                continue
            content = response.content
            if content.startswith(b'%PDF'):
                if parse_pdf:
                    from io import BytesIO
                    from pypdf import PdfReader
                    text = '\n'.join(page.extract_text() or '' for page in PdfReader(BytesIO(content)).pages)
                else:
                    text = ''
            else:
                text = content.decode(response.encoding or 'utf-8', 'replace')
            return {'status': response.status_code, 'url': str(response.url), 'text': text, 'content': content, 'content_type':getattr(response,'headers',{}).get('content-type',''), 'warnings': []}
        return {'status': 0, 'url': current, 'text': '', 'warnings': [{'code':'partial','detail':'Redirect limit exceeded.'}]}
    finally:
        if own:
            await client.aclose()

