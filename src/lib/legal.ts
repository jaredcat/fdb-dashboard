import { useEffect, useState } from "react";

import { api } from "./api";
import type { LegalInfo } from "./types";

export type LegalPage = "privacy" | "terms";
export const legalPages: LegalPage[] = ["privacy", "terms"];
export const legalPaths = { privacy: "/privacy", terms: "/terms" } as const;

export const upstreamPolicy =
  "https://github.com/gary23w/f-ck_data_brokers/blob/main/policy.md";

const unknown: LegalInfo = { operator_name: "", contact_email: "", taken: [] };
const cache: { info?: Promise<LegalInfo>; known?: LegalInfo } = {};

async function fetchLegal() {
  try {
    cache.known = await api<LegalInfo>("/api/legal");
    return cache.known;
  } catch {
    delete cache.info;
    return unknown;
  }
}

/**
Forget the contact details after an administrator changes them.
*/
export function forgetLegal() {
  delete cache.info;
  delete cache.known;
}

/**
Public contact details for the privacy and terms pages.
*/
export function useLegal(): LegalInfo | undefined {
  const [info, setInfo] = useState<LegalInfo | undefined>(cache.known);
  useEffect(() => {
    let isCurrent = true;
    cache.info ??= fetchLegal();
    const pending = cache.info;
    async function load() {
      const result = await pending;
      if (isCurrent) setInfo(result);
    }
    void load();
    return () => {
      isCurrent = false;
    };
  }, []);
  return info;
}

export function offeredPages(info: LegalInfo | undefined) {
  return legalPages.filter((page) => !info?.taken.includes(page));
}
