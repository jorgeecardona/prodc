# GitLab Source Adapter — Design Proposal

> Relates to issue #38 (evidence adapter: GitLab tracker).

## What it does

`GitLabSource` is a **read-only source adapter** that verifies a cited GitLab issue
exists. It satisfies the `SourceAdapter` protocol: given a locator payload it returns
a `SourceResult(ok, detail)` — present or absent — by calling the GitLab REST API.

It does not create issues, post comments, poll for state changes, or write anything.
prodc records structure; it does not orchestrate services.

---

## Config a user writes

```toml
[sources.gl]
kind      = "gitlab"
base_url  = "https://gitlab.com"          # or your self-hosted instance
project   = "mygroup/myproject"            # default project for short locators
token_env = "GITLAB_TOKEN"                 # name of the env var — NOT the token itself
```

Then in a need's YAML:

```yaml
needs:
  - id: N-001
    text: The system shall allow users to reset their password.
    sources:
      - kind: interview
        locator: "gl:#42"          # issue 42 in mygroup/myproject
      - kind: interview
        locator: "gl:other/repo#7" # inline project override — issue 7 in other/repo
```

`prodc status` resolves `gl:#42` through the configured `gl` adapter. If the issue
exists it records `ok=True` with title, author, and `created_at`. If GitLab returns
404, the source becomes BROKEN (dangling provenance). If the token is absent or the
host is unreachable the source is `ok=True, detail="unverified: …"` — not flagged
BROKEN, because we could not check it.

---

## Payload format

| Payload | Resolves against |
|---|---|
| `#123` | The configured `project` |
| `group/project#123` | Inline project override |

The iid must be a positive integer. Any other shape returns `ok=False` immediately
(malformed locator, flagged BROKEN at load time, before any network call).

---

## API call made

```
GET {base_url}/api/v4/projects/{url-encoded project path}/issues/{iid}
Header: PRIVATE-TOKEN: <value of token_env>
```

Fields read from the 200 response: `title`, `author.username`, `created_at`. No
other fields are inspected; the rest of the body is discarded. No writes, no side
effects.

---

## Security model

**Token never in config or committed.** `token_env` is the *name* of the environment
variable, e.g. `"GITLAB_TOKEN"`. The adapter reads `os.environ[token_env]` at
resolve time. The token never appears in `prodc.toml`, in logs, or in any prodc
data structure.

**Graceful degradation.** Failed auth (401/403), missing env var, or unreachable
host all return `ok=True, detail="unverified: …"`. The source is *not* flagged
BROKEN. This is the same treatment the `External` proof adapter uses for an absent
sibling repo — the fact could not be read, so we cannot judge it, and we do not
pretend to. A missing token in CI is not a product gap; it is an infrastructure gap.

**Read-only.** The adapter only ever issues a `GET`. There is no code path that
writes to GitLab.

**No new dependencies.** HTTP is handled by `urllib.request` from the Python
standard library. `pyyaml` remains the only runtime dependency.

---

## Injectable fetcher (testability)

The HTTP call is isolated in a small `_fetcher: (url, token) -> (status, body)`
callable injected on `__init__`. The real fetcher (`_gitlab_fetch`) is the default;
tests pass a stub returning canned JSON. This means:

- The test suite never touches the network.
- The fetcher boundary is the only seam tests need to mock.
- The same pattern extends naturally to GitHub (`X-GitHub-Token`) and Jira
  (`Authorization: Bearer`) — swap the header name and URL template, keep the rest.

---

## Mapping to issue #38

| #38 requirement | Implementation |
|---|---|
| Provider, base URL, token-env-var in config | `[sources.<name>]` with `base_url`, `project`, `token_env` |
| Resolve issue/MR id — confirm exists + reporter + date | `GET …/issues/{iid}`, reads `title`, `author.username`, `created_at` |
| Failed auth / unreachable → "could not read" | Returns `ok=True, detail="unverified: …"` |
| Record resolved timestamp | `created_at` appended to `detail` |
| Secret never in config | `token_env` names the var; value read from env at call time |

---

## Out of scope (deliberate)

- **Reconcile (#36)** — comparing prodc needs against GitLab issues bidirectionally.
  This adapter only checks provenance; it does not ingest or sync labels/milestones.
- **Ingest (#37)** — importing GitLab issues as needs. This adapter is read-only.
- **Write-back** — closing issues, adding labels, posting comments. prodc records
  structure; it does not orchestrate services.
- **MR locators** — `!123` merge request references. The same `_fetcher` shape
  works; the endpoint changes to `.../merge_requests/{iid}`. Left for a follow-up.
- **Pagination / rate limiting** — a source adapter resolves one locator at a time;
  bulk resolution is a CLI concern, not an adapter concern.

---

## Extending to GitHub / Jira

The injectable-fetcher shape makes other trackers a thin wrapper:

```python
# GitHub: same shape, different endpoint and header
GET https://api.github.com/repos/{owner}/{repo}/issues/{number}
Header: Authorization: Bearer <token>

# Jira: same shape
GET https://{host}/rest/api/3/issue/{issueIdOrKey}
Header: Authorization: Bearer <token>
```

Each would be its own `SourceAdapter` class with its own `kind` key (`"github"`,
`"jira"`), but the graceful-degradation logic and the injectable-fetcher contract
are identical. The test harness pattern (inject a fake fetcher, cover 200/404/401/
unreachable) carries over unchanged.
