"use client";

import * as Accordion from "@radix-ui/react-accordion";
import { motion } from "motion/react";

import { useMotionPref } from "@/components/motion/MotionProvider";
import type { CheckResult } from "@/lib/checker/types";

import { STATUS_WORD, StatusIcon } from "./StatusIcon";

export function CheckList({
  title,
  checks,
  startIndex = 0,
  level = 4,
}: {
  title: string;
  checks: CheckResult[];
  startIndex?: number;
  level?: 3 | 4;
}) {
  const { reduce } = useMotionPref();
  const Title = `h${level}` as const;
  if (!checks.length) return null;
  return (
    <section aria-label={title} className="mt-8">
      <Title className="mb-3 text-sm font-semibold tracking-wide text-muted uppercase">
        {title} <span>({checks.length})</span>
      </Title>
      <Accordion.Root
        type="multiple"
        className="divide-y divide-line overflow-hidden rounded-[6px] border border-line"
      >
        {checks.map((c, i) => (
          <motion.div
            key={c.id}
            initial={reduce ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={
              reduce
                ? { duration: 0 }
                : { duration: 0.3, delay: Math.min((startIndex + i) * 0.035, 0.6), ease: [0.22, 1, 0.36, 1] }
            }
          >
            <Accordion.Item value={c.id} className="bg-surface">
              <Accordion.Header>
                <Accordion.Trigger className="group flex min-h-14 w-full items-start gap-3 px-4 py-3 text-left hover:bg-surface-2">
                  <StatusIcon status={c.status} className="mt-0.5 shrink-0" />
                  <span className="flex-1">
                    <span className="block font-medium">
                      <span className="sr-only">{STATUS_WORD[c.status]}: </span>
                      {c.label}
                    </span>
                    <span className="mt-0.5 block text-sm text-muted">{c.detail}</span>
                  </span>
                  <span className="hidden shrink-0 text-xs text-muted sm:block" aria-hidden="true">
                    {STATUS_WORD[c.status]}
                  </span>
                  <svg
                    aria-hidden="true"
                    width="16"
                    height="16"
                    viewBox="0 0 16 16"
                    className="mt-1 shrink-0 text-subtle transition-transform duration-200 group-data-[state=open]:rotate-180"
                  >
                    <path
                      d="M4 6l4 4 4-4"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      fill="none"
                      strokeLinecap="round"
                    />
                  </svg>
                </Accordion.Trigger>
              </Accordion.Header>
              <Accordion.Content className="px-4 pb-4 pl-11 text-sm leading-relaxed text-muted">
                <p>
                  <strong className="text-text">Why it matters. </strong>
                  {c.why}
                </p>
                <p className="mt-2">
                  <strong className="text-text">How to fix it. </strong>
                  {c.fix}
                </p>
                <p className="mt-2 text-xs text-muted">{c.refs}</p>
              </Accordion.Content>
            </Accordion.Item>
          </motion.div>
        ))}
      </Accordion.Root>
    </section>
  );
}
