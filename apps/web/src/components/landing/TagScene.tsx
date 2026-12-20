"use client";

import { useEffect, useRef } from "react";

import { useMotionPref } from "@/components/motion/MotionProvider";

const ALT = "Bar chart: library visits rose every year, reaching 360,000.";

const BLOCKS = [
  { tag: "H1", x: 36, y: 40, w: 250, h: 30, n: 1 },
  { tag: "P", x: 36, y: 84, w: 328, h: 50, n: 2 },
  { tag: "Figure", x: 36, y: 148, w: 328, h: 136, n: 3 },
  { tag: "H2", x: 36, y: 350, w: 170, h: 24, n: 4 },
  { tag: "P", x: 36, y: 386, w: 328, h: 50, n: 5 },
];

const STEPS = [
  {
    k: "01",
    title: "Tags say what each part is",
    body: "Every block on the page gets a hidden label: heading, paragraph, figure. A screen reader announces them and lets people jump between headings.",
  },
  {
    k: "02",
    title: "Reading order decides what comes next",
    body: "The tags are read in a set order. Get it wrong and a two-column page is read straight across, mixing sentences from both columns.",
  },
  {
    k: "03",
    title: "Pictures get words",
    body: `A chart is silent unless it has a description. For this one: "${ALT}"`,
  },
];

/** Signature scene: tags outline themselves as you scroll, then reading-order numbers appear,
 *  then the alt text types itself. The SVG is decoration (aria-hidden); the steps carry the
 *  same information as text, visible without any animation. */
