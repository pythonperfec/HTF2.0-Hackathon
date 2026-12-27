import hashlib
import re
from selectolax.lexbor import LexborHTMLParser
from clean import clean_html, strip_invisible, INJECTION

MAX_CHARS = 2200
TARGET = 1800
HEADINGS = {'h1': 1, 'h2': 2, 'h3': 3, 'h4': 4, 'h5': 5, 'h6': 6}
BLOCK = {'p', 'div', 'ul', 'ol', 'li', 'table', 'pre', 'blockquote', 'article', 'section', 'dl', 'dt',
         'dd', 'form', 'figure', 'figcaption', 'header', 'footer', 'main', 'aside', 'details',
         'summary', 'address', *HEADINGS}
HTML_HINT = re.compile(r'<(?:!doctype|html|body|p|div|table|h[1-6]|pre|article|main|section|ul|ol)\b', re.I)
USER_TOKEN = re.compile(r'(?:review|reply|comment)(?:[-_](?:item|body|card|content|text))?', re.I)
USER_CONTEXT = re.compile(r'forum|thread|repl(?:y|ies)|review|comment|discussion', re.I)
VALUE = re.compile(r'[\s$€£(+\-–—]*\d[\d,.\s]*[)%]*')
DATA_CELL = re.compile(r'\d{4}-\d{2}-\d{2}|(?:[A-Za-z]+\s+)?v?\d+\.\d+\.\d+')
YEAR = re.compile(r'(?:19|20)\d{2}')
SECTION = re.compile(r'\d+(?:\.\d+)*\.?\s{1,3}[A-Z][^.]{2,80}')
KEEP_LINES = re.compile(r'\S\s{3,}\S|\d[\d,.]*\s+[($]*\d')
FINANCIAL_STATEMENT = re.compile(
    r'\b(?:balance sheets?|income statements?|statements? of operations|'
    r'statements? of cash flows?|cash flow statements?|'
    r'statements? of (?:stockholders|shareholders)\'? equity|'
    r'statements? of comprehensive income|financial position|'
    r'consolidated statements?|condensed consolidated|'
    r'operating activities|investing activities|financing activities|'
    r'total assets|total liabilities|gross profit|operating income|net income|'
    r'earnings per share|cost of revenue|cost of sales)\b',
    re.I,
)
SKIP_LINK_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico', '.zip', '.gz', '.tar',
                        '.mp4', '.mov', '.mp3', '.wav', '.css', '.js', '.json', '.xml', '.rss')
NAV_LINK_TEXT = {'home', 'back', 'next', 'previous', 'prev', 'menu', 'help', 'faq', 'search', 'skip', 'top',
                 'login', 'log in', 'sign in', 'sign up', 'register', 'logout', 'privacy', 'terms', 'contact',
                 'about', 'cookies', 'share', 'print'}
DOC_LINK_HINT = re.compile(
    r'(?:\.pdf\b|\.html?\b|full[\s\-_]?text|document|download|view\s+(?:report|pdf|document|case|opinion)|'
    r'report|filing|opinion|10-[kq]|specification|\brfc\b|/doc(?:s)?/|/archive(?:s)?/)',
    re.I,
)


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


def _split(text, max_chars=MAX_CHARS, target=TARGET):
    if len(text) <= max_chars:
        return [text]
    parts, current = [], ''
    for sentence in re.split(r'(?<=[.!?;])\s+', text):
        while len(sentence) > max_chars:
            if current:
                parts.append(current)
                current = ''
            parts.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if current and len(current) + len(sentence) > target:
            parts.append(current)
            current = sentence
        else:
            current = f'{current} {sentence}'.strip()
    return parts + ([current] if current else [])


def _merge_cells(cells):
    merged = []
    index = 0
    currency = {'$', '€', '£', '¥', 'â‚¬', 'Â£'}
    while index < len(cells):
        cell = cells[index]
        if cell in currency:
            next_index = index + 1
            while next_index < len(cells) and not cells[next_index]:
                next_index += 1
            if next_index < len(cells):
                merged.append(cell + cells[next_index])
                index = next_index + 1
                continue
        if merged and cell in (')', '%', ')%'):
            merged[-1] += cell
        elif merged and merged[-1] in ('$', '€', '£', '(', '$('):
            merged[-1] += cell
        else:
            merged.append(cell)
        index += 1
    return merged


