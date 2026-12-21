# Launch checklist: the steps only the owner can take

Everything else is built, tested in CI and measured (see the README). These steps need the owner's accounts,
money or decisions, so the code leaves them alone. Nothing here has to happen in this order except 1 before 2.

1. **Domain.** Buy the name you choose and point its A (and AAAA) record at the server's address.
2. **Server.** Rent one CPU server (Hetzner CX33 was the plan: 4 vCPU, 8 GB) and follow
   [deploy-hetzner.md](deploy-hetzner.md), "First setup": copy `deploy/.env.example` to `deploy/.env`, fill in the
   domain and three random values from `openssl rand -hex 32`, and start the stack. The secrets stay on the
   server; never paste them into a chat or a ticket.
3. **Claude key (optional).** For drafted picture descriptions, put `ANTHROPIC_API_KEY` and
   `CLAUDE_PROXY=http://egress:3128` in `deploy/.env` on the server and start with `--profile claude`. Spending
   is capped per file and per day (`CLAUDE_MAX_USD_PER_FILE`, `CLAUDE_MAX_USD_PER_DAY`); also set a monthly
   limit in the Claude Console. Without a key, the reviewer writes the descriptions.
4. **Mail service (optional).** For "your files are ready" messages, choose a mail service with SMTP, let it
   verify your sending domain, set `SMTP_*` in `deploy/.env`, and check it with
   `a11y-engine notice-test you@example.org` ([runbook](runbook.md#messages-when-a-batch-is-done)). Then give
   each client an address with `a11y-engine pilot email <id> <address>`.
5. **Privacy policy and terms.** Decide the business details (the name clients see, a contact address, how long
   files are kept, which law applies). The drafts in the open privacy-and-terms pull request are then finished
   and published.
6. **Payments and prices.** Choose the payment provider and the prices when you are ready to take paid
   orders.
7. **First clients.** Create each pilot's access link with `a11y-engine pilot add "Name"` and send it privately,
   and send the outreach messages that were drafted for you.
8. **Review.** You (or someone you trust) approve each fixed file in `/review` before a client can download it.
   For a second lock on the console, add basic auth on `/review` in `deploy/Caddyfile`.

## Optional checks that cost a little

- **Picture description quality with your key:** `eval/scripts/alt_text_eval.py` grades drafted descriptions
  (about 2 US dollars for the test set).
