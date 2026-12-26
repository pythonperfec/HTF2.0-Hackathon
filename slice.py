import hashlib
import re
from selectolax.lexbor import LexborHTMLParser
from clean import clean_html, strip_invisible

MAX_CHARS = 1700
TARGET = 1300
HEADINGS = {'h1': 1, 'h2': 2, 'h3': 3, 'h4': 4, 'h5': 5, 'h6': 6}
BLOCK = {'p', 'div', 'ul', 'ol', 'li', 'table', 'pre', 'blockquote', 'article', 'section', 'dl', 'dt',
         'dd', 'form', 'figure', 'figcaption', 'header', 'footer', 'main', 'aside', 'details',
         'summary', 'address', *HEADINGS}
HTML_HINT = re.compile(r'<(?:!doctype|html|body|p|div|table|h[1-6]|pre|article|main|section|ul|ol)\b', re.I)
USER_TOKEN = re.compile(r'(?:review|reply|comment)(?:[-_](?:item|body|card|content|text))?', re.I)
USER_CONTEXT = re.compile(r'forum|thread|repl(?:y|ies)|review|comment|discussion', re.I)
VALUE = re.compile(r'[\s$€£(+\-–—]*\d[\d,.\s]*[)%]*')
YEAR = re.compile(r'(?:19|20)\d{2}')
SECTION = re.compile(r'\d+(?:\.\d+)*\.?\s{1,3}[A-Z][^.]{2,80}')
KEEP_LINES = re.compile(r'\S\s{3,}\S|\d[\d,.]*\s+[($]*\d')


def _squash(text):
    return re.sub(r'\s+', ' ', text or '').strip()


def _children(node):
    child = node.child
    while child is not None:
        yield child
        child = child.next


def _has(node, tags, depth=0):
    for child in _children(node):
        if child.tag in tags or (depth < 200 and _has(child, tags, depth + 1)):
            return True
    return False


def _text(node):
    return _squash(node.text(separator=' ' if _has(node, BLOCK) else '', strip=False))


def _split(text):
    if len(text) <= MAX_CHARS:
        return [text]
    parts, current = [], ''
    for sentence in re.split(r'(?<=[.!?;])\s+', text):
        while len(sentence) > MAX_CHARS:
            if current:
                parts.append(current)
                current = ''
            parts.append(sentence[:MAX_CHARS])
            sentence = sentence[MAX_CHARS:]
        if current and len(current) + len(sentence) > TARGET:
            parts.append(current)
            current = sentence
        else:
            current = f'{current} {sentence}'.strip()
    return parts + ([current] if current else [])


def _merge_cells(cells):
    merged = []
    for cell in cells:
        if not cell:
            continue
        if merged and cell in (')', '%', ')%'):
            merged[-1] += cell
        elif merged and merged[-1] in ('$', '€', '£', '(', '$('):
            merged[-1] += cell
        else:
            merged.append(cell)
    return merged


