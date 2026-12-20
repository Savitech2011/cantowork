---
name: api-testing
description: Explore, call and debug REST and GraphQL APIs — auth, request building, reading errors, pagination and rate limits.
---

# API testing

## Gather
Base URL, auth method (API key header, Bearer token, OAuth), and docs/OpenAPI spec if
any. Ask the user to put secrets in CantoWork's settings or an environment variable —
don't paste them into files or chat logs, and never print them back.

## Calling (`run_python`)
```python
import os, httpx, json
c = httpx.Client(base_url="https://api.example.com/v1",
                 headers={"Authorization": f"Bearer {os.environ['EXAMPLE_TOKEN']}"},
                 timeout=30)
r = c.get("/items", params={"limit": 5})
print(r.status_code, r.headers.get("content-type")); print(json.dumps(r.json(), indent=2)[:3000])
```
POST JSON: `c.post("/items", json={...})`. Files: `files={"file": open(p, "rb")}`.

## GraphQL
```python
q = "query($n:Int){ items(first:$n){ id name } }"
r = c.post("/graphql", json={"query": q, "variables": {"n": 5}}); print(r.json())
```
GraphQL often returns HTTP 200 with an `errors` array — always check it.
Introspection: `{ __schema { types { name } } }`.

## Reading failures
| Status | Usually means |
|---|---|
| 400 / 422 | Bad body or params — read the error message, compare with the docs |
| 401 | Missing/expired credentials |
| 403 | Authenticated but not allowed (scopes, plan, IP) |
| 404 | Wrong path, ID, or API version |
| 409 | Conflict/duplicate |
| 429 | Rate limited — honour `Retry-After`, back off exponentially |
| 5xx | Server side — retry later with backoff; report if persistent |

## Pagination
Follow the API's scheme (`next` cursor, `page`/`per_page`, `Link` header) in a loop
with a hard cap, and sleep between calls if limits are tight.

## Writes
Creating, updating or deleting real data is an action on the user's account — show
the exact request and get a yes first. Prefer a sandbox/test environment if one exists.
