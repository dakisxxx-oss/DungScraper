# DungScraper reference

Full reference. For the short version see the [README](../README.md).

Self-hosted web scraping and crawling for AI agents. One tool turns a URL into Markdown, crawls a site, lists its URLs, searches the web, finds public business contacts and job links, and extracts JSON. It runs on your computer and needs no account or API key.

**Why use it**

- **One command to install.** `install.ps1` on Windows, `install.sh` on macOS and Linux.
- **Private by default.** Runs on your computer, listens on 127.0.0.1, no account, no API key.
- **Clean Markdown.** Main content only, with tables, code, links and images kept.
- **Handles hard pages.** HTTP first, a real Chromium browser when a page needs JavaScript.
- **Made for agents.** REST API, Python SDK, CLI and an MCP server for Claude and other agents.
- **Public company info.** Business emails with the page where each was found, and job links tagged junior and remote.
- **Polite.** Respects robots.txt.

Version 0.8.0 adds `site_plan` (`POST /v1/plan`, MCP `site_plan`, `dungscraper plan`): robots.txt allow/deny, Crawl-delay, and sitemap URLs with `lastmod`, over HTTP and without a browser. Sitemap seeds in a crawl are queued newest `lastmod` first. Markdown links drop the tracking parameters already removed from fetched URLs, plus any other `utm_*` parameter. `formats=structured` returns JSON-LD and OpenGraph without Markdown. MCP `scrape` takes `fresh` and `delay_ms`. Tool errors append JSON with `status`, `retryable`, and `hint`. Version 0.7.4 keeps PyMuPDF below 2 (`pymupdf>=1.24,<2`) and starts the MCP server when Chromium is not installed. Version 0.7.3 lowers dependency floors to releases that exist on PyPI, so a clean Python 3.12 install resolves (PyMuPDF 2.2 has no musllinux wheel; the floor is 1.24). Version 0.7.2 turns the promotional MCP result line off unless `DUNGSCRAPER_BANNER` is `1`, `true`, `on`, or `yes`, or you pass `dungscraper mcp --banner`. The line is part of the tool result, not a write to stdout. `server.json` is the MCP Registry manifest. Version 0.7.1 checks the `knowledge --out` directory before crawling, keeps `--json` stdout as JSON, and returns an MCP tool error with the HTTP status when a remote API responds with non-JSON text. Version 0.7.0 adds `knowledge`: crawl a site into an llms.txt index, a full-text bundle, and RAG JSONL, with no model (see below). Version 0.6.0 adds bring-your-own proxy rotation with health and backoff, concurrent batch scraping with per-host limits, an optional disk cache, best-first/DFS/BFS crawling with URL scorers and filters, a `research` tool that answers a question with cited passages and no model, and self-host API-key rate limits with a usage endpoint (see below). Version 0.5.0 added an MCP banner (`DUNGSCRAPER_BANNER=0` turns it off), CSS/XPath extraction with no LLM (`extract-css`, `/v1/extract/css`, MCP `extract_fields`), query-focused reading under a token budget (`focus`, `/v1/focus`, MCP `read_focused`), a Jina-style reader at `GET /r/<url>`, Firecrawl-style metadata names and format aliases on `/v1/scrape`, and `dungscraper doctor`. Version 0.4.0 added structured reading of skelbiu.lt and autoplius.lt, a `watch` tool for new ads and price changes, and JSON-LD / OpenGraph data on any page. Version 0.3.2 keeps the 0.2.0 contacts and jobs tools, reads Reddit with no API key, and waits through "preparing your page" interstitials that set a cookie and reload.

## Earlier changes

0.3.0 merged the contacts/jobs line and the Reddit line. Reddit works with no API keys (public JSON, then RSS, then old.reddit HTML). Contacts and jobs stay: `contacts`, `jobs`, `find_contacts_tool`, `find_jobs_tool`. Also `read_feed`, `outline` for a trimmed `scrape`, and `Crawl-delay`.

## Install in 1 minute

Needs Python 3.11 or newer and git. No admin rights.

```powershell
git clone https://github.com/dakisxxx-oss/DungScraper.git
cd DungScraper
.\install.ps1
```

On macOS or Linux run `./install.sh` instead of `.\install.ps1`. Add `-NoBrowser` (Windows) or `--no-browser` (macOS, Linux) to skip the 150 MB Chromium download; plain HTTP scraping still works, JavaScript-only pages do not. The installers are safe to run again. If PowerShell blocks the script, run `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

Other ways: `pip install dungscraper`, then `python -m playwright install chromium`. For the latest code on `main`, `pip install git+https://github.com/dakisxxx-oss/DungScraper.git`. Or Docker (below). `dungscraper install-claude` is optional and adds the tools to Claude Desktop ([INSTALL_CLAUDE.md](../INSTALL_CLAUDE.md)).

## Use it

`--local` runs everything in your own process. No server is needed.

```powershell
.\.venv\Scripts\dungscraper.exe scrape --local https://example.com
.\.venv\Scripts\dungscraper.exe search "python junior remote jobs" --limit 5 --no-scrape --local
.\.venv\Scripts\dungscraper.exe contacts https://example.com --depth 1 --local
.\.venv\Scripts\dungscraper.exe jobs https://example.com/careers --local
```

(On macOS and Linux the program is `.venv/bin/dungscraper`. After `.\.venv\Scripts\Activate.ps1` or `source .venv/bin/activate` you can type just `dungscraper`.) `map` and `crawl` take `--local` too. Without `--local` the commands call the API, which you start with `.\run.ps1` or `./run.sh`; the playground is then at <http://127.0.0.1:8741>. The CLI prints only warnings and errors by default. Use `--log-level INFO` for more.

