import type { Metadata } from "next";

import { LegalArticle } from "@/components/legal/LegalArticle";
import { AI_DRAFTS } from "@/content/service";
import { AUTHOR, CONTACT_EMAIL, SITE_NAME, SITE_URL } from "@/lib/site";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "Privacy policy",
  description:
    "What Readable PDFs does with your files and personal information, how long it is kept and how to have it deleted.",
  alternates: { canonical: "/privacy" },
};

const mail = <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>;

export default function Page() {
  return (
    <LegalArticle
      title="Privacy policy"
      summary="What happens to your files and your details, in plain words."
      updated="2026-12-23"
      sections={[
        {
          id: "short-version",
          title: "The short version",
          body: (
            <>
              <ul>
                <li>
                  <strong>The free checker never uploads your file.</strong> It runs in your own browser.
                </li>
                <li>
                  <strong>Files you send us to fix are used only to fix them,</strong> then deleted.
                </li>
                {AI_DRAFTS ? (
                  <li>
                    <strong>AI helps with picture descriptions.</strong> Pictures from your files are sent to
                    Anthropic to draft a description, and a person checks every one. Tell us if you don&apos;t
                    want this and we&apos;ll write them ourselves.
                  </li>
                ) : (
                  <li>
                    <strong>We don&apos;t send your files to an AI company.</strong> The fixing software runs
                    on our own computer, and a person writes or checks every picture description.
                  </li>
                )}
                <li>
                  <strong>No tracking.</strong> This site has no cookies, analytics or ads.
                </li>
              </ul>
            </>
          ),
        },
        {
          id: "who-we-are",
          title: "Who we are",
          body: (
            <>
              <p>
                {SITE_NAME} is run by {AUTHOR}, who decides how personal information is used and is the person
                in charge of it. Write to {mail} about anything on this page. We give a postal address on
                request.
              </p>
            </>
          ),
        },
        {
          id: "free-checker",
          title: "The free checker",
          body: (
            <>
              <p>
                Your browser reads the PDF and makes the report on your device. We never receive the file, its
                name, its text or the result, and the page&apos;s security settings block it from sending the
                file anywhere.
              </p>
              <p>
                The site saves one setting in your browser: whether you turned on &ldquo;Reduce motion&rdquo;.
                It is never sent to us.
              </p>
              <p>
                Cloudflare, which hosts this site, handles basic technical details of each visit, such as your
                IP address and browser type, to deliver the pages and stop abuse.
              </p>
            </>
          ),
        },
        {
          id: "files-you-send",
          title: "Files you send us to fix",
          body: (
            <>
              <p>
                When you email us, we receive your name, email address, message and the files you attach. If
                you send a web address instead, we download the public files you point to.
              </p>
              <p>
                We use them to give you a price, fix the files, review them, return them and send an invoice.
                The fixing software opens each file in an isolated environment with no open internet access.
                We don&apos;t sell your files, use them for advertising, show them to other clients or train
                software with them.
              </p>
            </>
          ),
        },
        {
          id: "how-long",
          title: "How long we keep things",
          body: (
            <>
              <ul>
                <li>
                  <strong>Files inside the fixing software:</strong> deleted within 14 days after they are
                  loaded.
                </li>
                <li>
                  <strong>Emails with your files attached, and any other copies:</strong> deleted within 30
                  days after we deliver the work, or after you decide not to go ahead.
                </li>
                <li>
                  <strong>Other emails:</strong> up to 1 year after our last contact.
                </li>
                <li>
                  <strong>Invoices and payment records:</strong> as long as tax law requires.
                </li>
              </ul>
              <p>Ask us to delete your files sooner and we will.</p>
            </>
          ),
        },
        {
          id: "who-else",
          title: "Who else handles your information",
          body: (
            <>
              <ul>
                <li>
                  <strong>Cloudflare, Inc.</strong> (United States) hosts this site and forwards email sent to
                  our address.
                </li>
                <li>
                  <strong>Google LLC</strong> (United States) provides the mailbox where your emails and
                  attachments arrive.
                </li>
                {AI_DRAFTS && (
                  <li>
                    <strong>Anthropic, PBC</strong> (United States) receives pictures from your files, the
                    words near them and, when the reading order is unclear, a page, to draft descriptions and
                    check the order. Its business terms say it doesn&apos;t train its models on them.
                  </li>
                )}
              </ul>
              <p>
                Their servers can be in the United States or other countries, so what you email us may be
                stored outside your country. If your files can&apos;t travel that way, tell us before you send
                them.
              </p>
              <p>
                Your bank or payment provider handles the payment itself. We share information with anyone
                else only if the law requires it.
              </p>
            </>
          ),
        },
        {
          id: "people-in-files",
          title: "Personal information inside your files",
          body: (
            <>
              <p>
                Your PDFs may name other people, for example in meeting minutes. You decide what to send and
                why. We handle that information only to do the work you asked for.
              </p>
              <p>
                Please don&apos;t send files with medical records, government ID numbers, bank details or
                other sensitive information. The service is meant for documents you publish.
              </p>
            </>
          ),
        },
        {
          id: "your-rights",
          title: "Your rights",
          body: (
            <>
              <p>
                You can ask for a copy of the information we hold about you, or ask us to correct it, delete
                it or stop using it. Write to {mail}. We answer within 10 days.
              </p>
              <p>
                If our answer doesn&apos;t satisfy you, you can complain to the data protection authority
                where you live.
              </p>
            </>
          ),
        },
        {
          id: "security",
          title: "Security",
          body: (
            <>
              <p>
                Files are fixed in an isolated environment with limits on what each one can do. No system is
                perfectly secure. If something goes wrong with your files or details, we&apos;ll tell you, and
                the authorities when the law requires it.
              </p>
            </>
          ),
        },
        {
          id: "children",
          title: "Children",
          body: (
            <>
              <p>
                The service is for organizations and adults. We don&apos;t knowingly collect information from
                children under 14.
              </p>
            </>
          ),
        },
        {
          id: "changes",
          title: "Changes",
          body: (
            <>
              <p>
                When this policy changes, the date at the top changes too. If a change affects files you have
                already sent, we&apos;ll tell you first.
              </p>
            </>
          ),
        },
      ]}
    />
  );
}