export function TagScene() {
  const root = useRef<HTMLDivElement>(null);
  const { reduce, lenis } = useMotionPref();

  useEffect(() => {
    if (reduce || !root.current) return;
    let revert: (() => void) | undefined;
    let cancelled = false;
    // GSAP loads only when the scene comes near the viewport, so it never weighs on first load.
    const start = async () => {
      const [{ gsap }, { ScrollTrigger }] = await Promise.all([import("gsap"), import("gsap/ScrollTrigger")]);
      if (cancelled || !root.current) return;
      gsap.registerPlugin(ScrollTrigger);
      if (lenis) lenis.on("scroll", ScrollTrigger.update);
      const ctx = gsap.context(() => {
        const q = gsap.utils.selector(root);
        const tl = gsap.timeline({
          defaults: { ease: "none" },
          scrollTrigger: { trigger: q("[data-steps]")[0], start: "top 75%", end: "bottom 70%", scrub: 0.6 },
        });
        tl.from(q("[data-outline]"), {
          opacity: 0,
          scale: 0.96,
          transformOrigin: "50% 50%",
          stagger: 0.15,
          duration: 0.5,
        })
          .from(q("[data-chip]"), { opacity: 0, y: 6, stagger: 0.15, duration: 0.4 }, "<0.1")
          .from(
            q("[data-order]"),
            { opacity: 0, scale: 0.4, transformOrigin: "50% 50%", stagger: 0.18, duration: 0.4 },
            "+=0.3",
          )
          .from(q("[data-altbox]"), { opacity: 0, y: 10, duration: 0.3 }, "+=0.3")
          .from(q("[data-char]"), { opacity: 0, stagger: 0.012, duration: 0.05 });
        gsap.utils.toArray<HTMLElement>(q("[data-step]")).forEach((el) => {
          gsap.from(el, {
            y: 24,
            scrollTrigger: { trigger: el, start: "top 85%", end: "top 55%", scrub: 0.4 },
          });
        });
      }, root);
      revert = () => ctx.revert();
    };
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          io.disconnect();
          void start();
        }
      },
      { rootMargin: "400px 0px" },
    );
    io.observe(root.current);
    return () => {
      cancelled = true;
      io.disconnect();
      revert?.();
    };
  }, [reduce, lenis]);

  return (
    <section id="how" aria-labelledby="how-title" className="container-x mt-28 scroll-mt-24" ref={root}>
      <p className="eyebrow">How a screen reader sees a PDF</p>
      <h2 id="how-title" className="mt-3 max-w-[20ch] text-3xl font-semibold sm:text-4xl">
        A good PDF carries a second, hidden version of the page.
      </h2>
      <div className="mt-10 grid gap-8 md:grid-cols-2 md:gap-14">
        <div className="sticky top-[4.5rem] z-10 -mx-4 bg-bg/95 px-4 py-3 md:top-28 md:mx-0 md:self-start md:bg-transparent md:p-0">
          <svg
            viewBox="0 0 400 520"
            className="mx-auto h-[38vh] w-auto max-w-full md:h-auto md:w-full"
            aria-hidden="true"
          >
            <rect x="12" y="12" width="376" height="496" rx="10" fill="#0E1630" stroke="#1C2852" />
            {/* page content */}
            <rect x="44" y="47" width="190" height="16" rx="3" fill="#EAF1FF" opacity="0.9" />
            {[92, 106, 120].map((y, i) => (
              <rect
                key={y}
                x="44"
                y={y}
                width={i === 2 ? 210 : 310}
                height="7"
                rx="2"
                fill="#9AA8C7"
                opacity="0.6"
              />
            ))}
            <rect x="44" y="156" width="312" height="120" rx="6" fill="#131D3D" />
            {[0.35, 0.5, 0.7, 0.95].map((v, i) => (
              <rect
                key={i}
                x={74 + i * 70}
                y={262 - v * 92}
                width="40"
                height={v * 92}
                rx="3"
                fill="#3B82F6"
                opacity={0.55 + i * 0.12}
              />
            ))}
            <rect x="44" y="356" width="130" height="13" rx="3" fill="#EAF1FF" opacity="0.85" />
            {[394, 408, 422].map((y, i) => (
              <rect
                key={y}
                x="44"
                y={y}
                width={i === 2 ? 160 : 310}
                height="7"
                rx="2"
                fill="#9AA8C7"
                opacity="0.6"
              />
            ))}
            {/* tag outlines and labels */}
            {BLOCKS.map((b, i) => (
              <g key={i}>
                <rect
                  data-outline
                  x={b.x}
                  y={b.y}
                  width={b.w}
                  height={b.h}
                  rx="5"
                  fill="none"
                  stroke="#22D3EE"
                  strokeWidth="1.5"
                />
                <g data-chip>
                  <rect
                    x={b.x + b.w - (b.tag.length * 7 + 14)}
                    y={b.y - 9}
                    width={b.tag.length * 7 + 12}
                    height="16"
                    rx="4"
                    fill="#22D3EE"
                  />
                  <text
                    x={b.x + b.w - (b.tag.length * 7 + 8)}
                    y={b.y + 3}
                    fontSize="10"
                    fontFamily="monospace"
                    fill="#070B18"
                  >
                    {b.tag}
                  </text>
                </g>
                <g data-order>
                  <circle cx={b.x - 2} cy={b.y + 2} r="11" fill="#2563EB" />
                  <text
                    x={b.x - 2}
                    y={b.y + 6}
                    fontSize="11"
                    textAnchor="middle"
                    fill="#fff"
                    fontFamily="monospace"
                  >
                    {b.n}
                  </text>
                </g>
              </g>
            ))}
            {/* alt text */}
            <g data-altbox>
              <rect x="36" y="294" width="328" height="44" rx="6" fill="#070B18" stroke="#1C2852" />
              <text x="48" y="312" fontSize="9" fontFamily="monospace" fill="#22D3EE">
                Alt
              </text>
              <text x="48" y="327" fontSize="10" fill="#EAF1FF">
                {ALT.split("").map((ch, i) => (
                  <tspan key={i} data-char>
                    {ch}
                  </tspan>
                ))}
              </text>
            </g>
          </svg>
        </div>
        <ol data-steps className="space-y-6 md:space-y-0">
          {STEPS.map((s) => (
            <li key={s.k} data-step className="flex flex-col justify-center md:min-h-[70vh]">
              <span className="font-mono text-sm text-accent">{s.k}</span>
              <h3 className="mt-2 text-2xl font-semibold">{s.title}</h3>
              <p className="mt-3 max-w-[46ch] leading-relaxed text-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