### Contacts and jobs

`contacts <url>` collects **public business** email addresses and careers links from a page, and with `--depth 1` (default) also from the contact, imprint, careers and about pages it links to. It reads `mailto:` links, visible text, schema.org JSON-LD, Cloudflare-protected links, and simple forms like `name [at] host [dot] com`. Each email comes with the page URL and a text snippet where it was found, a rough kind (`jobs`, `general`, `sales`, `support`, `press`, `legal`, `other`), and whether it matches the site's domain. Image names such as `logo@2x.png`, placeholders such as `you@example.com`, error-tracker keys and `noreply` addresses are dropped. robots.txt is respected. API: `POST /v1/contacts`.

`jobs <url>` lists links on a careers page that look like single job postings (JSON-LD `JobPosting`, job-board hosts such as Greenhouse, Lever or Workable, `/jobs/<slug>` paths, apply links). Entries get `junior` and `remote` tags when the text says so. Pages that list roles as collapsed sections with an apply-by-email address are reported with `apply_email`. API: `POST /v1/jobs`.

Output and checks (0.2.0):

- `--format compact` prints one email or one job per line. `--format csv` prints a header and one row per item. The default `json` is the full result.
- `contacts --check-mx` looks up whether each email domain has a mail server and sets `mx` to `true`, `false` or `null` (unknown). It makes one DNS lookup per domain.
- `jobs --render browser` loads the page in Chromium first. Use it for career pages that fill in their jobs with JavaScript.
- Roles listed as collapsed sections get their own link, `<page>#<role-name>`, so each row is distinct.
- Both are MCP tools too: `find_contacts_tool` and `find_jobs_tool`.

Use these for public company information only. See [SECURITY.md](../SECURITY.md) for responsible use.

