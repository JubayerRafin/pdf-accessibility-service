import type { MDXComponents } from "mdx/types";
import { Children, type ReactNode } from "react";

import { Checker } from "@/components/checker/Checker";
import { Toc } from "@/components/guide/Toc";
import { Fill, Planned } from "@/components/legal/LegalArticle";

const text = (n: ReactNode): string =>
  Children.toArray(n)
    .map((c) => (typeof c === "string" || typeof c === "number" ? String(c) : ""))
    .join("");
const slug = (n: ReactNode) =>
  text(n)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");

export function useMDXComponents(components: MDXComponents): MDXComponents {
  return {
    Checker,
    Toc,
    Fill,
    Planned,
    h2: ({ children }) => <h2 id={slug(children)}>{children}</h2>,
    h3: ({ children }) => <h3 id={slug(children)}>{children}</h3>,
    ...components,
  };
}
