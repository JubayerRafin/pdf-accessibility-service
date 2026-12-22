"use client";

import { useMotionPref } from "./MotionProvider";

/** A native switch: a button with role="switch" and aria-checked, which is all a screen reader
 *  needs. It replaced the Radix switch and keeps about 5 KB of JavaScript off every page. */
export function ReduceMotionToggle() {
  const { reduce, setReduce } = useMotionPref();
  const state = reduce ? "checked" : "unchecked";
  return (
    <div className="flex items-center gap-2">
      <label htmlFor="reduce-motion" className="cursor-pointer select-none">
        Reduce motion
      </label>
      <button
        id="reduce-motion"
        type="button"
        role="switch"
        aria-checked={reduce}
        data-state={state}
        onClick={() => setReduce(!reduce)}
        className="relative h-7 w-12 shrink-0 cursor-pointer rounded-full border-2 border-white bg-transparent data-[state=checked]:bg-signal"
      >
        <span
          aria-hidden="true"
          data-state={state}
          className="block h-4 w-4 translate-x-1 rounded-full bg-white data-[state=checked]:bg-text transition-transform duration-150 data-[state=checked]:translate-x-6"
        />
      </button>
    </div>
  );
}