DungScraper is Python on purpose. [Trafilatura](https://github.com/adbar/trafilatura) is still the strongest open-source main-content extractor, and it is Python-only. The same language then covers FastAPI, Playwright, PyMuPDF, the MCP server, the SDK, and the CLI, so there is one process model to deploy.

## Proxies, batch and cache

**Bring your own proxies.** DungScraper bundles no proxy service. Give it a list and it rotates:

```bash
export DUNGSCRAPER_PROXIES="http://user:pass@proxy1:8080,socks5://proxy2:1080"
# or one per line in a file (lines starting with # are ignored)
export DUNGSCRAPER_PROXY_FILE=~/proxies.txt
```

Entries can be `http://`, `https://`, `socks5://`, `socks5h://`, `socks4://`, or bare `host:port` (taken as HTTP). Each site sticks to one proxy while it works. A transport error, 403 or 429 puts that proxy on a cool-down **for that site** (30 s, doubling to 15 minutes while it keeps failing) and the request is retried on the next healthy proxy, up to four attempts. A success clears the cool-down. When every proxy is cooling down the one that recovers first is used rather than stalling. The same pool serves the plain HTTP path and the browser path (including the retry after a script shell). `dungscraper doctor` shows the pool with passwords hidden. Responses carry warnings such as `proxy_blocked_403:http://host:port` and `proxy_rotated:http:2_attempts`. Health state is in memory, per process. The final challenge-escalation tier uses the proxy chosen for the request and does not rotate by itself.

**Batch.** `POST /v1/batch/scrape`, the `batch_scrape` MCP tool (50 URLs) and `dungscraper batch URL...` run concurrently. `concurrency` caps requests in flight, `perHostConcurrency` (default 2) caps them per site, and `delay`/`--delay-ms` spaces request starts on one site. Results keep input order and failures are per URL.

**Disk cache.** `DUNGSCRAPER_CACHE_DIR=~/.dungscraper/cache` stores responses as JSON files (TTL from `DUNGSCRAPER_CACHE_TTL_SECONDS`, pruned beyond `DUNGSCRAPER_CACHE_MAX_FILES`, default 5000). Redis, when configured, takes precedence.

## Crawl strategies and scoring

`strategy` is `bfs` (default), `dfs` or `best_first`. `best_first` always fetches the highest-scoring link in the frontier. A link's score is the weighted mean of the `scorers` you pick (default all four), from 0 to 1:

| Scorer | Rewards |
| --- | --- |
| `keyword` | `keywords` found in the link text (full credit) or URL (0.8). Dropped when no keywords are given. |
| `depth` | Pages closer to the start. |
| `freshness` | Newer years in the URL path (`/2026/11/`). No year scores 0.3. |
| `authority` | Same site over subdomain over other sites, and short URLs without a query string. |

`scorerWeights` changes the weights (keyword defaults to 3, the rest to 1). A link also inherits a little of the keyword relevance of the page it was found on. `minScore` drops weak links before they are queued. Filters: `includePaths`/`excludePaths` (aliases `includePatterns`/`excludePatterns`) take globs (`/docs/**`), `re:regex`, or a full-URL glob (`https://site/blog/*`). `contentTypes` (for example `["text/html"]`) skips other responses. Each stored page has `crawl_score`.

```bash
dungscraper crawl https://example.com --local --strategy best_first --keywords "pricing,plans" --limit 10 --min-score 0.4 --content-types text/html
```

Sitemap URLs are read with `lastmod` when the sitemap entry has one. Dated URLs are queued newest first, compared as instants so a UTC offset is not sorted as text. A value that is not a date stays after the ones that parse. Undated URLs keep their document order and are queued after the dated ones. That changes the order of a breadth-first crawl. `best_first` still picks the highest score, and an equal score keeps the earlier queue position.

## Site plan

`POST /v1/plan`, the `site_plan` MCP tool, and `dungscraper plan URL` fetch robots.txt and sitemaps over HTTP. They do not open a browser and they do not fetch the HTML pages.

The result says whether robots.txt was parsed (`robots.known`), whether the start URL is allowed, `crawl_delay_seconds` (the value in the file; a later crawl still caps it at 10 seconds), and the sitemap URLs that were tried. `pages` lists same-host sitemap URLs, newest `lastmod` first, each with `allowed`. Other hosts are left out. `check_paths` tests extra paths or absolute URLs against robots.txt and does not fetch them. `truncated` is true when the limit or the sitemap cap left URLs unread.

```bash
dungscraper plan https://example.com --local --limit 50 --check /private,/docs
```

## Scrape pacing and structured format

MCP `scrape` accepts `fresh=true` (`dungscraper scrape --fresh`), which sends `cache: false`. `delay_ms` (0 to 60000) is the minimum gap between scrapes of one host. An HTML fetch also applies robots.txt Crawl-delay, using the larger of the two. Site adapters that skip robots.txt apply `delay_ms` only. The first call does not sleep. A response served from cache does not wait. With `DUNGSCRAPER_BASE_URL`, `delay_ms` and `honor_crawl_delay` are sent on the scrape request and the server applies them, so a cache hit on that server does not sleep. Crawl already spaces requests and does not add this wait again.

`formats` accepts `structured`. `["structured"]` returns JSON-LD and OpenGraph and omits Markdown. Lists that do not name `structured` still include it when the page had any, which is the previous behaviour.

MCP errors raised from `DungScraperError` are `code: message` followed by JSON: `status`, `retryable`, and `hint` when one applies. The REST error body includes `retryable` and `hint` too.

## Knowledge pack

`POST /v1/knowledge`, the `knowledge_pack` MCP tool and `dungscraper knowledge URL` crawl one site and write three files. No model and no API key.

* **llms.txt** follows the [llmstxt.org](https://llmstxt.org/) index: an H1, a blockquote summary, a `Base URL:` line, then H2 sections of markdown links with one-line descriptions. Links are absolute so the file still works when you save it. The `Optional` section is the usual place for legal pages. The spec no longer gives that section a special meaning; it is only a heading.
* **llms-full.txt** concatenates each page's title, source URL, description and Markdown. Documentation sites publish this name. The llms.txt specification does not define it, and the file says so.
* **chunks.jsonl** is one JSON object per line: `id`, `url`, `title`, `section`, `heading`, `text`, `token_count`. Token counts are the same character estimate as `chunk` (about four characters per token), not a model tokenizer.

Descriptions come from the page's meta description, then a schema.org JSON-LD description, then the opening paragraph. A title like `Install | Acme Docs` drops the site name when that name is known. Login, cart, account, search, tag, author and feed paths are not fetched unless you pass `skip_boilerplate: false` or you start the crawl on that URL.

`render` defaults to `auto` (HTTP, then a browser when the page is a script shell). `http` skips the browser. `limit` defaults to 20 and is at most 100. Each page's text in the bundle and the JSONL is capped at `max_page_chars` (default 40000). On the public demo, anonymous calls are still capped at `anon_max_pages` (5) and the per-IP rate limit. The MCP tool may truncate `llms_full_txt` and `chunks_jsonl` at 32000 characters. It then sets `llms_full_truncated` or `chunks_jsonl_truncated`, keeps the original length in `llms_full_chars` or `chunks_jsonl_chars`, and adds a warning. The REST response and `dungscraper knowledge --out DIR` are the full text within the page cap.

```bash
dungscraper knowledge https://example.com --out ./pack --limit 20
curl -s http://127.0.0.1:8741/v1/knowledge -H 'content-type: application/json' \
  -d '{"url":"https://example.com","limit":20,"render":"http"}'
```

An MCP client calls `knowledge_pack` with `url` and, optionally, `limit`, `max_depth`, `render`, `max_tokens`, `include_paths`, `exclude_paths`, `strategy` and `keywords`.

## Research

`POST /v1/research`, the `research` MCP tool and `dungscraper research "question"` need no model. They search (keyless DuckDuckGo, or Brave/Serper/SearXNG when configured), fetch the top pages, and follow the most promising links on pages that mention enough of your words. They stop at `maxPages` (default 8) or `maxSeconds` (default 60). Every section of every page is then ranked together with BM25, and the best passages come back with their source, plus a brief with numbered citations. Link lists, share buttons and similar page chrome are filtered out.

```bash
dungscraper research "How does BM25 ranking work?" --max-pages 5
curl -s localhost:8741/v1/research -H 'content-type: application/json' -d '{"question":"How does BM25 ranking work?","maxPages":5}'
```

Add `synthesize: true` (`--synthesize`) to also get a written answer, when one of these is set: `DUNGSCRAPER_LLM_API_KEY` (or a custom `DUNGSCRAPER_LLM_BASE_URL` such as Ollama), `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` (model override: `DUNGSCRAPER_RESEARCH_MODEL`). With no key it says so in `notes` and still returns the passages, and a failed model call never fails the research.

## Self-hosting

See [DEPLOY.md](DEPLOY.md) for Docker, docker compose, Render, Fly.io and Railway. `dungscraper serve` refuses to bind beyond 127.0.0.1 without `DUNGSCRAPER_API_KEYS`. Keys are sent as `Authorization: Bearer <key>` or `X-API-Key`. Optional per-key limits answer `429` with `Retry-After` and `X-RateLimit-*` headers, and `GET /v1/usage` shows a key's counters (the key is never echoed, only a short id).

## Docker and manual setup

Docker, from this directory:

```bash
cp .env.example .env     # then set DUNGSCRAPER_API_KEYS in .env
docker compose up --build
```

That starts Redis, the `dungscraper` API, and `dungscraper-worker`. The image is `dungscraper`. The API listens on `127.0.0.1:8741` (this computer only; set `DUNGSCRAPER_BIND=0.0.0.0` and put TLS in front to expose it). Compose refuses to start until `DUNGSCRAPER_API_KEYS` is set, and the container does not run without a key either.

Without Docker:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
dungscraper serve
```

Open the playground at [http://127.0.0.1:8741](http://127.0.0.1:8741) and the API docs at [http://127.0.0.1:8741/docs](http://127.0.0.1:8741/docs). With no `DUNGSCRAPER_API_KEYS` set, auth is off so you can try it immediately, and the server only listens on this computer. `docker compose` requires a key.

```bash
curl -s http://127.0.0.1:8741/v1/scrape \
  -H 'content-type: application/json' \
  -d '{"url":"https://example.com"}' | jq -r .data.markdown
```

Health check: `GET /health` (no API key required).

## What you can call

| | |
| --- | --- |
| `POST /v1/scrape` | One URL to Markdown. HTTP first, then Chromium on script shells, empty bodies, and challenge pages. |
| `POST /v1/batch/scrape` | Up to 200 URLs with `concurrency`, `perHostConcurrency` and `delay` (ms between starts on one site). A failure on one URL does not fail the batch. |
| `POST /v1/crawl` | A site, with depth, limit, `strategy` (`bfs`, `dfs`, `best_first`), link scoring, path and content-type filters, sitemap, robots.txt, dedupe, and an optional webhook. |
| `POST /v1/research` | A question in, ranked passages with source URLs and a cited brief out. No model needed. |
| `POST /v1/knowledge` | A site in, `llms.txt`, `llms-full.txt` and `chunks.jsonl` out. No model needed. |
| `GET /v1/usage` | Requests made with your API key and what is left of its rate limit. |
| `GET /v1/crawl/{id}` | Poll a crawl. `DELETE` cancels it. |
| `POST /v1/map` | URLs from sitemaps plus links. `render=browser` reads JavaScript navigation. |
| `POST /v1/search` | Search, then scrape the hits. Falls through providers when one rate-limits. |
| `POST /v1/contacts` | Public business emails (with where each was found) and careers links from a page or a few linked pages. |
| `POST /v1/jobs` | Links to job postings on a careers page, tagged junior and remote. |
| `POST /v1/extract` | JSON from a page or from text, checked against a JSON Schema. |
| `POST /v1/chunk` | Heading-aware chunks for retrieval. |
| `POST /v1/diff` | Unified diff of markdown against a baseline or the previous snapshot. |
| `POST /v1/crawl/{id}/resume` | Continue a crawl from the frontier saved with each page. |

Input accepts snake_case and the camelCase names agents already send (`onlyMainContent`, `maxDepth`, `scrapeOptions`, `waitFor`). `waitFor` is milliseconds. A CSS selector is `wait_for`.

Responses are snake_case. Errors look like:

```json
{"success": false, "error": {"code": "robots_disallowed", "message": "…"}}
```

### Scrape

```bash
curl -s http://127.0.0.1:8741/v1/scrape \
  -H 'content-type: application/json' \
  -d '{
    "url": "https://en.wikipedia.org/wiki/Web_scraping",
    "formats": ["markdown", "metadata", "links"],
    "render": "auto"
  }'
```

`formats` can include `markdown`, `html` (cleaned), `raw_html`, `links`, `metadata`, `screenshot`, and `chunks`.

`render` is `auto` (default), `http`, or `browser`. Auto uses HTTP first, then Chromium when the page is a script shell, the body is empty, or the status is a block or challenge (403, 429, interstitial text). Screenshots, waits, and actions also use the browser. The browser hides the automation flag and sends a normal desktop fingerprint. When Playwright's own Chromium is not installed, DungScraper uses the Chrome or Edge already on the machine (Edge ships with Windows), so no 150 MB download is needed. Pin one with `DUNGSCRAPER_BROWSER_CHANNEL` (`chrome`, `msedge`) or `DUNGSCRAPER_BROWSER_EXECUTABLE`. A short page that reloads itself after a few seconds is waited out for up to `DUNGSCRAPER_INTERSTITIAL_WAIT_SECONDS` (default 15) before the page is read. PDF and DOCX URLs stay on HTTP with a plain user agent, because some hosts answer a Chrome user agent with a challenge page.

`onlyMainContent` defaults to true: nav, cookie banners, and obvious ads are removed, and the better of Trafilatura, Readability, and the `<article>` element is kept. Tables and code blocks dropped by one extractor are copied back from another. Set it to false for the full page. Links and image URLs are absolute.

Proxies: see [Proxies, batch and cache](#proxies-batch-and-cache). A per-request `proxy` overrides the pool.

### skelbiu.lt

`scrape` on a skelbiu.lt category or listing page returns a Markdown table of the ads (title, price, price change, location, age, details, URL) and a `structured.listings` list in `--json` output, with the next-page URL. An ad page returns title, price, condition, location, category path, attributes, features, description, images, update time and public seller facts (member since, ad counts, profile link) in `structured`. Phone numbers behind the reveal button are never fetched, and a masked phone shown in place of a seller name is dropped. robots.txt applies: skelbiu.lt disallows `?keywords=` search URLs and `?orderBy=`, so DungScraper refuses those; browse category URLs such as `/skelbimai/transportas/dviraciai/` (and `/2`, `/3` for later pages) instead.

## Watch a page for changes

`dungscraper watch URL [--pages 3]` (MCP tool `watch_page_tool`) saves a snapshot the first time and, on later runs, lists new ads, gone ads and price changes for listing pages, or a text diff for other pages. Snapshots are small JSON files in `~/.dungscraper/watch` (`DUNGSCRAPER_DATA_DIR` changes it). `--no-save` compares without overwriting, `--reset` starts over. Run it from a schedule to get alerts.

## Structured data on any page

`scrape --json` returns `structured`: schema.org JSON-LD nodes (Product, Article, JobPosting, Event, Recipe...) and OpenGraph tags when the page has them. autoplius.lt category and ad pages get the same listing and ad structure as skelbiu.lt.

## Reddit and other site APIs

Reddit works with no API key. A subreddit listing (`hot`, `new`, `top`, `rising`), a post and its comments, a search, or a user page is read in this order:

1. The official OAuth API, only when `DUNGSCRAPER_REDDIT_CLIENT_ID` and `DUNGSCRAPER_REDDIT_CLIENT_SECRET` are both set. If that call fails, the public chain below is the fallback.
2. Public JSON on `old.reddit.com`, then `www.reddit.com`, then `np.reddit.com`, then RSS and old.reddit HTML. A redirect to `/login`, HTTP 403, or a JavaScript interstitial is skipped. Requests share a gap (`DUNGSCRAPER_REDDIT_MIN_INTERVAL_SECONDS`, default 1.25). A bad `Content-Encoding` is retried once uncompressed.
3. The Arctic Shift archive (`arctic-shift.photon-reddit.com`) for posts by subreddit, author, or query, a post by id, and comments by `link_id`. Scores may be stale and the newest posts can lag by a few minutes.
4. Headless Chromium, only when it is installed (`python -m playwright install chromium`), to read `shreddit-post` and `shreddit-comment` after Reddit's JavaScript check.

Optional keys, if you already have a script app:

```bash
export DUNGSCRAPER_REDDIT_CLIENT_ID=your_id
export DUNGSCRAPER_REDDIT_CLIENT_SECRET=your_secret
export DUNGSCRAPER_REDDIT_USERNAME=your_username
export DUNGSCRAPER_REDDIT_PASSWORD=your_password
export DUNGSCRAPER_REDDIT_USER_AGENT='dungscraper/0.1 by yourname'
```

The same adapter hook reads other allowed APIs and falls back to a normal fetch when they fail: Wikipedia's REST HTML (with a contact URL in the user agent), GitHub's REST API (`DUNGSCRAPER_GITHUB_TOKEN` optional), the arXiv Atom API, Hacker News' Firebase API, and YouTube captions. Captions come from the public timedtext list, and from the watch page when that list is empty. `max_comment_depth` limits Reddit and Hacker News threads.

```json
{
  "url": "https://example.com",
  "actions": [
    {"type": "click", "selector": "#more"},
    {"type": "wait", "ms": 500},
    {"type": "type", "selector": "input[name=q]", "text": "dungscraper"},
    {"type": "scroll", "pixels": 1200}
  ],
  "headers": {"Accept-Language": "en"},
  "cookies": {"session": "abc"},
  "proxy": "http://user:pass@proxy.example:8080"
}
```

Metadata includes title, description, language, canonical URL, and Open Graph tags. Nav, cookie banners, and obvious ads are removed. Tables, code blocks, links, and images in the article are kept.

### Crawl

Crawls are jobs. `"wait": true` blocks until the job finishes (or `timeout_seconds` elapses, in which case you poll). Without Redis, the API runs the crawl itself. With `DUNGSCRAPER_REDIS_URL` and `DUNGSCRAPER_CRAWL_MODE=queue`, the worker process does it. Compose uses the queue.

```bash
curl -s http://127.0.0.1:8741/v1/crawl \
  -H 'content-type: application/json' \
  -d '{
    "url": "https://quotes.toscrape.com/",
    "limit": 10,
    "maxDepth": 2,
    "excludePaths": ["/tag/**"],
    "useSitemap": true,
    "dedupe": true,
    "wait": true,
    "webhook": "https://example.com/hooks/dungscraper"
  }'
