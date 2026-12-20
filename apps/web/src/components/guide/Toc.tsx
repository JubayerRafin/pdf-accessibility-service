export function Toc({ items }: { items: { id: string; label: string }[] }) {
  return (
    <nav aria-label="On this page" className="not-prose rounded-[12px] border border-line p-4 text-sm">
      <p className="font-mono text-xs text-muted uppercase">On this page</p>
      <ol className="mt-2 space-y-1">
        {items.map((i) => (
          <li key={i.id}>
            <a
              className="inline-block py-1 text-muted underline-offset-4 hover:text-text hover:underline"
              href={`#${i.id}`}
            >
              {i.label}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
