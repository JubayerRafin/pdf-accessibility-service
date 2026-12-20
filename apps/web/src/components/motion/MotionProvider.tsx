"use client";

import type Lenis from "lenis";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { initialReduce, STORAGE_KEY } from "@/lib/motion/preference";

interface MotionState {
  reduce: boolean;
  setReduce: (v: boolean) => void;
  lenis: Lenis | null;
}

const Ctx = createContext<MotionState>({ reduce: false, setReduce: () => {}, lenis: null });
export const useMotionPref = () => useContext(Ctx);

export function MotionProvider({ children }: { children: ReactNode }) {
  const [reduce, setReduceState] = useState(false);
  const [lenis, setLenis] = useState<Lenis | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read the saved choice once, after hydration
    setReduceState(initialReduce());
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => {
      if (window.localStorage.getItem(STORAGE_KEY) === null) setReduceState(mq.matches);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const setReduce = useCallback((v: boolean) => {
    setReduceState(v);
    try {
      window.localStorage.setItem(STORAGE_KEY, v ? "1" : "0");
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }, []);

  useEffect(() => {
    document.documentElement.dataset.motion = reduce ? "reduce" : "full";
    if (reduce) return;
    // Smooth scroll only with full motion. Anchors keep the skip link and in-page links working;
    // keyboard scrolling stays native.
    let instance: Lenis | null = null;
    let cancelled = false;
    // Load smooth scrolling on the first sign that someone is about to scroll or interact, so
    // it never competes with the first paint and visitors who don't scroll never download it.
    const events = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    const load = () => {
      stopListening();
      void import("lenis").then(({ default: LenisCtor }) => {
        if (cancelled) return;
        instance = new LenisCtor({ anchors: true, autoRaf: true, lerp: 0.12 });
        setLenis(instance);
      });
    };
    const stopListening = () => events.forEach((e) => window.removeEventListener(e, load));
    events.forEach((e) => window.addEventListener(e, load, { passive: true }));
    return () => {
      cancelled = true;
      stopListening();
      instance?.destroy();
      setLenis(null);
    };
  }, [reduce]);

  return <Ctx.Provider value={{ reduce, setReduce, lenis }}>{children}</Ctx.Provider>;
}
