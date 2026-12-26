import logging
import threading
import time
import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import re
from rank import terms

log = logging.getLogger('agent-search')
MODEL = 'Xenova/ms-marco-MiniLM-L-6-v2'
_model, _lock = None, threading.Lock()


def focus(query, item, budget=1000):
    """Heading plus the part of a slice that best matches the query."""
    content = item['content']
    if item.get('_rerank_only') or len(content) <= budget:
        return content
    lines = [line for line in content.splitlines() if line.strip()]
    is_table = sum(' | ' in line for line in lines) * 2 > len(lines)
    if is_table:
        first = next(i for i, line in enumerate(lines) if ' | ' in line)
        head, units = lines[:first + 1], lines[first + 1:]
    else:
        has_head = len(lines) > 1 and len(lines[0]) <= 200
        head = lines[:1] if has_head else []
        body = '\n'.join(lines[1:] if has_head else lines)
        units = re.split(r'(?<=[.!?;])\s+|\n', body)
    prefix = '\n'.join(head)[:400]
    room = budget - len(prefix)
    units = [u[i:i + room] for u in units for i in range(0, len(u), room)]
    wanted = set(terms(query))
    hits = [wanted & set(terms(u)) for u in units]
    weight = {t: 1 / max(1, sum(t in h for h in hits)) for t in wanted}

    def score(found):
        return sum(weight[t] for t in found)

    if is_table:
        chosen, used = [], 0
        for i in sorted(range(len(units)), key=lambda i: (-score(hits[i]), i)):
            if used + len(units[i]) + 1 <= room:
                chosen.append(i)
                used += len(units[i]) + 1
        picked = [units[i] for i in sorted(chosen)]
    else:
        best, picked = -1, []
        for start in range(len(units)):
            end, used, found = start, 0, set()
            while end < len(units) and used + len(units[end]) <= room:
                used += len(units[end]) + 1
                found |= hits[end]
                end += 1
            if score(found) > best:
                best, picked = score(found), units[start:end]
    return '\n'.join([prefix, *picked]).strip()

class SerialReranker:
    """Serialize model calls, cache URL/query ordering, and cancel queued timeouts."""
    def __init__(self, cache_limit=512):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='local-reranker')
        self.cache = OrderedDict()
        self.cache_limit = cache_limit
        self.lock = threading.Lock()

    @staticmethod
    def _apply(items, ordered_ids):
        by_id = {item['slice_id']: item for item in items}
        result = [by_id[sid] for sid in ordered_ids if sid in by_id]
        seen = {item['slice_id'] for item in result}
        return result + [item for item in items if item['slice_id'] not in seen]

    async def order(self, url, query, items, rerank_fn, timeout=6):
        if len(items) < 2:
            log.info('reranker skipped url=%s reason=too_few_items', url)
            return list(items)
        urls = list(url) if isinstance(url, (list, tuple)) else [url] * len(items)
        keys = [(urls[index], query, item['slice_id']) for index, item in enumerate(items)]
        with self.lock:
            cached = [self.cache.get(key) for key in keys]
            if all(value is not None for value in cached):
                for key in keys: self.cache.move_to_end(key)
                return [item for _, item in sorted(zip(cached, items), key=lambda pair: pair[0])]
        future = self.executor.submit(rerank_fn, query, list(items))
        wrapped = asyncio.wrap_future(future)
        try:
            ordered = await asyncio.wait_for(asyncio.shield(wrapped), timeout=timeout)
        except asyncio.CancelledError:
            cancelled = future.cancel()
            log.info('reranker skipped url=%s reason=caller_cancelled queued_cancelled=%s', url, cancelled)
            wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            raise
        except Exception as error:
            cancelled = future.cancel()
            log.info('reranker skipped url=%s reason=%s queued_cancelled=%s', url, type(error).__name__, cancelled)
            wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            return list(items)
        ordered_ids = [item['slice_id'] for item in ordered]
        positions = {sid: index for index, sid in enumerate(ordered_ids)}
        result = sorted(items, key=lambda item: positions.get(item['slice_id'], len(positions)))
        with self.lock:
            for key in keys:
                self.cache[key] = positions.get(key[2], len(positions))
                self.cache.move_to_end(key)
            while len(self.cache) > self.cache_limit:
                self.cache.popitem(last=False)
        return result


def load():
    global _model
    with _lock:
        if _model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            _model = TextCrossEncoder(MODEL, cache_dir='models_cache')
    return _model


def rerank(query, slices, limit=15, keyword_weight=0.4):
    """Slices must arrive in keyword order. Blend that order with the model's order."""
    head, tail = list(slices[:limit]), list(slices[limit:])
    if len(head) < 2:
        return head + tail
    model = load()
    with _lock:
        scores = list(model.rerank(query, [focus(query, s) for s in head]))
    by_model = sorted(range(len(head)), key=lambda i: -scores[i])
    model_rank = {index: rank for rank, index in enumerate(by_model)}
    order = sorted(range(len(head)), key=lambda i: -(1.0 / (5 + model_rank[i]) + keyword_weight / (5 + i)))
    return [head[i] for i in order] + tail


if __name__ == '__main__':
    good = 'Consolidated balance sheets, May 31, 2023. Inventories | $8,454 | $8,420'
    bad = 'The company designs athletic footwear and sells it in retail stores.'
    question = 'Nike total inventories May 31 2023'
    print('scores:', list(load().rerank(question, [good, bad])))
    start = time.time()
    rerank(question, [{'content': good * 20}] * 30)
    print('30 slices:', round(time.time() - start, 2), 'seconds')
