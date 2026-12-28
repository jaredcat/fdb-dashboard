import React, { useEffect, useState } from "react";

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
  return (
    <>
      {text.split(/(https?:\/\/[^\s<>"']+)/g).map((part, index) => {
        if (index % 2 === 0)
          return <React.Fragment key={index}>{part}</React.Fragment>;
        let end = part.length;
        while (end > 0 && ".,;:!?)]".includes(part.charAt(end - 1))) end--;
        return (
          <React.Fragment key={index}>
            <External href={part.slice(0, end)}>{part.slice(0, end)}</External>
            {part.slice(end)}
          </React.Fragment>
        );
      })}
    </>
  );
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
  if (state === "copied") shown = "Copied";
  else if (state === "failed") shown = "Could not copy";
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
