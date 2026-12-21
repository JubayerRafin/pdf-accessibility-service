# Competitors: who else fixes PDFs for accessibility, and where this service stands

Researched 2026-12-21 from the vendors' own public pages and a few university pages that list vendors. No
accounts were opened and nothing was bought, so prices are the public ones on those pages that day; most
vendors quote by project and publish none. Quality claims are the vendors' own unless a source says otherwise.

## The field in one table

| Who | Kind | How it works | Public price | Speed | What they claim |
|---|---|---|---|---|---|
| [Adobe Acrobat Pro](https://www.adobe.com/acrobat/pricing) | desktop tool | a person tags by hand with auto-tag, checker and reading-order tools | US$19.99/month (annual) or $29.99 month to month, per person | as fast as the person | "create and validate PDFs to meet accessibility standards" |
| [Adobe PDF Accessibility Auto-Tag API](https://developer.adobe.com/document-services/apis/pdf-accessibility-auto-tag/) | API | machine tagging only; no review, no alt text | 500 free document transactions a month, then [quote](https://developer.adobe.com/document-services/pricing/main) | seconds | tags headings, lists, tables |
| [AWS / ASU open-source remediation](https://aws.amazon.com/blogs/publicsector/from-inaccessible-to-inclusive-how-the-new-pdf-accessibility-remediation-solution-helps-institutions-compliantly-address-accessibility-requirements) (for Ohio State) | open source pipeline | Adobe Auto-Tag API plus Bedrock alt text, on AWS | "cents per page" in AWS and Adobe costs | seconds to minutes | WCAG 2.1 goal; no published audit |
| [Code for America ASAP PDF](https://codeforamerica.org/news/our-ai-solution-to-governments-pdf-problem/) | open source audit tool | crawls a government site, sorts PDFs by type, summarises them, checks the archive exception; does not fix files | free (open source) | n/a | used by Salt Lake City and Georgia |
| [Allyant](https://allyant.com/ai-driven-pdf-remediation-software/) (CommonLook) | software and service | AI tagging inside CommonLook, people fix the rest; also a remediation service | license around $1,500 to $3,000 a seat a year plus Acrobat, by [one estimate](https://remedocs-website.pages.dev/blog/commonlook-pdf-cost/); service by quote | trial and demo; no figures | WCAG, PDF/UA, HHS validation report |
| [Equidox](https://equidox.co/blog/pdf-remediation-pricing-am-i-getting-a-good-deal/) | software and service | AI-assisted editor, people review | quote; government discounts, GSA schedule | no figures | |
| [PREP by Continual Engine](https://uit.stanford.edu/news/prep-ai-powered-pdf-remediation-service) | software | "tags over 90% of the PDFs within seconds", alt text, screen reader preview | not public | seconds | was Stanford's preferred tool |
| [TabNav](https://www.tabnav.com/pricing/pdf-remediation) | AI service | AI remediation of PDF, Word, Excel, PowerPoint, scans; report per file | first document free; $2 a page (125 to 2,000 pages), $1 above, 125-page minimum | dashboard download | "a compliance guarantee on every document" |
| [SecureScan](https://www.securescan.com/services/pdf-remediation/) | automated service with optional people | three levels | $0.30 a page automated, $1.80 enhanced, from $12 with expert review | minutes; expert 1 to 2 business days | "95%+ compliance score" (enhanced), "100%" with experts |
| [EqualWeb](https://www.equalweb.com/11767/11528/pdf_accessibility_pricing) | AI service | AI auto-remediation, accessible web view, HTML | credits: 1 a page, 1.5 for scans; package prices by quote | not stated | none stated |
| [accessiBe](https://accessibe.com/file-accessibility) | AI plus people | AI first pass, then their team reviews | per page, by quote | about 10 business days, 3 for 20% more | validation report per file |
| [WebAbility on AppSumo](https://appsumo.com/products/pdf-accessibility-remediation/) | AI tool | tags, reading order, PDF/UA check, VPAT-style report | $39 once for up to 1,500 pages (sold out) | not stated | small vendor; AppSumo did not vet it |
| [GrackleDocs and Documenta11y](https://accessibility.huit.harvard.edu/doc-vendors) (Harvard's vendor list) | manual services | people remediate | $5.50 / $13.20 / $60.50 a page (simple / complex / forms or OCR); Documenta11y $4 / $8 / $8 | agreed per job | alt text written by people |

Typical manual prices quoted elsewhere: Ohio State estimated "upwards of $3 to $4 per page"
([AWS blog](https://aws.amazon.com/blogs/publicsector/from-inaccessible-to-inclusive-how-the-new-pdf-accessibility-remediation-solution-helps-institutions-compliantly-address-accessibility-requirements));
one vendor's benchmark puts simple pages at $1.50 to $5, moderate at $5 to $15 and complex at $15 to $30 and more
([RemeDocs blog](https://remedocs-website.pages.dev/blog/commonlook-pdf-cost/), a competitor's own page).

## Three kinds of competitor

1. **Desktop tools for staff** (Acrobat Pro, CommonLook, Equidox, PDFix, PREP): the town buys a license and its
   own staff learn tagging. Cheap per seat, slow and skilled per page. A clerk rarely has the hours.
2. **Fully automatic services and APIs** (Adobe Auto-Tag, AWS pipeline, SecureScan standard, EqualWeb, TabNav,
   WebAbility): seconds and cents to a few dollars a page. None of their pages publishes a measured error rate,
   and several promise a "compliance guarantee" or a "95%+ score", which counts passed machine checks, not
   whether a screen reader user can use the file.
3. **Services with people** (Allyant, accessiBe, GrackleDocs, Documenta11y, SecureScan expert): people check
   and write alt text; $4 to $60 a page and days to weeks.

## Where this service is stronger

- **Machine speed with a person's check.** The engine fixes a file in seconds per page on CPU, and a person
  approves every file in the review console before the client gets it. Most automatic services skip the person;
  most services with people take days.
- **Measured, published quality.** Every number on the site comes from runs anyone can repeat: 97.3% agreement
  with veraPDF on 352 files, 0 pages that look different (proved per page), 1,518 hard files read without a
  false score, the same-picture and ligature checks. No competitor page above publishes an error rate.
- **Honest wording.** The service never calls a file "compliant" and says what it could not check. Several
  competitors guarantee "compliance" from machine checks, which the ADA rule does not recognise as proof.
- **Nothing on the page changes.** Tags, fonts and text maps are added without moving a letter, and the proof is
  in each client report. Tools that rebuild the file can shift layout.
- **Repeated pictures, Word's joined letters, read-aloud check.** A city seal is described once per batch; Word's
  "ti" is read as "ti"; the reviewer reads the file the way a screen reader will before approving.
- **Free checker and plain-language guides** that a clerk can use before buying anything.

## Where it is weaker or missing

| Gap | Who has it | Ours to build? |
|---|---|---|
| Finding every PDF on a town's website and sorting them (agendas, forms, archives) before any fixing | Code for America ASAP PDF, Siteimprove | **Yes**: a site inventory from a list of links or a sitemap, with the free checker's score and the archive exception date for each file. **Done**: `a11y-engine crawl` finds every PDF from the site's address alone, including CivicPlus links without `.pdf`, and turns the list into batches (ADR 21). |
| Word, Excel and PowerPoint files | TabNav, accessiBe | **Word: done** (2026-12-21, [ADR 22](decisions/0022-word-files.md)): a .docx is checked and fixed, and the client gets the fixed Word file and a tagged PDF made from it. Excel and PowerPoint later. |
| An accessible web page (HTML) version of each PDF | EqualWeb, Code for America summaries | Later; the PDF itself is what the rule covers. |
| A conformance report in VPAT style per file | WebAbility, Allyant | Partly: the client report lists what was fixed and what still fails. A one-page summary that a town can file is a small addition (backlog). |
| Brand, references, government contracts (GSA schedule, FedRAMP) | Equidox, Allyant, Level Access | No: the owner's job, after first pilots. |
| Price published on the site, free first file | TabNav ($1 to $2 a page, first file free) | No: pricing is the owner's decision (the engine's price is a placeholder). |
| Support in other languages for alt text and scans | accessiBe | OCR reads Spanish and English; more languages later. |

## What this means for pricing and pitch (for the owner to decide)

- Automatic-only services sell at $0.30 to $2 a page; services with people at $4 to $13 a page for normal pages.
  A service with machine speed and a person's check sits between them.
- The pitch that no competitor page makes: "every file is checked by a person, and we publish how often the
  machine is wrong". Avoid the word "compliant" and any guarantee of compliance.