class Builder:
    def __init__(self, date=None):
        self.slices, self.path, self.buffer, self.recent = [], [], [], []
        self.size, self.date = 0, date
        self.buf_link_only = True

    def where(self):
        return ' > '.join(text for _, text in self.path)

    def emit(self, kind, content, title=None, link_only=False):
        content = content.strip()
        if not content:
            return
        where = self.where()
        full = f'{where}\n{content}' if where else content
        digest = hashlib.sha256(full.encode('utf-8', 'replace')).hexdigest()[:12]
        base_title = title or (self.path[-1][1] if self.path else content.split('\n')[0])
        if kind == 'table':
            rows = [line for line in content.splitlines() if '|' in line]
            labels = [line.split('|', 1)[0].strip() for line in rows[1:] if line.split('|', 1)[0].strip()]
            distinct = labels[0] if labels else ' '.join(content.split()[:8])
            if len(labels) > 1 and labels[-1] != labels[0]: distinct += '–' + labels[-1]
        else:
            distinct = ' '.join(content.split()[:8])
        item = {
            'slice_id': f'{len(self.slices) + 1}-{digest}', 'kind': kind,
            'title': f'{base_title} · {distinct}'[:159],
            'tokens': max(1, len(full) // 4), 'content': full, 'date': self.date, 'warnings': []}
        if link_only:
            item['link_only'] = True
        self.slices.append(item)

    def flush(self):
        if self.buffer:
            self.emit('section', '\n'.join(self.buffer), link_only=self.buf_link_only)
        self.buffer, self.size, self.buf_link_only = [], 0, True

    def heading(self, level, text):
        self.flush()
        self.recent = []
        if text:
            self.path = [p for p in self.path if p[0] < level] + [(level, text[:150])]

    def prose(self, text, keep=False, link_only=False):
        text = text if keep else _squash(text)
        if not text.strip():
            return
        for part in _split(text, max(1, MAX_CHARS - len(self.where()) - 1), TARGET):
            if self.buffer and self.size + len(part) > TARGET:
                self.flush()
            if not self.buffer:
                self.buf_link_only = link_only
            else:
                self.buf_link_only = self.buf_link_only and link_only
            self.buffer.append(part)
            self.size += len(part)
        self.recent = (self.recent + [text])[-3:] if len(text) <= 200 else []

    def table(self, rows, caption=''):
        rows = [r for r in rows if any(r)]
        if not rows:
            return
        cells = [c for r in rows for c in r]
        if any(c.strip() in {'$', '€', '£', '¥', 'â‚¬', 'Â£'} for c in cells):
            rows = [_merge_cells(r) for r in rows]
        header = 0
        for row in rows[:4]:
            if any(DATA_CELL.fullmatch(c) or (VALUE.fullmatch(c) and not YEAR.fullmatch(c)) for c in row if c):
                break
            header += 1
        header = min(max(1, header), len(rows) - 1)
        lines = [' | '.join(r) for r in rows]
        head = '\n'.join(lines[:header])
        intro = '\n'.join(([caption] if caption else []) + self.recent)
        title = caption or (self.path[-1][1] if self.path else ' '.join(self.recent[-2:])) or None
        prefix = '\n'.join(x for x in (intro, head) if x)
        self.flush()
        body, size, chunks = [], len(prefix), []
        for line in lines[header:]:
            if body and size + len(line) > 3600:
                chunks.append(body)
                body, size = [], len(prefix)
            body.append(line)
            size += len(line) + 1
        if body: chunks.append(body)
        if len(chunks) > 1 and len('\n'.join(chunks[-1])) < 600:
            combined='\n'.join([*chunks[-2], *chunks[-1]])
            if len(prefix)+len(combined)+1 <= 3600:
                chunks[-2:] = [chunks[-2]+chunks[-1]]
        for chunk in chunks:
            self.emit('table', '\n'.join([prefix, *chunk]), title)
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
    row_nodes = []

    def collect(parent):
        for child in _children(parent):
            if child.tag == 'tr':
                row_nodes.append(child)
            elif child.tag in ('thead', 'tbody', 'tfoot'):
                collect(child)

    collect(node)
    spans = {}
    for row_index, row in enumerate(row_nodes):
        values = {column: text for column, (last_row, text) in spans.items() if last_row >= row_index}
        spans = {column: span for column, span in spans.items() if span[0] >= row_index}
        column = 0
        for cell in _children(row):
            if cell.tag not in ('td', 'th'):
                continue
            while column in values:
                column += 1
            text = _text(cell)
            values[column] = text
            try:
                rowspan = max(1, int(cell.attributes.get('rowspan') or '1'))
            except ValueError:
                rowspan = 1
            if rowspan > 1:
                spans[column] = (row_index + rowspan - 1, text)
            column += 1
        yield [values.get(index, '') for index in range(max(values, default=-1) + 1)]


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
    children = list(_children(node))
    index = 0
    while index < len(children):
        child = children[index]
        tag = child.tag or ''
        kind = _user_kind(child, builder, context)
        if kind:
            builder.flush()
            group, lines, size = [], [], 0
            while index < len(children):
                post = children[index]
                post_kind = _user_kind(post, builder, context)
                tag = post.tag or ''
                if post_kind is None and (not tag or not tag[0].isalpha()) and not _text(post):
                    index += 1
                    continue
                if post_kind != kind: break
                text = _text(post)
                if not text: index += 1; continue
                injection = bool(INJECTION.search(text))
                author_node = post.css_first('[rel="author"],.author,[itemprop="author"]')
                date_node = post.css_first('time[datetime]')
                author = _text(author_node) if author_node else ''
                date = (date_node.attributes.get('datetime') or '') if date_node else ''
                body = text
                for metadata in (author, date):
                    if metadata: body = body.replace(metadata, '', 1).strip()
                line = ' | '.join(x for x in (author, date, body) if x)
                if injection or (lines and size + len(line) + 1 > TARGET):
                    if lines:
                        builder.emit('section', '\n'.join(lines), f'User post: {lines[0][:80]}')
                    lines, size = [], 0
                if injection:
                    builder.emit('section', line, f'User post: {line[:80]}')
                else:
                    lines.append(line); size += len(line) + 1
                index += 1
            if lines:
                builder.emit('section', '\n'.join(lines), f'User post: {lines[0][:80]}')
            continue
        index += 1
        if not tag or not tag[0].isalpha():
            continue
        if tag in HEADINGS:
            builder.heading(HEADINGS[tag], _text(child))
        elif tag == 'table' and _table(child, builder):
            continue
        elif tag == 'pre':
            builder.plain(child.text(separator='', strip=False))
        elif tag in ('ul', 'ol') and not _has(child, {'table', 'pre', 'article', *HEADINGS}):
            list_items = [item for item in _children(child) if item.tag == 'li' and _text(item)]
            link_count = sum(len(item.css('a[href]')) for item in list_items)
            total_chars = sum(len(re.sub(r'\s+', '', _text(item))) for item in list_items)
            link_chars = sum(len(re.sub(r'\s+', '', _text(a))) for item in list_items for a in item.css('a[href]'))
            is_link_list = link_count >= 2 and total_chars > 0 and link_chars / total_chars >= 0.75
            for item in list_items:
                builder.prose('- ' + _text(item), link_only=is_link_list)
        elif tag == 'nav':
            builder.flush()
            _walk(child, builder, context, depth + 1)
            for item in builder.slices[-1:]:
                if item['kind'] == 'section' and child.css('a[href]'):
                    item['link_only'] = True
            builder.flush()
        else:
            if depth < 200 and _has(child, BLOCK):
                builder.prose(child.text(deep=False, separator=' ', strip=False))
                _walk(child, builder, context, depth + 1)
            else:
                text = _text(child)
                links = child.css('a[href]')
                total_chars = len(re.sub(r'\s+', '', text))
                link_chars = sum(len(re.sub(r'\s+', '', _text(a))) for a in links)
                is_link_only = len(links) >= 2 and total_chars > 0 and link_chars / total_chars >= 0.75
                builder.prose(text, link_only=is_link_only)


def parse_page(text):
    """Return every slice of a page. Never truncate here: /open depends on it."""
    if not HTML_HINT.search(text[:50000]):
        builder = Builder()
        builder.plain(strip_invisible(text))
        builder.flush()
        return {'slices': builder.slices, 'warnings': [], 'date': None, 'login_required': False, 'text': strip_invisible(text), 'title': ''}
    cleaned = clean_html(text)
    result = {'slices': [], 'warnings': cleaned['warnings'], 'date': cleaned['date'], 'text': cleaned['text'], 'title': cleaned.get('title',''),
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


def is_financial_statement(item):
    sample = (item.get('title') or '') + '\n' + (item.get('content') or '')[:1500]
    return bool(FINANCIAL_STATEMENT.search(sample))


DATA_MEASURE = re.compile(r'\d+\s*(?:bytes?|bits?|kb|mb|gb|tb|ms|sec|min|hr|%|kg|lb|mi|km|cm|mm)\b|\d+\s+to\s+[+\-−]?\d', re.I)


def split_table_content(content):
    """Split verbatim table slice content into (prefix_lines, header_lines, data_rows)."""
    lines = [line for line in (content or '').splitlines() if line.strip()]
    first_table = next((i for i, line in enumerate(lines) if ' | ' in line), None)
    if first_table is None:
        return lines, [], []
    prefix = lines[:first_table]
    table_lines = lines[first_table:]
    header_count = 0
    for line in table_lines[:4]:
        cells = [c.strip() for c in line.split(' | ')]
        if any(DATA_CELL.fullmatch(c) or (VALUE.fullmatch(c) and not YEAR.fullmatch(c)) or DATA_MEASURE.search(c) for c in cells if c):
            break
        header_count += 1
    header_count = min(max(1, header_count), max(1, len(table_lines) - 1))
    return prefix, table_lines[:header_count], table_lines[header_count:]


def _encode_ranges(indices):
    if not indices:
        return ''
    nums = sorted(set(indices))
    ranges = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f'{start}-{prev}' if start != prev else str(start))
            start = prev = n
    ranges.append(f'{start}-{prev}' if start != prev else str(start))
    return ','.join(ranges)


def parse_projected_slice_id(slice_id):
    match = re.fullmatch(r'(.+)\.r(\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*)', slice_id or '')
    if not match:
        return slice_id, None
    indices = []
    for part in match.group(2).split(','):
        if '-' in part:
            lo, hi = map(int, part.split('-', 1))
            if hi < lo or hi - lo > 500:
                return slice_id, None
            indices.extend(range(lo, hi + 1))
        else:
            indices.append(int(part))
    return match.group(1), indices


def materialize_table_rows(item, row_indices):
    prefix, header, data_rows = split_table_content(item.get('content', ''))
    if not header or not data_rows:
        return item
    valid = [i for i in sorted(set(row_indices)) if 0 <= i < len(data_rows)]
    if not valid:
        return item
    # Keep the heading path plus short non-prose caption lines; drop multi-sentence intro prose.
    kept_prefix = prefix[:1] + [line for line in prefix[1:] if len(line) <= 120 and not line.endswith('.')]
    content = '\n'.join([*kept_prefix, *header, *(data_rows[i] for i in valid)])
    encoded = _encode_ranges(valid)
    projected_id = f"{item['slice_id']}.r{encoded}"
    if len(projected_id) > 190:
        return item
    return {**item, 'slice_id': projected_id, 'content': content, 'tokens': max(1, len(content) // 4)}


def project_table_slice(item, query, document_context=''):
    """For 4+ data-row non-financial tables, return title, header, and matching rows verbatim."""
    if item.get('kind') != 'table' or is_financial_statement(item):
        return item
    prefix, header, data_rows = split_table_content(item.get('content', ''))
    if len(data_rows) < 4 or not header:
        return item
    from rank import slice_document_terms, terms
    header_terms = set(terms(' '.join(header)))
    generic = {'table', 'value', 'total', 'count', 'number', 'score', 'rate', 'rank', 'list',
               'per', 'by', 'each', 'all', 'many', 'much', 'what', 'how', 'show', 'give', 'find',
               'compare', 'versus', 'between', 'row', 'rows', 'column', 'columns', 'country',
               'countries', 'team', 'teams', 'year', 'years', 'medal', 'medals', 'gold', 'silver', 'bronze',
               'official', 'release', 'releases', 'released', 'date', 'dates', 'series', 'latest',
               'newest', 'oldest', 'previous', 'current', 'overall', 'absolute', 'change', 'changes',
               'type', 'types', 'census', 'summer', 'winter', 'olympic', 'olympics', 'edition',
               'version', 'versions', 'note', 'notes', 'announcement', 'announced', 'supported',
               'unsupported', 'storage', 'size', 'range', 'byte', 'bytes'}
    cleaned_query = re.sub(r'\bas of [A-Za-z]+\s+\d{1,2},?\s+\d{4}\b', ' ', query or '', flags=re.I)
    wanted = set(terms(cleaned_query))
    doc_terms = slice_document_terms(cleaned_query, document_context)
    candidates = wanted - header_terms - generic
    if doc_terms and (candidates - doc_terms):
        candidates = candidates - doc_terms
    if not candidates:
        return item
    row_term_sets = [set(terms(row)) for row in data_rows]
    label_term_sets = [set(terms(' '.join(row.split(' | ')[:2]))) for row in data_rows]
    # Ignore terms that appear in most rows (e.g. a shared page label/currency/year).
    selective = {t for t in candidates if 0 < sum(t in row_terms for row_terms in row_term_sets) / len(data_rows) <= 0.6}
    if not selective:
        return item
    # Prefer primary label-column matches when any selective term hits the first 2 cells.
    primary_matched = {
        i for term in selective
        for i, label_terms in enumerate(label_term_sets)
        if term in label_terms
    }
    if primary_matched:
        matching = sorted(primary_matched)
    else:
        matching = [i for i, row_terms in enumerate(row_term_sets) if row_terms & selective]
    if not matching or len(matching) >= len(data_rows):
        return item
    return materialize_table_rows(item, matching)


def parse_merged_slice_id(slice_id):
    if not slice_id or '.m' not in slice_id:
        return None
    parts = slice_id.split('.m')
    if len(parts) < 2 or any(not p or '.' in p for p in parts):
        return None
    return tuple(parts)


def materialize_merged_slice(*items):
    ordered_items = [item for item in items if item]
    if len(ordered_items) < 2:
        return ordered_items[0] if ordered_items else None
    merged_id = '.m'.join(item['slice_id'] for item in ordered_items)
    if len(merged_id) > 190:
        return ordered_items[0]
    content = '\n'.join(
        ordered_items[0]['content'].rstrip() if i == 0 else item['content'].strip()
        for i, item in enumerate(ordered_items)
    )
    return {
        **ordered_items[0],
        'slice_id': merged_id,
        'tokens': max(1, len(content) // 4),
        'content': content,
    }


def merge_neighbor_slice(top_slice, all_slices, max_tokens=520, next_slice=None):
    """Merge a short section slice with its top eligible companion (and any small in-between table) so slice 0 is complete."""
    if not top_slice or top_slice.get('kind') != 'section' or top_slice.get('tokens', 0) >= 160:
        return top_slice
    if '.r' in top_slice.get('slice_id', '') or '.m' in top_slice.get('slice_id', ''):
        return top_slice
    if len(all_slices) < 3:
        return top_slice
    from rank import is_caption_or_header, is_low_value_slice
    total_tokens = sum(s.get('tokens', 0) for s in all_slices) or 1
    ordered = sorted(all_slices, key=lambda s: int(s['slice_id'].split('-')[0]))
    pos = next((i for i, s in enumerate(ordered) if s['slice_id'] == top_slice['slice_id']), None)
    if pos is None:
        return top_slice
    top_head = (top_slice.get('content') or '').splitlines()[0].split(' > ', 1)[0].strip().lower()
    candidates = []
    if next_slice and next_slice.get('slice_id') != top_slice['slice_id']:
        n_pos = next((i for i, s in enumerate(ordered) if s['slice_id'] == next_slice['slice_id']), None)
        if n_pos is not None:
            candidates.append(n_pos)
    for adj in (pos + 1, pos - 1):
        if adj not in candidates:
            candidates.append(adj)
    for neighbor_idx in candidates:
        if not (0 <= neighbor_idx < len(ordered)):
            continue
        neighbor = ordered[neighbor_idx]
        if neighbor.get('kind') != 'section' or neighbor.get('tokens', 0) >= 200:
            continue
        if is_low_value_slice(neighbor) or is_caption_or_header(neighbor):
            continue
        if neighbor.get('title', '').startswith('User post:') and INJECTION.search(neighbor.get('content', '')):
            continue
        n_head = (neighbor.get('content') or '').splitlines()[0].split(' > ', 1)[0].strip().lower()
        if top_head and n_head and top_head != n_head:
            continue
        lo, hi = (pos, neighbor_idx) if pos < neighbor_idx else (neighbor_idx, pos)
        bundle = [ordered[lo]]
        # Include a compact same-heading table sitting directly between two short merged sections.
        for mid_idx in range(lo + 1, hi):
            mid = ordered[mid_idx]
            mid_head = (mid.get('content') or '').splitlines()[0].split(' > ', 1)[0].strip().lower()
            if (mid.get('kind') == 'table' and mid.get('tokens', 0) < 200
                    and not is_low_value_slice(mid)
                    and (not top_head or not mid_head or mid_head == top_head)):
                bundle.append(mid)
        bundle.append(ordered[hi])
        combined = sum(s.get('tokens', 0) for s in bundle)
        ratio_cap = 0.96 if (len(bundle) > 2 and total_tokens <= 300) else 0.6
        if combined <= max_tokens and combined / total_tokens <= ratio_cap:
            return materialize_merged_slice(*bundle)
    return top_slice


def find_document_link(html, base_url, query=''):
    """If an HTML page only lists links to the real document, return the best same-site URL."""
    from urllib.parse import urljoin, urlparse, urldefrag
    from rank import terms
    if not html or not base_url or not HTML_HINT.search(html[:50000]):
        return None
    tree = LexborHTMLParser(html)
    root = tree.css_first('main') or tree.css_first('[role="main"]') or tree.body
    if root is None:
        return None
    # Pages that already hold a real data table are not link-only landing pages.
    for table in root.css('table'):
        if not _has(table, {'table'}) and len(list(_rows(table))) >= 3:
            return None
    total_text = _squash(root.text(separator=' '))
    link_nodes = root.css('a[href]')
    if not link_nodes or not total_text:
        return None
    link_text_len = sum(len(_squash(a.text())) for a in link_nodes)
    prose_len = max(0, len(total_text) - link_text_len)
    link_ratio = link_text_len / max(1, len(total_text))
    if prose_len >= 600 and link_ratio < 0.5:
        return None
    base_parsed = urlparse(base_url)
    base_host = (base_parsed.hostname or '').lower().removeprefix('www.')
    base_norm = urldefrag(base_url)[0].rstrip('/')
    wanted = set(terms(query))
    query_years = set(YEAR.findall(query))
    query_versions = set(re.findall(r'(?<![\d.])\d+\.\d+(?:\.\d+)?(?![\d.])', query))
    best_url, best_score = None, 0.0
    for node in link_nodes:
        raw_href = (node.attributes.get('href') or '').strip()
        if not raw_href or raw_href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
            continue
        resolved = urldefrag(urljoin(base_url, raw_href))[0]
        parsed = urlparse(resolved)
        if parsed.scheme.lower() not in ('http', 'https'):
            continue
        host = (parsed.hostname or '').lower().removeprefix('www.')
        if host != base_host:
            continue
        if resolved.rstrip('/') == base_norm:
            continue
        lower_path = parsed.path.lower()
        if any(lower_path.endswith(ext) for ext in SKIP_LINK_EXTENSIONS):
            continue
        label = _squash(node.text())
        if not label or label.lower() in NAV_LINK_TEXT:
            continue
        combined = f'{label} {resolved}'
        score = 0.0
        if wanted:
            link_terms = set(terms(re.sub(r'[^A-Za-z0-9.]+', ' ', combined)))
            score += 4.0 * len(wanted & link_terms) / len(wanted)
        if DOC_LINK_HINT.search(combined):
            score += 2.0
        if query_years and (query_years & set(YEAR.findall(combined))):
            score += 2.0
        if query_versions and any(v in combined for v in query_versions):
            score += 2.0
        if score > best_score:
            best_score, best_url = score, resolved
    return best_url if best_score > 0 else None
