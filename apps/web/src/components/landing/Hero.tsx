export function Hero() {
  return (
    <section className="relative overflow-hidden">
      <div
        aria-hidden="true"
        className="glow pointer-events-none absolute -top-40 right-[-10%] h-[36rem] w-[36rem] opacity-70"
      />
      <div className="container-x relative grid gap-10 pt-16 pb-14 sm:pt-24 lg:grid-cols-[1.4fr_1fr] lg:items-end">
        <div>
          <p className="eyebrow">Free PDF accessibility checker</p>
          <h1 className="mt-5 max-w-[15ch] text-[clamp(2.4rem,7vw,4.75rem)] leading-[1.02] font-semibold">
            Hear your PDF the way a screen reader does.
          </h1>
          <p className="mt-6 max-w-[52ch] text-lg leading-relaxed text-muted">
            Run 25 automated checks in your browser and get each problem explained in plain words, with what
            it would take to fix it. The file never leaves your device.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <a href="#check" className="btn btn-primary">
              Check a PDF
            </a>
            <a href="#how" className="btn btn-ghost">
              See how tags work
            </a>
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-[12px] border border-line bg-line text-sm">
          {[
            ["Runs", "in your browser"],
            ["Uploads", "none"],
            ["Checks", "25 per file"],
            ["Cost", "free"],
          ].map(([k, v]) => (
            <div key={k} className="bg-surface p-4">
              <dt className="font-mono text-xs text-muted uppercase">{k}</dt>
              <dd className="mt-1 text-base">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
