# 21. Finding every PDF on a client's website: a polite crawler of our own

Date: 2026-12-21 · Status: accepted

**Context.** The competitor research ([competitors.md](../competitors.md)) found that Code for America's ASAP PDF,
Siteimprove and Silktide start from a town's whole website, while a client of ours still had to gather their own
files. `a11y-engine inventory` (PR #35) only read a sitemap, pages it was given and the links on those pages, and
it only knew a PDF by a `.pdf` at the end of its address. On local-government sites that misses most files:
CivicPlus, the most common town website system, links documents as `/DocumentCenter/View/123/Budget-2025`
([CivicPlus help](https://www.civicplus.help/municipal-websites-central/docs/linking-documents-in-an-editor-widget)),
and its agenda center as `/AgendaCenter/ViewFile/Agenda/_06102024-55`, with no extension. Silktide documents the
same failure in its own crawler: such links count as pages, use up the page allowance, and the PDFs behind them
are never found ([Silktide help](https://help.silktide.com/en/articles/14324036-why-can-page-limits-prevent-pdfs-from-testing)).

**What others do.**

| Tool | How it finds PDFs | Limits and politeness |
|---|---|---|
| [mgifford/pdf-crawler](https://github.com/mgifford/pdf-crawler) (open source) | Scrapy spider on one domain, downloads documents | 2,500 pages and one hour by default; halves the page cap after a timeout |
| [Siteimprove](https://help.siteimprove.com/support/solutions/articles/80000448425-why-are-some-pdfs-not-being-checked-by-siteimprove-) | its crawler; a file must say `application/pdf` | robots.txt respected; 20 MB per PDF; 50 levels deep by default; a sitemap-only crawl misses unlisted PDFs |
| Silktide | crawler with separate page and PDF allowances | extensionless PDF links and redirects use the page allowance |
| Code for America ASAP PDF | scrapes the agencies' sites, then sorts files by address, nearby words and name ([how it was built](https://codeforamerica.org/news/how-we-built-our-ai-prototype-to-handle-pdfs/)) | not published |
| Scrapy's own advice ([Zyte](https://Zyte.com/blog/how-to-crawl-the-web-politely-with-scrapy)) | | obey robots.txt and Crawl-delay, a user agent with a contact, a download delay, few requests at once per site |

**Options.**

| Option | Finds extensionless PDFs | Polite and safe by our rules | Cost |
|---|---|---|---|
| Keep sitemap plus given pages | no | yes | none, but 8 to 26% of a town's PDFs (below) |
| Scrapy | with custom code | yes, with settings | a large framework with its own event loop and redirect handling; our public-address check (the command may run on the server) would have to be rebuilt inside it |
| A headless browser crawler | yes | heavy | Chromium per crawl; town sites are server-rendered |
| **Our own breadth-first walker on the inventory's `Fetcher`** | **yes, by asking the server** | **yes: one GET at a time, every redirect checked** | **about 700 lines with tests** |

**Decision** ([`crawler.py`](../../engine/src/a11y_engine/crawler.py), [`site_batch.py`](../../engine/src/a11y_engine/site_batch.py)):

- **One address in.** `a11y-engine crawl www.example-town.gov --out folder` reads robots.txt, the sitemaps it
  names (or `/sitemap.xml`, gzipped ones too), then walks the site's pages from the home page, nearest first, a
  little sooner for pages whose address or link words sound like documents (agendas, minutes, forms, budget).
  `example-town.gov` and `www.example-town.gov` are one site; where the home page moves, the new host joins.
- **A PDF is what the server says.** A link ending in `.pdf` is listed without being fetched. A link to a known
  document handler (CivicPlus Document Center, Archive Center, Agenda Center, Laserfiche, Granicus, Legistar and
  similar) or any address with no telling extension is asked once: the answer's type, a file name in
  `Content-Disposition`, or a body that starts with `%PDF-` decides. Only the first kilobyte of a file is read, then
  the connection is closed. Document handlers are asked before pages and **do not use the page budget**.
  Word, Excel and PowerPoint files are listed apart, for the Word support being built at the same time.
- **Politeness** (RFC 9309 and the tools above): one request at a time, at least a second apart per site, longer if
  robots.txt sets `Crawl-delay`; a 429 or 503 is answered with a pause (its `Retry-After`, at most two minutes)
  and one more try; robots.txt rules apply to every page and PDF; a robots.txt that answers 4xx means no rules, one
  that answers 5xx or not at all means the site is not read. The user agent is generic; `--contact` adds an
  address for site owners.
- **Safety**: only GET, so no form is ever sent; no cookies are kept beyond the run; pages for signing in or out,
  accounts, carts and checkouts are never read; every address and redirect must be on the public internet;
  pages are read up to 5 MB.
- **Traps and limits**: 2,000 pages, 2,000 PDFs, 4,000 links asked about, 20 clicks deep, 60 minutes, 25 versions
  of one page with different queries (calendars, filtered lists), addresses that repeat their own path or are over
  2,000 characters. Twenty-five server errors in a row stop the run ("site stopped answering"). The report says
  which limit stopped it.
- **Other sites' PDFs are listed but left out.** A town links state and federal forms that aren't its own. An agenda
  system on a vendor's host often is the town's (under ADA Title II, content provided through a contract counts),
  so `--pdfs-from vendor-host` counts that host's PDFs; its pages are still not walked. The summary names the
  other hosts with counts so the owner can choose.
- **Into the existing flow.** `pdfs.txt` (one address a line) goes to `inventory --urls-file`, or
  `inventory --crawl SITE` does both in one run. `--zip` (on `crawl` or `batch-from-list`) downloads the listed
  files, keeps only real PDFs, drops a file that is byte for byte one already kept, names each from the server or
  the address (`Budget-2025.pdf`), and writes one ZIP per batch the upload page takes (50 files, 200 MB).
  `--client ID` puts them straight into a pilot client's new batches on the server, exactly as the upload page
  would (storage key, job, queue), within the client's daily file and batch limits; files over the limit go to
  `left-over.txt` for another day.
- **Not built**: a "paste your website" box on the client page. The crawl takes up to an hour of outgoing requests
  from a service with internet access, and the worker has none by design (ADR 17); it stays an owner's command
  until there is demand for self-service. JavaScript-only links are not seen (town sites are server-rendered).

**Measured** on 2026-12-21 on a 4-core Xeon CPU (`eval/scripts/crawl_eval.py`, `eval/results/crawl.json`). Real
town websites could not be reached from the build machine (the network policy blocks them), so the evaluation
builds synthetic towns laid out like CivicPlus sites, with a known answer: 35% of PDFs as Document Center links,
10% as agenda handlers answering `application/octet-stream`, the rest as `.pdf`; a meetings archive four clicks
deep; PDFs and pages only in the sitemap (which lists half the pages); a calendar and a filtered list that never
end; vendor and state PDFs; a staff area closed by robots.txt; web pages saved with a `.pdf` name. The shares are
our assumption, not a measurement of real sites.

| Town (pages, PDFs) | Sitemap and home page (before) | Crawler, `.pdf` links only | Crawler | Requests | Time at 1 request a second |
|---|---|---|---|---|---|
| small (580, 249) | 25.7% | 48.2% | **100%** | 349 | 5.8 min |
| medium (915, 716) | 15.5% | 50.1% | **100%** | 902 | 15.0 min |
| large (1,717, 1,907) | 7.9% | 51.3% | **100%** | 2,267 | 37.8 min |
| medium, 300-page budget | 15.5% | 33.8% | **62.7%** | 509 | 8.5 min |

No address outside the answer key was listed except the web pages saved with a `.pdf` name (1, 11, 19 and 11),
which the download step rejects ("not a pdf"). Every request was a page, a document asked about, robots.txt or
a sitemap: none was spent on the calendar past 20 clicks or on sign-in pages. The crawler's own work is small:
the whole large-town walk took 3.2 s with no delay, so the time is the politeness delay. The 300-page row shows the Silktide effect:
with document links counted as pages, a third of the budget goes to files.

**Consequences.** The owner can send a town an inventory, and a price, from one address, and turn the list into
batches without the clerk downloading anything. Live crawls of real town sites remain to be tried from a machine
that can reach them; the first one should run with `--verbose` and its numbers be added here.
