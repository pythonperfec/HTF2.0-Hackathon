import asyncio
import sys
import server
from rank import rank_slices

url, query, word = sys.argv[1:4]
page = asyncio.run(server.load_page(url))
slices = page['slices']
ranked = rank_slices(slices, query)
print('total slices:', len(slices))
for item in slices:
    if word.lower() in item['content'].lower():
        line = next(x for x in item['content'].split('\n') if word.lower() in x.lower())
        print(ranked.index(item) + 1, item['kind'], item['tokens'], item['title'][:70], '=>', line[:120])