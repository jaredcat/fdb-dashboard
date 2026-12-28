// Remembers an unfinished setup across the mailbox provider's redirect.
const key = (slug: string) => `fdb-setup:${slug}`;

export function isSetupOpen(slug: string) {
  try {
    return localStorage.getItem(key(slug)) === "mailbox";
  } catch {
    return false;
  }
}

export function rememberSetup(slug: string, isOpen: boolean) {
  try {
    if (isOpen) localStorage.setItem(key(slug), "mailbox");
    else localStorage.removeItem(key(slug));
  } catch {
    // Without storage, the mailbox can still be connected from Settings.
  }
}
