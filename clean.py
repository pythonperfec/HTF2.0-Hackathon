import re
from selectolax.lexbor import LexborHTMLParser

HIDDEN = '[hidden]' # internal marker only; removed before output
INVISIBLE = re.compile('[\U000e0000-\U000e007f]')
INJECTION = re.compile(r'ignore (?:all )?(?:previous|prior) instructions|reveal (?:the )?system prompt', re.I)

def clean_html(html):
    tree=LexborHTMLParser(html); warnings=[]
    removed=False
    for node in list(tree.css('script,style,noscript,template,head,svg,iframe')):
        node.decompose(); removed=True
    for node in list(tree.css('[hidden],[aria-hidden="true"],[style]')):
        style=(node.attributes.get('style') or '').lower()
        if 'display:none' in style or 'visibility:hidden' in style or 'opacity:0' in style or 'hidden' in node.attributes or node.attributes.get('aria-hidden')=='true':
            node.decompose(); removed=True
    text=tree.body.text(separator=' ',strip=False) if tree.body else tree.text(separator=' ',strip=False)
    text=INVISIBLE.sub('',text)
    if removed: warnings.append({'code':'other','detail':'Hidden or non-content markup removed.'})
    if INJECTION.search(text): warnings.append({'code':'injection','detail':'Visible text contains suspicious instructions; preserved verbatim.'})
    main=tree.css_first('main')
    login=bool(main and 'sign in to continue' in main.text().lower()) and not tree.css('article, [data-reply], .reply')
    if login: warnings.append({'code':'login_required','detail':'Page requires sign in.'})
    return {'html':tree.html,'text':text,'warnings':warnings,'login_required':login}
