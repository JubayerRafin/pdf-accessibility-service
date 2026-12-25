import type { Metadata } from "next";

import { LegalArticle } from "@/components/legal/LegalArticle";
import { AUTHOR, CONTACT_EMAIL, SITE_NAME, SITE_URL } from "@/lib/site";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "Terms of service",
  description: "The terms for the free PDF checker and the PDF fixing service from Readable PDFs.",
  alternates: { canonical: "/terms" },
};

const mail = <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>;

export default function Page() {
  return (
    <LegalArticle
      title="Terms of service"
      summary="The rules for the free checker and for having files fixed. The key point: we find and fix problems, but we can't promise that a file meets a law."
      updated="2026-12-23"
      sections={[
        {
          id: "agreement",
          title: "Who the agreement is with",
          body: (
            <>
              <p>
                These terms are between you and {AUTHOR}, trading as {SITE_NAME}. If you order for an
                organization, you confirm that you may do so. Our <a href="/privacy">privacy policy</a>{" "}
                explains what happens to your files.
              </p>
            </>
          ),
        },
        {
          id: "results",
          title: "What the results mean",
          body: (
            <>
              <ul>
                <li>Automated checks find common problems, not every problem.</li>
                <li>
                  A good score or a fixed file is not a certificate. We don&apos;t promise that a file meets
                  WCAG, PDF/UA, Section 508, the ADA or any other standard or law.
                </li>
                <li>Nothing on this site or in our reports is legal advice.</li>
                <li>
                  Each report says what still needs a person&apos;s decision. Please read it before you
                  publish the file.
                </li>
              </ul>
            </>
          ),
        },
        {
          id: "free-checker",
          title: "The free checker",
          body: (
            <>
              <p>
                You may use the checker and its reports for any lawful purpose, for free. We may change it or
                stop it at any time.
              </p>
            </>
          ),
        },
        {
          id: "ordering",
          title: "How an order works",
          body: (
            <>
              <ol>
                <li>You email your PDFs, or the address of the page they are on.</li>
                <li>
                  We reply with a price, a delivery date and anything we can&apos;t fix. You owe nothing yet.
                </li>
                <li>You accept by email. That is the order.</li>
                <li>We fix the files, a person reviews each one, and we return them with a report.</li>
              </ol>
              <p>We may turn down files that are outside what we can do well.</p>
            </>
          ),
        },
        {
          id: "payment",
          title: "Prices and payment",
          body: (
            <>
              <p>
                Prices are on the <a href="/pricing">pricing page</a>. The price in the quote you accept is
                the one that counts. New clients can have one file of up to 10 pages fixed free, with no duty
                to order more.
              </p>
              <p>
                We invoice in US dollars when we deliver, due within 14 days. The quote says how to pay.
                Prices don&apos;t include taxes that your country may add.
              </p>
            </>
          ),
        },
        {
          id: "problems",
          title: "If something is wrong",
          body: (
            <>
              <p>
                Tell us within 30 days after delivery. If something the report says was fixed is not, we fix
                it again at no charge. If we can&apos;t, you don&apos;t pay for that file, or we refund what
                you paid for it.
              </p>
              <p>
                You can cancel before we start and owe nothing. If you cancel later, you pay only for the
                files already finished.
              </p>
            </>
          ),
        },
        {
          id: "your-files",
          title: "Your files",
          body: (
            <>
              <ul>
                <li>They stay yours. You let us copy and change them only to do the work.</li>
                <li>You confirm that you may share them with us and that they contain nothing unlawful.</li>
                <li>Keep your own originals. We delete our copies and don&apos;t keep backups of them.</li>
              </ul>
            </>
          ),
        },
        {
          id: "fair-use",
          title: "Fair use",
          body: (
            <>
              <p>
                Don&apos;t attack or overload the site, try to reach other people&apos;s files, or present our
                reports as a certificate or an endorsement.
              </p>
            </>
          ),
        },
        {
          id: "liability",
          title: "Limits on what we owe",
          body: (
            <>
              <p>
                As far as the law allows, the checker and the service are provided as they are. We are not
                liable for indirect losses such as lost profits, fines or claims by others. The most we owe
                for an order is what you paid for it, and for the free checker it is 100 US dollars.
              </p>
              <p>
                These limits don&apos;t apply where the law doesn&apos;t allow them, for example for
                intentional harm or gross negligence, or to rights you have as a consumer.
              </p>
            </>
          ),
        },
        {
          id: "law",
          title: "Law and disputes",
          body: (
            <>
              <p>
                The law of the country where {AUTHOR} lives applies and its courts decide disputes, unless the
                law where you live gives you the right to use your own. We name that country in every quote.
                Please write to us first so we can try to sort it out.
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
                We may update these terms and will change the date at the top. An order follows the terms in
                force when you accepted the quote.
              </p>
            </>
          ),
        },
        {
          id: "contact",
          title: "Contact",
          body: (
            <>
              <p>Write to {mail}.</p>
            </>
          ),
        },
      ]}
    />
  );
}
