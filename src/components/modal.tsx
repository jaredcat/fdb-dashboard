import React, { useEffect, useRef } from "react";

import { t } from "../lib/i18n";

export function Modal({
  title,
  close,
  children,
}: Readonly<{
  title: string;
  close: () => void;
  children: React.ReactNode;
}>) {
  const reference = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = reference.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={reference}
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      aria-labelledby="dialog-title"
    >
      <div className="dialog-head">
        <h2 id="dialog-title">{title}</h2>
        <button
          type="button"
          className="quiet"
          onClick={close}
          aria-label={t("dialog.close")}
        >
          {t("app.close")}
        </button>
      </div>
      {children}
    </dialog>
  );
}
