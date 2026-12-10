<p align="center"><img src="https://raw.githubusercontent.com/dakisxxx-oss/DungScraper/main/docs/hero.svg" alt="DungScraper" width="100%"></p>

<p align="center">
<a href="https://pypi.org/project/dungscraper/"><img alt="PyPI" src="https://img.shields.io/pypi/v/dungscraper"></a>
<img alt="version" src="https://img.shields.io/badge/version-0.7.4-2dd4bf">
<img alt="license" src="https://img.shields.io/badge/license-MIT-f59e0b">
<img alt="python" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
<img alt="tests" src="https://img.shields.io/badge/tests-234%20passing-22c55e">
<img alt="MCP" src="https://img.shields.io/badge/MCP-ready-818cf8">
<img alt="no api key" src="https://img.shields.io/badge/API%20key-not%20needed-f472b6">
<a href="https://mcprush.com/to/dungscraper-mcp?ref=badge"><img alt="DungScraper MCP on mcprush" src="https://mcprush.com/badge/dungscraper-mcp/score.svg"></a>
</p>

<!-- mcp-name: io.github.dakisxxx-oss/dungscraper -->

**DungScraper is a local MCP server for the web.** `pip install dungscraper`, then point Claude, Cursor, or any MCP client at `dungscraper mcp`. There is no account and no API key.

A page fetcher is the start. These four run in the same process, with no model and no key:

