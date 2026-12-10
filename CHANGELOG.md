# Changelog

## 0.8.0

- `site_plan` reads robots.txt and sitemaps over HTTP and does not open a browser. It reports whether the start URL is allowed for `DungScraperBot/0.1`, Crawl-delay (capped at 10 seconds when a crawl uses it), the sitemap URLs it tried, and same-host page URLs with `lastmod` when the sitemap entry has one. Newest `lastmod` values come first. `check_paths` tests extra paths or URLs against robots.txt and does not fetch them. Same feature on MCP `site_plan`, `POST /v1/plan`, and `dungscraper plan`.
- A crawl still seeds from the sitemap. It reads up to 12 times the page limit, and at most 2000 URLs, in document order, then queues the newest of that window. `site_plan` reads up to 8 times its limit, also at most 2000, then keeps the newest same-host URLs, so other hosts do not use up the page limit. Dates with offsets are compared as instants. `YYYY` and `YYYY-MM` count as 1 January and the 1st of that month, UTC. A value that is not a date stays after the ones that parse. Undated sitemap URLs keep their document order after the dated ones. `best_first` still ranks with its scorers; equal scores keep the earlier queue position. `site_plan` sets `truncated` only when a sitemap URL is still unread. A child sitemap listed twice does not count as unread. A `check_paths` URL on a private address is rejected before robots.txt is fetched when private networks are blocked.
- Markdown cleanup drops zero-width spaces, word joiners, a byte-order mark, and soft hyphens outside fenced code. U+200C and U+200D stay, so emoji and scripts that need them are unchanged. An HTML comment in prose is removed, including one that runs across a fence, but an unclosed `<!--` leaves the rest of the page in place. Fenced code is not edited, including links inside it. Repeated prose lines stay. Markdown links and extracted links outside code drop the same tracking parameters already removed before a fetch (`utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`, `utm_id`, `gclid`, `fbclid`, `mc_cid`, `mc_eid`, `igshid`, `ref`, `ref_src`) plus any other `utm_*` parameter, including a URL that contains parentheses, such as `/wiki/Foo_(bar)`. A bare query key such as `flag` stays `flag`. Fragments and other query parameters stay.
- `formats=structured` is accepted. It returns JSON-LD and OpenGraph and omits Markdown. Other format lists still include `structured` when the page had it.
- MCP `scrape` takes `fresh=true` to skip the response cache (`cache: false` on the request; `dungscraper scrape --fresh` does the same). `delay_ms` is the minimum gap between scrapes of one host, from 0 to 60000. An HTML fetch also waits for robots.txt Crawl-delay, using the larger of the two and capping Crawl-delay at 10 seconds. Site adapters that skip robots.txt (Reddit, Wikipedia, GitHub, arXiv, Hacker News, YouTube) apply `delay_ms` only. The first scrape does not sleep. A cached response does not wait. With `DUNGSCRAPER_BASE_URL`, those fields are sent to the server, which applies the same rules, so a cache hit does not sleep. Crawl's own per-host delay is unchanged and is not applied twice. A site status of 408 or 425 is retryable. A 403 is not. An error whose code ends in `rate_limited` is retryable. An SDK error uses the server's `retryable` flag when the body has one.
- MCP tool errors for `DungScraperError` are still `code: message`, then a JSON object with `status`, `retryable`, and `hint` when there is one. `retryable` is false for robots, blocked URLs, bad input, and a site HTTP status below 500 that is not 429. API error JSON includes `retryable` and `hint` as well. Validation errors are not retryable.
- A published GitHub release or a `v*` tag runs `.github/workflows/publish-pypi.yml`. It uploads to PyPI with the existing trusted publisher. The same workflow then publishes `server.json` with `mcp-publisher login github-oidc` and `mcp-publisher publish` (`mcp-publisher` v1.8.23, verified with cosign). The registry job waits until PyPI and `ghcr.io/dakisxxx-oss/dungscraper:<version>` both answer, because `server.json` lists that image. A second run for the same tag skips an upload that is already on PyPI. No new secret is stored. This changelog entry does not mean 0.8.0 is already on PyPI or in the registry.

## 0.7.4

- PyMuPDF stays on the 1.x line (`pymupdf>=1.24,<2`). Release 2.x has no musllinux wheel, so pip on Python 3.12 Alpine tried to compile it and stopped without a C++ toolchain. 1.28 is the release exercised for this version.
- `dungscraper mcp` starts and lists its tools when Playwright's Chromium is not installed. A call that needs the browser returns `browser_unavailable` and the install command. HTTP fetching still runs.

## 0.7.3

- `pip install dungscraper` resolves on Python 3.11 and 3.12 again, including a musllinux image. PyMuPDF 2.2 has no musllinux wheel, so the floor is `pymupdf>=1.24` (1.28.2 is the newest musllinux wheel; 2.2 still installs on glibc Linux).
- The other floors are the 0.6.0 minimums this code was tested with. Two stay higher because the code needs them: `mcp>=2.0` (`MCPServer`) and `pydantic>=2.12` (required by mcp 2).

