"use client";

import { animate } from "motion/react";
import { useEffect, useRef } from "react";

import { useMotionPref } from "@/components/motion/MotionProvider";

/** Counts up to the score. The number is aria-hidden; the summary sentence carries it for screen readers. */
export function ScoreCounter({ value }: { value: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const { reduce } = useMotionPref();
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (reduce) {
      el.textContent = String(value);
      return;
    }
    const controls = animate(0, value, {
      duration: 0.9,
      ease: [0.22, 1, 0.36, 1],
      onUpdate: (v) => (el.textContent = String(Math.round(v))),
    });
    return () => controls.stop();
  }, [value, reduce]);
  return (
    <span
      ref={ref}
      aria-hidden="true"
      className="font-mono text-7xl leading-none font-semibold tabular-nums sm:text-8xl"
    >
      {value}
    </span>
  );
}
