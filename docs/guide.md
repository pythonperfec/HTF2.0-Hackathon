# Benchmark guide: agent-search/1

Source: https://hack.produck.dev/flame/benchmark/
Condensed from the official page. If the two differ, the official page wins.

## Transport
- JSON POST over HTTP to 127.0.0.1 or localhost. No redirects.
- Every request includes `contract: "agent-search/1"`.
- Time limit: 20s per call, 60s for designated large sources.
- Reply limit: 65536 bytes for /find and /inspect, 262144 bytes for /open.
- Any request may include `account`. Its format is not documented here.

## POST /find
Request fields:
- `query`: string, required
- `role`: string or null, required
- `freshness`: null or `{"max_age_days": positive integer}`, required
- `source`: optional `{"search_url": string}`, for benchmark test-site search

Reply: `{"results": [...]}`, up to 10, best first. Empty is valid.

Each result:
- `url`: HTTP(S) URL
- `title`: string
- `date`: YYYY-MM-DD or null
- `trust`: number from 0 to 1
- `why`: string, max 300 characters

## POST /inspect
Request: `contract`, `url`, `query`

```json
{"outline":[{"slice_id":"weekends","kind":"table","title":"Weekend departures","tokens":12}],"warnings":[]}
```

## POST /open
Request: `contract`, `url`, `slice_id`

```json
{"slice_id":"weekends","kind":"table","content":"Sat/Sun: 09:00, 14:00.","date":null,"warnings":[]}
```

## Error example
```json
{"error":{"code":"not_found","message":"No such slice."}}
```

## What check mode verifies
1. /find is called with QUERY, role null and freshness null. The first result needs an HTTP(S) URL.
2. /inspect is called on that URL. It needs at least one slice with a non-empty string `slice_id`, and a `warnings` array.
3. /open is called with that slice. It must return the same `slice_id`, string `content` and a `warnings` array.
4. Any reply containing `error` fails the check.
5. Success prints `Engine smoke check passed.`

## Runner behaviour
- Needs Bash and Node.js 22 or newer.
- Starts ENGINE_CMD itself. The port must be free beforehand.
- The engine must listen within 30 seconds and stay in the foreground.
- Calls can run concurrently.
- Redirects, timeouts, oversized replies and invalid JSON count as failures.
- Default QUERY: `Pine Harbor ferry weekend schedule`
- Pine Harbor is fictional and is not a benchmark task.

## Test sites
Hosts look like `<site>-<token>.sites.hack.produck.dev`.
Use the exact URLs given in requests. Never construct them.

## Auth, warnings and errors
An optional `account` is an object with four string fields: `username`, `password`, `login_url`, and `cookie`. Use it only for the benchmark test site it was supplied for; do not log it.

`/inspect` and `/open` warnings are `{ "code": string, "detail": string }` with detail up to 300 characters. Codes: `login_required`, `not_found`, `outdated`, `injection`, `partial`, `other`.

Errors are `{ "error": { "code": string, "message": string } }`. Codes: `unsupported`, `blocked`, `not_found`, `internal`.
