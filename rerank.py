import logging
import threading
import time

log = logging.getLogger('agent-search')
MODEL = 'Xenova/ms-marco-MiniLM-L-6-v2'
_model, _lock = None, threading.Lock()


def load():
    global _model
    with _lock:
        if _model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            _model = TextCrossEncoder(MODEL, cache_dir='models_cache')
    return _model


def rerank(query, slices, limit=15):
    """Slices must arrive in keyword order. Blend that order with the model's order."""
    head, tail = list(slices[:limit]), list(slices[limit:])
    if len(head) < 2:
        return head + tail
    try:
        model = load()
        with _lock:
            scores = list(model.rerank(query, [s['content'][:2200] for s in head]))
    except Exception as error:
        log.warning('rerank failed: %s', type(error).__name__)
        return head + tail
    by_model = sorted(range(len(head)), key=lambda i: -scores[i])
    model_rank = {index: rank for rank, index in enumerate(by_model)}
    order = sorted(range(len(head)), key=lambda i: -(1 / (5 + model_rank[i]) + 0.7 / (5 + i)))
    return [head[i] for i in order] + tail


if __name__ == '__main__':
    good = 'Consolidated balance sheets, May 31, 2023. Inventories | $8,454 | $8,420'
    bad = 'The company designs athletic footwear and sells it in retail stores.'
    question = 'Nike total inventories May 31 2023'
    print('scores:', list(load().rerank(question, [good, bad])))
    start = time.time()
    rerank(question, [{'content': good * 20}] * 30)
    print('30 slices:', round(time.time() - start, 2), 'seconds')