class Builder:
    def __init__(self, date=None):
        self.slices, self.path, self.buffer, self.recent = [], [], [], []
        self.size, self.date = 0, date

    def where(self):
        return ' > '.join(text for _, text in self.path)

    def emit(self, kind, content, title=None):
        content = content.strip()
        if not content:
            return
        where = self.where()
        full = f'{where}\n{content}' if where else content
        digest = hashlib.sha256(full.encode('utf-8', 'replace')).hexdigest()[:12]
        self.slices.append({
            'slice_id': f'{len(self.slices) + 1}-{digest}', 'kind': kind,
            'title': (title or (self.path[-1][1] if self.path else content.split('\n')[0]))[:120],
            'tokens': max(1, len(full) // 4), 'content': full, 'date': self.date, 'warnings': []})

    def flush(self):
        if self.buffer:
            self.emit('section', '\n'.join(self.buffer))
        self.buffer, self.size = [], 0

    def heading(self, level, text):
        self.flush()
        self.recent = []
        if text:
            self.path = [p for p in self.path if p[0] < level] + [(level, text[:150])]

    def prose(self, text, keep=False):
        text = text if keep else _squash(text)
        if not text.strip():
            return
        for part in _split(text):
            if self.buffer and self.size + len(part) > TARGET:
                self.flush()
            self.buffer.append(part)
            self.size += len(part)
        self.recent = (self.recent + [text])[-3:] if len(text) <= 200 else []

    def table(self, rows, caption=''):
        rows = [r for r in rows if any(r)]
        if not rows:
            return
        cells = [c for r in rows for c in r]
        if sum(not c for c in cells) * 2 > len(cells):
            rows = [_merge_cells(r) for r in rows]
        header = 0
        for row in rows[:4]:
            if any(VALUE.fullmatch(c) and not YEAR.fullmatch(c) for c in row if c):
                break
            header += 1
        header = min(max(1, header), len(rows) - 1)
        lines = [' | '.join(r) for r in rows]
        head = '\n'.join(lines[:header])
        if len(head) > 700:
            head = lines[0][:300]
        intro = '\n'.join(([caption] if caption else []) + self.recent)
        title = caption or (self.path[-1][1] if self.path else ' '.join(self.recent[-2:])) or None
        prefix = '\n'.join(x for x in (intro, head) if x)
        self.flush()
        body, size = [], len(prefix)
        for line in lines[header:]:
            line = line[:MAX_CHARS]
            if body and size + len(line) > MAX_CHARS:
                self.emit('table', '\n'.join([prefix, *body]), title)
                body, size = [], len(prefix)
            body.append(line)
            size += len(line) + 1
        self.emit('table', '\n'.join([prefix, *body]), title)
        self.recent = []

    def plain(self, text):
        paragraph, table = [], []

        def end_paragraph():
            if paragraph:
                keep = sum(bool(KEEP_LINES.search(x)) for x in paragraph) * 3 > len(paragraph)
                self.prose('\n'.join(paragraph) if keep else ' '.join(x.strip() for x in paragraph), keep)
                paragraph.clear()

        def end_table():
            if table:
                self.table([r for r in table if not all(re.fullmatch(r':?-*:?', c) for c in r)])
                table.clear()

        for line in text.replace('\r', '').split('\n') + ['']:
            stripped = line.strip()
            if stripped.startswith('|') and stripped.count('|') > 1:
                end_paragraph()
                table.append([c.strip() for c in stripped.strip('|').split('|')])
                continue
            end_table()
            markdown = re.match(r'(#{1,6})\s+(.+)', stripped)
            if markdown:
                end_paragraph()
                self.heading(len(markdown.group(1)), markdown.group(2).strip('# '))
            elif re.fullmatch(r'Page \d+', stripped):
                end_paragraph()
                self.heading(1, stripped)
            elif not paragraph and SECTION.fullmatch(stripped):
                self.heading(2, stripped)
            elif not stripped:
                end_paragraph()
            else:
                paragraph.append(line.rstrip())
                if sum(map(len, paragraph)) > TARGET:
                    end_paragraph()
        end_paragraph()


def _rows(node):
    for child in _children(node):
        if child.tag == 'tr':
            yield [_text(cell) for cell in _children(child) if cell.tag in ('td', 'th')]
        elif child.tag in ('thead', 'tbody', 'tfoot'):
            yield from _rows(child)


def _table(node, builder):
    if _has(node, {'table'}):
        return False
    rows = list(_rows(node))
    if not rows or max((len(c) for r in rows for c in r), default=0) > 1200:
        return False
    caption = next((_text(c) for c in _children(node) if c.tag == 'caption'), '')
    builder.table(rows, caption)
    return True


def _user_kind(node, builder, context):
    attrs = node.attributes
    tokens = (attrs.get('class') or '').split() + (attrs.get('itemprop') or '').split()
    match = next((t for t in tokens if USER_TOKEN.fullmatch(t)), None)
    if match:
        return 'review' if 'review' in match.lower() else 'reply'
    if 'data-reply' in attrs:
        return 'reply'
    around = f'{context} {builder.where()}'
    if node.tag == 'article' and USER_CONTEXT.search(around):
        return 'review' if 'review' in around.lower() else 'reply'
    return None


def _walk(node, builder, context, depth=0):
    for child in _children(node):
        tag = child.tag or ''
        if not tag or not tag[0].isalpha():
            continue
        if tag in HEADINGS:
            builder.heading(HEADINGS[tag], _text(child))
        elif tag == 'table' and _table(child, builder):
            continue
        elif tag == 'pre':
            builder.plain(child.text(separator='', strip=False))
        elif tag in ('ul', 'ol') and not _has(child, {'table', 'pre', 'article', *HEADINGS}):
            for item in _children(child):
                if item.tag == 'li' and _text(item):
                    builder.prose('- ' + _text(item))
        else:
            kind = _user_kind(child, builder, context)
            text = _text(child) if kind else ''
            if kind and 0 < len(text) <= 4000:
                builder.flush()
                for part in _split(text):
                    builder.emit(kind, part, f'User {kind}: {part[:80]}')
            elif depth < 200 and _has(child, BLOCK):
                builder.prose(child.text(deep=False, separator=' ', strip=False))
                _walk(child, builder, context, depth + 1)
            else:
                builder.prose(_text(child))


def parse_page(text):
    """Return every slice of a page. Never truncate here: /open depends on it."""
    if not HTML_HINT.search(text[:50000]):
        builder = Builder()
        builder.plain(strip_invisible(text))
        builder.flush()
        return {'slices': builder.slices, 'warnings': [], 'date': None, 'login_required': False}
    cleaned = clean_html(text)
    result = {'slices': [], 'warnings': cleaned['warnings'], 'date': cleaned['date'],
              'login_required': cleaned['login_required']}
    if cleaned['login_required']:
        return result
    tree = LexborHTMLParser(cleaned['html'])
    body = tree.body
    if body is None:
        return result
    main = tree.css_first('main') or tree.css_first('[role="main"]')
    root = main if main is not None and len(_squash(main.text())) > 200 else body
    builder = Builder(cleaned['date'])
    _walk(root, builder, body.attributes.get('class') or '')
    builder.flush()
    result['slices'] = builder.slices
    return result


def slice_page(html, query=''):
    page = parse_page(html)
    return page['slices'], page['warnings']


slice_html = slice_page