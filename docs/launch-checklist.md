# Launch checklist: the steps only the owner can take

Updated 2026-12-23 for the pilot ([decision 25](decisions/0025-pilot-from-the-owners-pc.md)). The website, prices,
privacy policy and terms are live at readablepdfs.com.

## Before the first client

1. **Test the email.** Write to hello@readablepdfs.com from another address and check that it arrives.
2. **Set up the engine on your PC:** [run-on-your-pc.md](run-on-your-pc.md). Installing WSL 2 and Docker Desktop
   needs your administrator rights, a restart and your agreement to Docker's terms.
3. **Fix one test file** from start to finish, and compare it with the original.
4. **Check the legal pages.** They name you, but no country, address or
   registration yet: add the country whose law applies (in `terms/page.tsx`) and tell clients in each quote. Have someone who knows the law read them before a large contract. Add your business name and
   registration number if you register one.
5. **Choose how you get paid** and ask the tax office what you must register.

## When you want it

- **Drafted picture descriptions:** switch on the Claude API in the order given in
  [run-on-your-pc.md](run-on-your-pc.md#picture-descriptions-drafted-by-claude-optional).
- **A server instead of your PC,** when jobs overlap or clients should upload by themselves:
  [deploy-hetzner.md](deploy-hetzner.md). Change the privacy policy first (who hosts the files), then the pricing
  page's answer about how files are sent.
- **"Your files are ready" messages:** [runbook](runbook.md#messages-when-a-batch-is-done).
- **New prices:** edit `apps/web/src/content/pricing.ts`, run `pnpm --filter web pricing:check`, update the free-file
  line in the terms if it changed (a test compares them), and publish the site.

## Optional checks that cost a little

- **Picture description quality with your key:** `eval/scripts/alt_text_eval.py` grades drafted descriptions
  (about 2 US dollars for the test set).