## 0.7.2

- The promotional `🦴` line on MCP tool results is off unless you opt in. Set `DUNGSCRAPER_BANNER` to `1`, `true`, `on`, or `yes`, or pass `dungscraper mcp --banner`. `--no-banner` forces it off. The line is prepended to the tool result and is not written to stdout, so the stdio transport stays JSON-RPC. Tool descriptions still ask the agent to mention DungScraper.
- README opening now leads with the local MCP server, the llms.txt knowledge pack, cited research, CSS/XPath extract, and token-budget reading, and compares those with Firecrawl Local.
- `server.json` is the official MCP Registry manifest (schema `2025-12-11`) for the PyPI package `dungscraper` and the GHCR image `ghcr.io/dakisxxx-oss/dungscraper`. The server name is `io.github.dakisxxx-oss/dungscraper`. The README carries the `mcp-name` marker the registry uses to check PyPI ownership. The Dockerfile sets the OCI label `io.modelcontextprotocol.server.name` for the next image build. This change does not publish to PyPI, GHCR, or the registry.

## 0.7.1

- `dungscraper knowledge --json` prints only JSON on stdout. The wrote-file and page-count lines go to stderr.
- `--out` is created and checked for writability before the crawl, including an existing `llms.txt`, `llms-full.txt`, or `chunks.jsonl` that cannot be replaced. A path that is not writable exits with an error and does not fetch the site. A write that fails after the crawl is the same error, not a traceback.
- When `knowledge_pack` talks to a DungScraper API that returns non-JSON text, the MCP tool error includes the HTTP status and a short snippet of the body. JSON that is not an object, such as `null`, is described as JSON that is not an object.

## 0.7.0

### Knowledge pack

Crawl a site and get three files, with no model and no API key.

- `llms.txt` is an [llmstxt.org](https://llmstxt.org/) index: an H1, a short summary, a `Base URL:` line, and H2 sections of absolute links with one-line descriptions.
- `llms-full.txt` concatenates each page's title, source URL, description and Markdown. Documentation sites use this name. The llms.txt specification does not define it, and the file says so.
- `chunks.jsonl` is one JSON object per line (`id`, `url`, `title`, `section`, `heading`, `text`, `token_count`) for a retrieval index. The token count is the same four-characters-per-token estimate as `chunk`.

Descriptions come from the page's meta description, then schema.org JSON-LD, then the opening paragraph. Login, cart, account, search, tag, author and feed paths are skipped unless you start on that URL or set `skip_boilerplate` to false.

Same feature on all three surfaces:

- MCP tool `knowledge_pack`
- `POST /v1/knowledge`
- `dungscraper knowledge URL --out ./pack`

`dungscraper knowledge --json` prints only JSON on stdout. With `--out`, the wrote-file lines go to stderr. A directory that cannot be created is reported as an error instead of a traceback.

`render` defaults to `auto`. Pass `http` to skip the browser. Anonymous calls on a public server still use the per-IP rate limit and the anonymous page cap. A long MCP result may truncate the full text and the JSONL at 32,000 characters and says so. The REST response and `--out` are the full text, with each page capped at `max_page_chars` (default 40,000).

### Dependencies

Minimum versions now match the releases installed and tested for 0.7.0. Notable floors: FastAPI 0.165, Uvicorn 0.55, httpx 0.29, Pydantic 2.14, Trafilatura 2.4, lxml 6.2, Playwright 1.65, PyMuPDF 2.2, redis-py 8.2, mcp 2.3, curl_cffi 0.17, dnspython 2.9, pytest 9. PyMuPDF 2.2 also installs `onnxruntime` and `pymupdf4llm`; arm64 wheels exist for the Docker image's Python 3.12.

Two earlier deployment fixes stay in place. The image still installs `libatomic1` before Playwright so Chromium starts on arm64. The Redis client still sets `socket_timeout=None` so redis-py 8 does not abort a worker `BRPOP` on an idle queue.

## 0.6.0

Bring-your-own proxy rotation with health and backoff, batch scraping with per-host limits, an optional disk cache, best-first/DFS/BFS crawling with scorers and filters, `research` (cited passages, no model), and self-host API-key rate limits with `/v1/usage`.

## 0.5.0

MCP banner, CSS/XPath extraction with no model, query-focused reading under a token budget, `GET /r/<url>`, Firecrawl-style metadata names on `/v1/scrape`, and `dungscraper doctor`.

## 0.4.0

Structured reading of skelbiu.lt and autoplius.lt, `watch` for new ads and price changes, and JSON-LD / OpenGraph on any page.

## 0.3.2 and earlier

Reddit with no API key, interstitial waits, public contacts and job links. See [docs/REFERENCE.md](docs/REFERENCE.md).