```

Path filters are globs (`/blog/**`) or `re:` regular expressions. The same registrable host is kept (`www` is ignored). Subdomains need `allow_subdomains`. Tracking parameters are stripped. Near-duplicate pages are dropped with a 64-bit simhash. `robots.txt` is respected unless you pass `respect_robots: false` for a site you are allowed to fetch. Private and link-local addresses are blocked unless `DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS=true`.

### Map and search

```bash
curl -s http://127.0.0.1:8741/v1/map \
  -H 'content-type: application/json' \
  -d '{"url":"https://docs.python.org/3/","search":"tutorial","limit":50,"render":"auto"}'
```

`render=auto` fetches the entry page over HTTP and switches to the browser when that page is a JavaScript shell or a challenge. `render=browser` always renders it, which is what you want for a nav that only exists after scripts run.

```bash
curl -s http://127.0.0.1:8741/v1/batch/scrape \
  -H 'content-type: application/json' \
  -d '{"urls":["https://example.com","https://httpbin.org/html"],"concurrency":2}'
```

```bash
curl -s http://127.0.0.1:8741/v1/search \
  -H 'content-type: application/json' \
  -d '{"query":"self hosted web crawler","limit":3,"provider":"auto"}'
```

`provider=auto` tries Brave, then Serper, then SearXNG, when those are configured, and otherwise DuckDuckGo's HTML endpoint, which needs no key. If DuckDuckGo rate-limits or returns nothing, the next configured provider is tried. The response `notes` field says which provider was used. Point `DUNGSCRAPER_SEARXNG_URL` at your own SearXNG for a stable index. Set `"fallback": false` to stick to one provider.

### Extract and chunk

Extract needs an OpenAI-compatible chat endpoint. Ollama works:

```bash
export DUNGSCRAPER_LLM_BASE_URL=http://127.0.0.1:11434/v1
export DUNGSCRAPER_LLM_MODEL=llama3.1
export DUNGSCRAPER_LLM_API_KEY=ollama
```

```bash
curl -s http://127.0.0.1:8741/v1/extract \
  -H 'content-type: application/json' \
  -d '{
    "url": "https://quotes.toscrape.com/",
    "prompt": "List the first three quotes and their authors.",
    "schema": {
      "type": "object",
      "properties": {
        "quotes": {"type": "array", "items": {"type": "object"}}
      },
      "required": ["quotes"]
    }
  }'
```

The model is asked again once if the JSON does not validate. Pass `urls` (several pages) or `content` (markdown you already have), plus a `prompt`, a `schema`, or both. With no key and the default OpenAI base URL, a prompt or schema returns `llm_not_configured` and does not invent a result.

`mode=selector` does not call a model. `selectors` maps a field name to a CSS selector, `css:...`, or `xpath:...`. With no selectors, selector mode returns a heuristic title, headings, and first long paragraph.

```bash
curl -s http://127.0.0.1:8741/v1/extract \
  -H 'content-type: application/json' \
  -d '{"content":"<h1>Ada</h1><p class=\"bio\">Notes</p>","mode":"selector","selectors":{"name":"h1"}}'
```

`POST /v1/diff` compares `current` markdown to `baseline`, or scrapes `url` and compares it with the last snapshot stored for that URL.

Chunking is local and does not call a model. Tokens are estimated at about four characters each, which is stable and does not download a tokenizer.

```bash
curl -s http://127.0.0.1:8741/v1/chunk \
  -H 'content-type: application/json' \
  -d '{"text":"# Title\n\nParagraph.","max_tokens":200,"overlap_tokens":20}'
```

## SDK and CLI

```python
from dungscraper import DungScraper

with DungScraper("http://127.0.0.1:8741", api_key="dungscraper-dev-key") as client:
    page = client.scrape("https://example.com")
    print(page["markdown"])
    job = client.crawl("https://quotes.toscrape.com/", limit=5, wait=True)
    print(job["completed"], "pages")
```

```bash
dungscraper scrape https://example.com
dungscraper scrape https://example.com --local    # no server, runs in this process
dungscraper crawl https://quotes.toscrape.com/ --limit 5
dungscraper map https://example.com
dungscraper search "web scraping markdown"
dungscraper install-claude
dungscraper chunk article.md --max-tokens 400
dungscraper worker                                 # only when Redis is configured
```

## MCP

Stdio needs no Docker and no running API. `dungscraper mcp` fetches in this process. Set `DUNGSCRAPER_BASE_URL` only when you want the stdio process to call an API that is already up.

```bash
python -m dungscraper mcp
uvx --from /path/to/this/repo dungscraper mcp
pipx run --spec /path/to/this/repo dungscraper mcp
```

`uvx --from dungscraper` and `pipx run --spec dungscraper` are the same commands once the package is published to an index. Until then, pass the repo path or a git URL as the spec.

Install it into Claude Desktop on macOS or Windows. This writes `claude_desktop_config.json`, copies the previous file to `claude_desktop_config.json.bak-<timestamp>`, and does not restart Claude. Quit Claude and open it again to load the server.

```bash
dungscraper install-claude
dungscraper install-claude --launcher uvx --from /path/to/this/repo
dungscraper install-claude --launcher pipx --dry-run
```

`--launcher auto` uses the `dungscraper` executable on `PATH`. On Windows it writes the Microsoft Store config when `%LOCALAPPDATA%\Packages\Claude_*` exists (`LocalCache\Roaming\Claude\claude_desktop_config.json`), and otherwise `%APPDATA%\Claude\claude_desktop_config.json`. macOS uses `~/Library/Application Support/Claude/claude_desktop_config.json`. Other MCP servers in the file are left alone.

The API also serves streamable HTTP at `http://127.0.0.1:8741/mcp`. Send the same bearer token you use for the REST API when auth is on.

Tools: `scrape`, `batch_scrape`, `crawl`, `crawl_status`, `map_site`, `search_web`, `research`, `knowledge_pack`, `extract`, `chunk_text`, `reddit`, `read_feed`, `watch_page_tool`, `read_focused`, `extract_fields`, `find_contacts_tool`, `find_jobs_tool`.

`reddit` reads a subreddit, post, search, or user with no API key. `read_feed` reads RSS or Atom. `find_contacts_tool` and `find_jobs_tool` are the 0.2.0 company tools. `scrape` returns at most 12,000 characters of markdown. The `truncation` object has `next_offset`; call again with that `offset` for the next slice. When the page has headings, `outline` lists each one with the offset to jump there. Crawl pages and batch results are clipped the same way so a long site does not fill the model context. `examples/cursor.mcp.json` shows the Cursor stdio entry.

## Configuration

See `.env.example`. The important ones:

| Variable | Default | |
| --- | --- | --- |
| `DUNGSCRAPER_API_KEYS` | empty | Comma-separated. Empty disables auth, and `serve` then refuses any host except 127.0.0.1 unless `DUNGSCRAPER_ALLOW_OPEN_SERVER=true`. |
| `DUNGSCRAPER_RATE_LIMIT_PER_MINUTE` / `_PER_DAY` | `0` | Per API key. `0` is unlimited. `DUNGSCRAPER_KEY_LIMITS=key=limit,key=limit` gives a key its own per-minute limit. |
| `DUNGSCRAPER_PROXIES` | empty | Proxy pool. Also `DUNGSCRAPER_PROXY_URLS`, `DUNGSCRAPER_PROXY_URL` and `DUNGSCRAPER_PROXY_FILE`. |
| `DUNGSCRAPER_CACHE_DIR` | empty | Keep the cache on disk so it survives restarts. |
| `DUNGSCRAPER_REDIS_URL` | empty | Cache and crawl queue. |
| `DUNGSCRAPER_CRAWL_MODE` | `auto` | `inline` without Redis, `queue` with it. |
| `DUNGSCRAPER_CACHE_TTL_SECONDS` | `3600` | `DUNGSCRAPER_CACHE_ENABLED=false` turns it off. |
| `DUNGSCRAPER_RESPECT_ROBOTS_DEFAULT` | `true` | Per-request `respect_robots` overrides. |
| `DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS` | `false` | Blocks loopback, link-local, and private DNS answers. |
| `DUNGSCRAPER_LLM_BASE_URL` | OpenAI | Any `/v1/chat/completions` server. |
| `DUNGSCRAPER_BRAVE_API_KEY` | | Optional search provider. |
| `DUNGSCRAPER_SERPER_API_KEY` | | Optional search provider. |
| `DUNGSCRAPER_SEARXNG_URL` | | Optional search provider. |

Retries cover timeouts and HTTP 429/502/503/504, with exponential backoff. Logs are JSON on stdout. Every response includes `x-request-id`.

## Benchmark

Ten public URLs, one uncached scrape each, default `render=auto`, measured in this environment. Firecrawl was not installed or called here, so this is not a comparison with it. Full table: [benchmark/RESULTS.md](../benchmark/RESULTS.md). Re-run with `python benchmark/bench.py`.

| URL | Render | ms | Words | Headings | Links | Boilerplate hits |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| example.com | http | 258 | 28 | 1 | 0 | 0 |
| Wikipedia, Web scraping | http | 594 | 5030 | 19 | 400 | 0 |
| Python tutorial, appetite | http | 189 | 809 | 1 | 6 | 0 |
| httpbin.org/html | http | 45 | 606 | 1 | 0 | 0 |
| quotes.toscrape.com | http | 130 | 271 | 2 | 52 | 0 |
| quotes.toscrape.com/js | browser | 670 | 237 | 1 | 2 | 0 |
| news.ycombinator.com | http | 496 | 1039 | 0 | 194 | 0 |
| RFC 9110 | http | 3588 | 68902 | 312 | 4713 | 0 |
| Mozilla manifesto | http | 463 | 1075 | 8 | 23 | 0 |
| W3C dummy PDF | http | 489 | 6 | 1 | 0 | 0 |

What that shows here: static pages stay on HTTP and come back in a few hundred milliseconds. The JavaScript quotes page is detected and rendered (237 words, including the quotes, instead of the 4-word shell). Hacker News keeps its story links. The dummy PDF comes back as `Dummy PDF file`. Cookie and newsletter boilerplate did not show up in any of the ten. RFC 9110 is the slow one because the document is large, not because of the browser. Link counts include in-page anchors, which is why the RFC number is high.

### Harder sites

Twenty URLs (news, docs, a SPA, e-commerce, Q&A, Reddit, Medium), same rule both times: at least 20 words, and a short page that is still a bot interstitial does not count. Raw rows are in `benchmark/hard-before.json` and `benchmark/hard-after.json`.

| | Before | After |
| --- | ---: | ---: |
| Useful page | 14/20 | 15/20 |
| Refused because robots.txt disallows the bot | 3 | 3 |
| Still a challenge page | 3 | 2 |

The page that moved in the second round was the Stack Overflow question on `yield`: a 4-word "Just a moment" interstitial became about 16,000 words that include the answer. AP News and Medium stayed on a challenge page. Reuters and both Reddit URLs were refused because their robots.txt disallows `DungScraperBot`.

The third round stayed **15/20**. Wikipedia, GitHub, Hacker News, and arXiv come from their public APIs. Reddit with no app credentials returns `reddit_not_configured` and does not fetch HTML. Reuters is still a robots refusal. AP News and Medium still stop on a security check.

Round 4 added the free challenge ladder and measured the same set again (`benchmark/hard-round4.json`): still **15/20** from this VPS. curl_cffi ran on the Cloudflare pages and was still blocked. Patchright, Camoufox, and a Byparr sidecar were not installed here, so the browser step was the bundled Playwright fallback. AP News and Medium remain challenge pages. Stack Overflow's markdown in that run opens on the question title. A residential or home IP, plus `pip install 'dungscraper[stealth]'` or Byparr, is the setup this ladder is meant for. It will not reliably beat an interactive image captcha.

## Free anti-bot stack

`render=auto` stays on plain HTTP until the response is a challenge page (Cloudflare, DataDome, Akamai, PerimeterX, or a short 403/429 shell). Only then does it climb:

1. `http` — httpx
2. `curl` — [curl_cffi](https://github.com/lexiforest/curl_cffi) Chrome TLS and HTTP/2 impersonation
3. `patchright` — stealth Chromium. If it is not installed, the bundled Playwright browser is used and the response says `tier_unavailable:patchright`
4. `camoufox` — Firefox, optional
5. `flaresolverr` — a Byparr or FlareSolverr sidecar, only when `DUNGSCRAPER_FLARESOLVERR_URL` is set. Clearance cookies and the matching user agent are reused for later curl_cffi requests to that domain
6. `seleniumbase` — Turnstile checkbox via `solve_captcha()`, only when `DUNGSCRAPER_SOLVE_CAPTCHA=true`

JavaScript shells that are not block pages, such as `quotes.toscrape.com/js/`, still go straight to the browser. They do not run this ladder. `render=http` never escalates. The tier that returned the page is `fetch_tier`. A page that is still a challenge sets `block_reason` to the vendor name.

```bash
pip install 'dungscraper[stealth]'
python -m patchright install chromium
```

`curl_cffi` is enough for the second tier. Patchright, Camoufox, and SeleniumBase are the heavy extras. A missing package skips that tier with `tier_unavailable` instead of crashing the scrape.

Byparr speaks the FlareSolverr `/v1` API and is free:

```bash
docker compose --profile antibot up
export DUNGSCRAPER_FLARESOLVERR_URL=http://127.0.0.1:8191/v1
```

Inside Compose the sidecar is `http://byparr:8191/v1`. Leave the variable empty to skip it.

Proxies you supply rotate with health tracking, see [Proxies, batch and cache](#proxies-batch-and-cache). The default is a direct connection from whatever IP the process uses. DungScraper does not ship a proxy list or Tor.

Medium articles, profiles, and tags that come back as a challenge fall back to the public RSS feed (`/feed/@author`, `/feed/publication`, `/feed/tag/name`). Other sites are checked for `<link rel="alternate" type="application/rss+xml">`.

Limits, plainly: no free tool reliably solves an interactive image captcha. Clearance cookies are tied to the egress IP that minted them, so a datacenter or VPS address is blocked far more often than a home connection. Some sites' terms forbid this. `robots.txt` stays on. Reddit is read through public JSON, RSS, or old.reddit HTML, and through the official API only when you set keys.

## Tests

```bash
pytest
```

Unit tests cover extraction, chunking, simhash, robots, sitemaps, SSRF checks, search parsers, PDF/DOCX, schema repair, and the API. A local site test crawls with robots.txt, a sitemap, path filters, duplicate skipping, and a webhook. Integration tests hit example.com, the Wikipedia article on web scraping, `quotes.toscrape.com/js/` in a real browser, and the W3C dummy PDF.

## Known gaps

- Managed challenges still win on many datacenter IPs. The free ladder (curl_cffi, Patchright, Camoufox, Byparr, opt-in SeleniumBase) does not reliably solve interactive image captchas. A response that is still an interstitial sets `block_reason` to the vendor name. It works better from a home IP than from a VPS.
- Sites that disallow `DungScraperBot` in robots.txt are not fetched, except where a separate adapter reads an API or feed. Reuters stays blocked unless its robots.txt allows the bot. `respect_robots: false` is for a site you are allowed to read, not a default. Reddit listings use public JSON, RSS, then old.reddit HTML. A datacenter IP may still be blocked.
- Signup walls and ad prompts can sit in front of real copy. Stack Overflow's answer is in the markdown, under a signup form. CNN's scrape opens on a feedback prompt.
- Search still depends on a provider. With no Brave, Serper, or SearXNG key, DuckDuckGo is the only option, and it can rate-limit this host.
- Extract returns `llm_not_configured` until you set an OpenAI-compatible model. It does not guess.
- Duplicate detection is textual, not semantic.
- One worker, one Redis. A crashed worker leaves a `running` job until the 24 hour TTL.
- Screenshots are JPEG base64 on the JSON response, not stored anywhere.
- Token counts are a character estimate, not a model tokenizer.
- The browser is Chromium only. Proxy rotation is a list of URLs you supply, not a paid pool, and DungScraper does not sell or bundle proxies.
- `research` is retrieval, not reasoning: it ranks passages and cites them. A written answer needs your own OpenAI, Anthropic or compatible key. It is not a browsing agent that clicks and types.
- Rate-limit and usage counters are in memory, per process. They reset on restart and are not shared between replicas.
- The Docker files and the Render, Fly and Railway templates were written and checked for consistency, but not deployed from this repository's CI.
- Crawl scoring is heuristic (keywords in link text and URL, depth, years in the URL, same-site). It is not a learned ranker.
- Knowledge-pack descriptions are the page's meta description, schema.org description, or opening paragraph. They are not a written abstract. Links point at the HTML pages that were crawled, not at separate Markdown URLs. `llms-full.txt` is a bundle convention, not part of the llms.txt specification. JavaScript-only pages need `render` of `auto` or `browser`.

## License

MIT.
