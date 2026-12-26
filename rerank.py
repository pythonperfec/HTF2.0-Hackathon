import logging
import math
import threading
import time
import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import re
from rank import is_caption_or_header, is_low_value_slice, slice_query, terms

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
        self.score_cache = OrderedDict()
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

    async def score(self, url, query, items, score_fn, timeout=6):
        if len(items) < 2:
            return {}
        urls = list(url) if isinstance(url, (list, tuple)) else [url] * len(items)
        keys = [(urls[index], query, item['slice_id']) for index, item in enumerate(items)]
        with self.lock:
            cached = [self.score_cache.get(key) for key in keys]
            if all(value is not None for value in cached):
                for key in keys: self.score_cache.move_to_end(key)
                return {item['slice_id']: value for item, value in zip(items, cached)}
        future = self.executor.submit(score_fn, query, list(items))
        wrapped = asyncio.wrap_future(future)
        try:
            scores = await asyncio.wait_for(asyncio.shield(wrapped), timeout=timeout)
        except asyncio.CancelledError:
            future.cancel()
            wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            raise
        except Exception as error:
            cancelled = future.cancel()
            log.info('reranker score skipped url=%s reason=%s queued_cancelled=%s', url, type(error).__name__, cancelled)
            wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            return {}
        with self.lock:
            for key in keys:
                if key[2] in scores:
                    self.score_cache[key] = float(scores[key[2]])
                    self.score_cache.move_to_end(key)
            while len(self.score_cache) > self.cache_limit:
                self.score_cache.popitem(last=False)
        return dict(scores)


def load():
    global _model
    with _lock:
        if _model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            _model = TextCrossEncoder(MODEL, cache_dir='models_cache')
    return _model


def score_items(query, slices, limit=15, document_context=''):
    """Return raw cross-encoder scores keyed by slice_id for the top items."""
    head = list(slices[:limit])
    if len(head) < 2:
        return {}
    effective_query = slice_query(query, document_context) if document_context else query
    model = load()
    with _lock:
        scores = list(model.rerank(effective_query, [focus(effective_query, s) for s in head]))
    return {item['slice_id']: float(score) for item, score in zip(head, scores)}


def fuse_scores(pages, model_scores, rank_weight=0.55, model_weight=0.45, temperature=2.0):
    """Combine actual rank_pages scores with sigmoid-squashed MiniLM scores."""
    if not pages or not model_scores:
        return list(pages)
    scored = [p for p in pages if p.get('url') in model_scores]
    if not scored:
        return list(pages)
    rank_values = [float(p.get('rank_score', 0.0)) for p in scored]
    r_min, r_max = min(rank_values), max(rank_values)
    span = max(6.0, r_max - r_min)

    def key(page):
        sid = page.get('url')
        if sid not in model_scores:
            return (1, -float(page.get('rank_score', 0.0)))
        norm_rank = (float(page.get('rank_score', 0.0)) - r_min) / span
        logit = max(-30.0, min(30.0, model_scores[sid] / temperature))
        sig = 1.0 / (1.0 + math.exp(-logit))
        return (0, -(rank_weight * norm_rank + model_weight * sig))

    return sorted(pages, key=key)


def fuse_slice_scores(scored_slices, model_scores, rank_weight=0.55, model_weight=0.45, temperature=2.0):
    """Combine rank_slices() numeric scores with sigmoid-squashed MiniLM scores."""
    if not scored_slices or not model_scores:
        return [item for _, item in scored_slices]
    real_values = [float(val) for val, item in scored_slices if item.get('slice_id') in model_scores and float(val) > -500]
    if not real_values:
        real_values = [float(val) for val, item in scored_slices if item.get('slice_id') in model_scores]
    if not real_values:
        return [item for _, item in scored_slices]
    r_min, r_max = min(real_values), max(real_values)
    span = max(6.0, r_max - r_min)

    def key(pair):
        val, item = pair
        sid = item.get('slice_id')
        low = is_low_value_slice(item) or is_caption_or_header(item) or float(val) <= -500
        if sid not in model_scores:
            return (1 if low else 0, 1, -float(val))
        norm_rank = (float(val) - r_min) / span
        logit = max(-30.0, min(30.0, model_scores[sid] / temperature))
        sig = 1.0 / (1.0 + math.exp(-logit))
        return (1 if low else 0, 0, -(rank_weight * norm_rank + model_weight * sig))

    return [item for _, item in sorted(scored_slices, key=key)]


def rerank(query, slices, limit=15, keyword_weight=0.4, document_context=''):
    """Slices must arrive in keyword order. Blend that order with the model's order."""
    head, tail = list(slices[:limit]), list(slices[limit:])
    if len(head) < 2:
        return head + tail
    effective_query = slice_query(query, document_context) if document_context else query
    model = load()
    with _lock:
        scores = list(model.rerank(effective_query, [focus(effective_query, s) for s in head]))
    by_model = sorted(range(len(head)), key=lambda i: -scores[i])
    model_rank = {index: rank for rank, index in enumerate(by_model)}
    order = sorted(
        range(len(head)),
        key=lambda i: (
            is_low_value_slice(head[i]) or is_caption_or_header(head[i]),
            -(1.0 / (5 + model_rank[i]) + keyword_weight / (5 + i)),
        ),
    )
    return [head[i] for i in order] + tail


if __name__ == '__main__':
    good = 'Consolidated balance sheets, May 31, 2023. Inventories | $8,454 | $8,420'
    bad = 'The company designs athletic footwear and sells it in retail stores.'
    question = 'Nike total inventories May 31 2023'
    print('scores:', list(load().rerank(question, [good, bad])))
    start = time.time()
    rerank(question, [{'content': good * 20}] * 30)
    print('30 slices:', round(time.time() - start, 2), 'seconds')
