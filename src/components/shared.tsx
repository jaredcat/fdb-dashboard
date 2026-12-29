import React, { useEffect, useState } from "react";

import { t } from "../lib/i18n";

export function safe(url: string) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:"
      ? parsed.href
      : "";
  } catch {
    return "";
  }
}

export function keyed<T>(
  items: T[],
  content: (item: T) => (string | number | boolean | undefined)[],
) {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const id = JSON.stringify(content(item));
    const count = seen.get(id) ?? 0;
    seen.set(id, count + 1);
    return { item, key: `${String(count)}:${id}` };
  });
}

export function External({
  href,
  children,
  className,
}: Readonly<{
  href: string;
  children: React.ReactNode;
  className?: string;
}>) {
  const url = safe(href);
  if (!url) return null;
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className={className}
    >
      {children}
    </a>
  );
}

export function LinkedText({ text }: Readonly<{ text: string }>) {
  const nodes: React.ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(/https?:\/\/[^\s<>"']+/g)) {
    const part = match[0];
    let end = part.length;
    while (end > 0 && ".,;:!?)]".includes(part.charAt(end - 1))) end--;
    const url = part.slice(0, end);
    nodes.push(
      text.slice(start, match.index),
      <External key={match.index} href={url}>
        {url}
      </External>,
    );
    start = match.index + end;
  }
  nodes.push(text.slice(start));
  return <>{nodes}</>;
}

export function CopyButton({
  text,
  label,
}: Readonly<{ text: string; label: string }>) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const timer = globalThis.setTimeout(() => {
      setState("idle");
    }, 2500);
    return () => {
      globalThis.clearTimeout(timer);
    };
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  let shown = label;
  if (state === "copied") shown = t("copy.copied");
  else if (state === "failed") shown = t("copy.failed");
  return (
    <button
      type="button"
      aria-live="polite"
      onClick={() => {
        void copy();
      }}
    >
      {shown}
    </button>
  );
}