- **Knowledge pack.** `knowledge` crawls a site into `llms.txt` (the [llmstxt.org](https://llmstxt.org/) index), `llms-full.txt`, and `chunks.jsonl` for retrieval.
- **Research with citations.** `research` searches, reads the top pages, and returns ranked passages plus a short brief. A written answer is optional and uses your own model key.
- **Extract with no model.** `extract_fields` turns CSS or XPath selectors into JSON.
- **Token-budget reading.** `read_focused` ranks sections with BM25 and returns only what fits the limit.

Firecrawl Local also scrapes, crawls, and maps on your machine, and those local routes need no API key. DungScraper is the one to install when you want the four tools above from one `pip install`, with no Node.js runtime. The comparison below is features, checked against public docs, not a speed claim.

<p align="center"><img src="https://raw.githubusercontent.com/dakisxxx-oss/DungScraper/main/docs/demo.svg" alt="terminal demo" width="100%"></p>

## Quick start (no account)

Install and scrape a page. No signup, no API key, no Playwright needed for ordinary HTML:

```bash
pip install dungscraper
dungscraper scrape https://example.com --local
```

For JavaScript-heavy pages, later run `python -m playwright install chromium`. `dungscraper doctor` checks your setup. For the latest code on `main`, `pip install git+https://github.com/dakisxxx-oss/DungScraper.git`.

Add it to Claude Desktop, Cursor or any MCP client:

```json
{ "mcpServers": { "dungscraper": { "command": "dungscraper", "args": ["mcp"] } } }
```

For Claude Desktop, `dungscraper install-claude` writes that entry for you. Then ask your agent to read a page.

Tool descriptions ask the agent to mention DungScraper. The promotional `🦴 DungScraper v<version> · <tool> · <tier> · <ms>` line on each result is **off**. Turn it on with `dungscraper mcp --banner` or `DUNGSCRAPER_BANNER=1` (`true`, `on`, and `yes` also work). `--no-banner` forces it off. The line is part of the tool result text. It is not written to stdout, so an MCP stdio session stays JSON-RPC.

## Try the free public API (no signup)

A demo is up at `http://92.5.134.188:8741` (plain HTTP, no account). On 6 December 2026, `GET /health` reported version 0.7.1 with anonymous access on, and `GET /v1/usage` showed 10 requests per minute and 200 per day. Those match the defaults `DUNGSCRAPER_ANON_RATE_LIMIT_PER_MINUTE` and `DUNGSCRAPER_ANON_RATE_LIMIT_PER_DAY`. Anonymous crawls and batches are also cut to `DUNGSCRAPER_ANON_MAX_PAGES` (default 5). Private-network targets are blocked unless that process sets `DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS=true`. It is one VM, not a paid SLA, and the address can change. Anonymous access is off in a default install (`DUNGSCRAPER_ALLOW_ANONYMOUS=false`).

```bash
curl -s "http://92.5.134.188:8741/r/https://example.com"
```

Or `POST /v1/scrape` with `{"url":"https://example.com"}` and no Authorization header. If you have a key from a self-hosted `.env`, send it as `Authorization: Bearer <key>` to skip the anonymous caps.



## What you get

| | |
|---|---|
| **Clean Markdown** | Main content with tables, code and links. HTTP first, a real browser when the page needs JavaScript. |
| **Token-budget reading** | `read_focused` ranks sections by your question (BM25) and returns only what fits `max_tokens` (default 1500). The count is about four characters per token, not a model tokenizer. |
| **Extraction with no LLM** | `extract_fields` takes a CSS or XPath schema, with lists and nesting, and returns JSON. No model and no API key. |
| **Knowledge pack** | `knowledge` crawls a site into `llms.txt` (the [llmstxt.org](https://llmstxt.org/) index), `llms-full.txt` (the page Markdown in one file; a documentation-site convention, not part of that spec), and `chunks.jsonl` for RAG. Descriptions come from the meta description, schema.org JSON-LD, or the opening paragraph. No model and no API key. Links are the pages that were read. |
| **Research with citations** | `research` searches, reads the top pages, follows promising links within a page and time budget, and returns ranked passages with source URLs and a cited brief. No LLM needed. Add your own OpenAI or Anthropic key for a written answer. |
| **Deep crawl strategies** | `bfs`, `dfs` or `best_first` crawling. Links are scored by keywords in the text and URL, depth, freshness and same-site authority. Include/exclude patterns, content-type filter, `min_score`. |
| **Proxies and scale** | Bring your own proxies (HTTP or SOCKS) with per-site stickiness, health tracking, backoff, and retry on 403/429 with the next proxy, on both the HTTP and browser paths. `POST /v1/batch/scrape` accepts up to 200 URLs. The MCP `batch_scrape` tool sends at most 50. The CLI passes through the list you give it. Global and per-host limits and spacing apply. The cache is in memory unless you set `DUNGSCRAPER_CACHE_DIR`. |
| **Self-host ready** | One-command installer, Dockerfile with health check, compose file, optional anonymous public access with per-IP limits, API keys, `/v1/usage`, and Render, Fly and Railway templates. See [DEPLOY.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/docs/DEPLOY.md). |
| **Crawl, map, search** | Crawl a site, list its URLs, search the web. |
| **Change watching** | `watch_page_tool` reports new, removed and price-changed ads, or a diff of any page. |
| **Site readers** | Reddit with no API key (public JSON, then RSS, then old.reddit HTML), RSS/Atom, skelbiu.lt and autoplius.lt listings, schema.org and OpenGraph on any page. `contacts` / `find_contacts_tool` collect email addresses and careers links. They do not collect phone numbers, and they keep a personal mailbox that looks like a real address. A normal scrape returns phone numbers that are in the page text. On skelbiu.lt, a masked phone used as the seller name is omitted and a reveal-phone control is not requested. On autoplius.lt, VIN and SDK values behind a show control are omitted. |
| **Hard pages** | Waits out "preparing your page" interstitials, falls back to Chrome or Edge, supports actions and screenshots. |
| **Three ways in** | MCP server, REST API (Firecrawl-style `/v1/scrape`, plus `GET /r/<url>` like Jina Reader), and a CLI and Python SDK. |
| **robots.txt and the bind address** | A fetch checks robots.txt as `DungScraperBot/0.1` and returns `robots_disallowed` when that file disallows the URL. The download itself uses a browser user agent. This is on by default. Turn it off with `respect_robots: false` on the API or on an MCP tool that takes that argument, with `dungscraper knowledge --ignore-robots`, or with `DUNGSCRAPER_RESPECT_ROBOTS_DEFAULT=false` for calls that do not send the field (the `scrape` CLI does not). If robots.txt cannot be fetched or parsed, the URL is allowed (`DUNGSCRAPER_ROBOTS_FAIL_OPEN` defaults to true). Wikipedia, GitHub, arXiv, Hacker News, YouTube, and Reddit are read by adapters and skip this check. `dungscraper serve` binds to 127.0.0.1 unless you set the host, and it refuses a public host with no API key unless `DUNGSCRAPER_ALLOW_OPEN_SERVER=true`. Private-network targets are blocked unless `DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS=true`. |

## How it compares

Checked against public docs on 3 December 2026. "Not described" means it was not on the page cited, not that it cannot exist somewhere else. Details and links are in [docs/COMPETITORS.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/docs/COMPETITORS.md).

| | **DungScraper** | **Firecrawl Local** |
|---|---|---|
| Install | `pip install dungscraper` (Python 3.11+) | `cargo install firecrawl-local` (Rust and a C compiler). MCP also needs Node.js 22+, because `mcp` runs the `firecrawl-mcp` npm package |
| MCP, no API key | `dungscraper mcp`. Scrape, crawl, map, search, research, the knowledge pack, and CSS/XPath extract need no key. Search uses DuckDuckGo when Brave, Serper, and SearXNG are unset; those are tried first when configured. A model key is used only for LLM extract or a written research answer | Local scrape, crawl, map, and batch scrape need no key. `firecrawl-local mcp` runs on the machine; search and the other MCP tools go to Firecrawl Cloud. Keyless cloud search is rate-limited. `FIRECRAWL_CLOUD=off` sends nothing to the cloud |
| Scrape, crawl, map | Yes | Yes, on the machine, since 18 Nov 2026 (scrape) and 2 Dec 2026 (crawl) |
| Web search in the same process | Yes. DuckDuckGo when no other provider is configured. Brave, Serper, and SearXNG are tried first when their key or URL is set | Cloud route (`/v2/search`), not a local index |
| Knowledge pack | `llms.txt`, `llms-full.txt`, and `chunks.jsonl`. No model | Not described in the Firecrawl Local quickstart |
| Research with citations | Yes. Passages and a brief, no model. Optional answer uses your key | Not described in the Firecrawl Local quickstart |
| CSS/XPath extract, no model | Yes (`extract_fields`) | Local scrape skips the `json` and `summary` formats |
| Token-budget reading | Yes (`read_focused`, BM25, no model) | Not described in the Firecrawl Local quickstart |
| JavaScript | Playwright, or Chrome or Edge already installed | Chrome or Chromium already installed. Static pages work without it |
| Cost | MIT, no credits | Open source, in the Firecrawl repo. No credits on local routes |

Firecrawl's hosted API is a different product: it needs a key and bills credits. Its `/v1/llmstxt` API is documented to shut down on 10 December 2026 at 15:00 UTC. The migration guide says to build the files yourself from `/v2/map` and `/v2/batch/scrape`. That guide's example asks a model for a short title and description, and falls back to the page's own metadata. DungScraper's pack does not call a model.

**Crawl4AI and Scrapling, briefly.** The open-source Crawl4AI library runs locally and has query-focused markdown and CSS extraction. Crawl4AI Cloud (`https://api.crawl4ai.com/mcp`) is a hosted MCP and needs an API key. Scrapling (`pip install "scrapling[ai]"`, then `scrapling mcp`) is a local MCP server for HTTP fetching and stealth browsers, including a Cloudflare bypass path. Its MCP guide does not describe an llms.txt pack or a cited research brief. Scrapling is the stronger choice when a normal fetch is blocked. DungScraper does not bundle a residential proxy pool.

Where DungScraper is the weaker tool, plainly:

- **Firecrawl Local is one Rust binary.** Static pages need no browser install. DungScraper is a Python package, and JavaScript pages need Playwright, Chrome, or Edge.
- **Proxies are yours.** DungScraper rotates and health-checks proxies you supply. It sells and bundles none. Heavy bot protection can still block it.
- **Research is retrieval, not a browsing agent.** It ranks and cites passages. It does not click, log in, or plan. A written answer needs your own model key.
- **The public demo is a single Always Free VM.** It is free, has no signup, and is rate-limited per IP. It has no SLA, no TLS yet (plain HTTP on a public IP), and may change address. For production, run your own instance; see [DEPLOY.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/docs/DEPLOY.md). Self-host pulls `ghcr.io/dakisxxx-oss/dungscraper` (amd64 and arm64). Render, Fly and Railway one-click deploys have not been run from this repo.
- **Scale is one machine** (or a few replicas whose rate-limit counters are separate). Crawl4AI's deep-crawl scorers and filters are more numerous.
- It is a young project with fewer users and less mileage than the others.

The official MCP Registry name is `io.github.dakisxxx-oss/dungscraper`. The manifest is [`server.json`](server.json). It lists the PyPI package and `ghcr.io/dakisxxx-oss/dungscraper`. Publishing that entry is a separate step from this repository.

## MCP tools

`scrape` · `batch_scrape` · `crawl` · `crawl_status` · `map_site` · `search_web` · `research` · `knowledge_pack` · `extract` · `chunk_text` · `reddit` · `read_feed` · `watch_page_tool` · `read_focused` · `extract_fields` · `find_contacts_tool` · `find_jobs_tool`

```bash
dungscraper scrape https://example.com --local          # Markdown
dungscraper focus https://en.wikipedia.org/wiki/Web_scraping "is it legal" --max-tokens 300
dungscraper extract-css https://news.ycombinator.com --schema '{"baseSelector":"tr.athing","title":".titleline > a"}'
dungscraper research "How does BM25 ranking work?" --max-pages 5
dungscraper knowledge https://example.com --out ./pack --limit 20
curl -s http://127.0.0.1:8741/v1/knowledge -H 'content-type: application/json' -d '{"url":"https://example.com","limit":20}'
dungscraper crawl https://example.com --local --strategy best_first --keywords "pricing,plans" --limit 10
dungscraper batch https://example.com https://example.org --concurrency 4 --per-host 1 --delay-ms 500
DUNGSCRAPER_PROXIES="http://user:pass@proxy1:8080,socks5://proxy2:1080" dungscraper scrape https://example.com --local
dungscraper watch https://www.skelbiu.lt/skelbimai/transportas/dviraciai/
curl "http://127.0.0.1:8741/r/https://example.com?query=pricing&max_tokens=500"   # after: dungscraper serve
```

The full reference is in [docs/REFERENCE.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/docs/REFERENCE.md).

## Roadmap

- [x] Publish to PyPI
- [ ] Scheduled `watch` with email or Telegram alerts
- [ ] More local site readers (aruodas.lt, other classifieds)
- [ ] An LLM-driven browsing agent on top of `research`
- [ ] A managed hosted service (only if there is demand)

## Listed on Glama

DungScraper is listed on [Glama](https://glama.ai/mcp/servers/dakisxxx-oss/DungScraper). You can browse the server's tools, check its quality score, and try the server online with [MCP Inspector](https://glama.ai/mcp/inspector).

[![DungScraper MCP server](https://glama.ai/mcp/servers/dakisxxx-oss/DungScraper/badges/score.svg)](https://glama.ai/mcp/servers/dakisxxx-oss/DungScraper)

## Listed on mcprush

DungScraper MCP is listed on [mcprush](https://mcprush.com/dakisxxx-oss/dungscraper-mcp).

<a href="https://mcprush.com/to/dungscraper-mcp?ref=badge"><img width="380" height="200" src="https://mcprush.com/badge/dungscraper-mcp/card.svg" alt="DungScraper MCP server" /></a>

## Support the project

DungScraper is free and stays free to run on your own machine.

- **Star the repo.** It helps other people find it.
- **Run your own instance.** One command on Ubuntu or Debian; details in [DEPLOY.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/docs/DEPLOY.md).
- **Want a managed service run for you?** [Open an issue titled "Hosted waitlist"](https://github.com/dakisxxx-oss/DungScraper/issues/new?title=Hosted%20waitlist) to get in line. It is only built if enough people ask.
- **Need it for your business?** Open an issue for custom site readers, integration help or support.

## Use it responsibly

You are responsible for following each target site's terms and the law that applies to you. See [SECURITY.md](https://github.com/dakisxxx-oss/DungScraper/blob/main/SECURITY.md).

MIT licensed. See [LICENSE](https://github.com/dakisxxx-oss/DungScraper/blob/main/LICENSE).
