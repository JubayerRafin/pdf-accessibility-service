# Run the fix engine on your own computer

For the pilot, the website is on Cloudflare and the engine runs on the owner's Windows PC. Clients email their
files; nobody outside can open the engine. It needs 16 GB of memory and about 25 GB of free disk.

## Set up, once

1. **Install WSL 2** (the Linux part of Windows that Docker uses). Open PowerShell as administrator, run
   `wsl --install --no-distribution`, then restart the computer.
2. **Install Docker Desktop** from docker.com, open it and accept its terms. Wait until it says it is running.
3. **Start the engine.** In this project's folder:

   ```powershell
   deploy\pc.cmd start
   ```

   Type it with `.cmd`. Without it, Windows says "running scripts is disabled on this system".

   The first start downloads and builds everything, which can take an hour or more. Later starts take about a
   minute. It makes `deploy/.env` with random passwords; that file is private and never committed.

## Each job

| Step | What to do |
|---|---|
| 1. Start | Open Docker Desktop, then `deploy\pc.cmd start` |
| 2. Add the client, once | `deploy\pc.cmd client "Riverside Library"` prints a link. Open it on this computer and save it as a bookmark |
| 3. Add the files | On the page that opens, upload the PDFs or Word files (up to 50 at a time) |
| 4. Review | `deploy\pc.cmd review` opens the review page and copies the password. Check each file, write the picture descriptions, approve. If a heading is joined to the paragraph below it, choose **Split** beside it in step 1 |
| 5. Deliver | Back on the client's page, download the ZIP and email it to the client with the reports |
| 6. Tidy up | Delete the email attachments and other copies within 30 days after delivery |

`deploy\pc.cmd stop` turns everything off. `deploy\pc.cmd status` shows what is running.

## Deleting files

The engine deletes each file 7 days after you add it, but only while it is running. The privacy policy promises
14 days, so after adding files, **start the engine at least once in the second week**, or run `deploy\pc.cmd clean`.

## Picture descriptions drafted by Claude (optional)

Order matters, because the privacy policy says what happens to clients' files:

1. Set `AI_DRAFTS` to `true` in `apps/web/src/content/service.ts`, commit, and publish the site
   ([deploy-cloudflare.md](deploy-cloudflare.md)). The policy then names Anthropic.
2. Paste the key after `ANTHROPIC_API_KEY=` in `deploy/.env`. Never put it in a chat, an email or a commit.
3. Run `deploy\pc.cmd start` again.

The script refuses to start with a key while `AI_DRAFTS` is `false`. Files already accepted under the old policy
should be finished without the key. Spending stops at 1 US dollar per file and 5 per day; also set a monthly limit
in the Claude Console.

## Why it is built this way

Files from strangers can be hostile. The engine opens each one inside a container with no way to the internet and
hard limits on memory and time ([security.md](security.md)), which needs Linux; that is why it runs in Docker and
not straight on Windows. All addresses answer on this computer only. CI starts the same script and sends a file
through it on every change.
