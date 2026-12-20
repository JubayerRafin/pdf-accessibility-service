import { DISCLAIMER } from "@/lib/checker/disclaimer";

export function Footer() {
  return (
    <footer className="mt-24 border-t border-line/70">
      <div className="container-x grid gap-6 py-10 text-sm text-muted md:grid-cols-[2fr_1fr]">
        <p className="max-w-prose">{DISCLAIMER}</p>
        <p className="md:text-right">
          Built by MD Jubayer Hossain.{" "}
          <a
            className="underline underline-offset-4 hover:text-text"
            href="https://github.com/JubayerRafin/pdf-accessibility-service"
          >
            Source on GitHub
          </a>
        </p>
      </div>
    </footer>
  );
}
