# Security and responsible use

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's "Report a vulnerability" button on the Security tab of this repository (private advisory). Include the version, steps to reproduce, and the impact. You will get an answer as soon as the maintainer can read it.

## What the defaults do

- `dungscraper serve` binds to `127.0.0.1`. It refuses any other host unless `DUNGSCRAPER_API_KEYS` is set or `DUNGSCRAPER_ALLOW_OPEN_SERVER=true`.
- Private, link-local and cloud-metadata addresses are blocked unless `DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS=true`.
- A fetch checks robots.txt for the user agent `DungScraperBot/0.1`. The page download uses a separate browser user agent. When the parsed file disallows the URL, the call fails with `robots_disallowed`. This check is on by default. Turn it off with `respect_robots: false` on the API or on an MCP tool that takes that argument, with `dungscraper knowledge --ignore-robots`, or with `DUNGSCRAPER_RESPECT_ROBOTS_DEFAULT=false` for calls that do not send the field. The `scrape` CLI does not send it, so it follows the environment default. If robots.txt cannot be fetched or parsed, the URL is allowed, because `DUNGSCRAPER_ROBOTS_FAIL_OPEN` defaults to true. An HTTP 404 is treated as an empty file, which allows the URL. Wikipedia, GitHub, arXiv, Hacker News, YouTube, and Reddit URLs are read by adapters in `src/dungscraper/adapters/` and do not go through this check.
- A crawl applies the caller's per-domain delay and, when robots.txt sets one, `Crawl-delay`, capped at 10 seconds.
- `DUNGSCRAPER_SOLVE_CAPTCHA` defaults to false, which skips the SeleniumBase tier. `curl_cffi` is a normal dependency and is tried when a response looks like a challenge. Patchright and Camoufox run only if the `stealth` extra is installed; without Patchright the ladder uses the Playwright browser that the package already depends on. FlareSolverr runs only when `DUNGSCRAPER_FLARESOLVERR_URL` is set.
- Secrets belong in environment variables or an untracked `.env` file. `.env` is git-ignored.

## What you are responsible for

You are responsible for following each target site's terms and the law that applies to you. The program does not decide that for you.

`contacts` and `find_contacts_tool` collect email addresses from `mailto:` links, visible text, schema.org JSON-LD, Cloudflare-protected links, and simple obfuscated forms such as `name [at] host [dot] com`, plus careers links. Placeholders, `noreply` addresses, and some technical addresses are dropped. A personal mailbox that looks like a real address is returned. These tools do not collect phone numbers.

A scrape returns the page text, including a phone number written on the page. The skelbiu.lt reader omits a masked phone used as the seller's display name and does not request a number behind a reveal control. The autoplius.lt reader omits VIN and SDK values behind a show control and copies the seller name as shown.
