import { useState } from "react";

import { t } from "../lib/i18n";
import type { ProfileSaved } from "../lib/types";
import { MailboxSettings } from "./mailbox";
import { ProfileForm } from "./settings";

export function Wizard({
  base,
  isConfigured,
  email,
  demo,
  expired,
  saved,
  changed,
  finish,
}: Readonly<{
  base: string;
  isConfigured: boolean;
  email: string;
  demo: boolean;
  expired: () => Promise<void>;
  saved: (result: ProfileSaved) => Promise<void>;
  changed: () => Promise<void>;
  finish: () => void;
}>) {
  const [chosen, setChosen] = useState<"profile" | "mailbox">("mailbox");
  const [isConnected, setConnected] = useState(false);
  const step = isConfigured ? chosen : "profile";
  return (
    <>
      <ol className="steps" aria-label={t("wizard.steps")}>
        <li>
          <button
            type="button"
            aria-current={step === "profile" ? "step" : undefined}
            onClick={() => {
              setChosen("profile");
            }}
          >
            {t("wizard.details")}
          </button>
        </li>
        <li>
          <button
            type="button"
            disabled={!isConfigured}
            aria-current={step === "mailbox" ? "step" : undefined}
            onClick={() => {
              setChosen("mailbox");
            }}
          >
            {t("wizard.mailbox")}
          </button>
        </li>
      </ol>
      {step === "profile" ? (
        <ProfileForm
          base={base}
          expired={expired}
          saved={async (result) => {
            await saved(result);
            setChosen("mailbox");
          }}
        />
      ) : (
        <>
          <MailboxSettings
            base={base}
            email={email}
            demo={demo}
            expired={expired}
            changed={changed}
            report={setConnected}
          />
          <div className="buttons wizard-actions">
            <p className="muted">
              {t(isConnected ? "wizard.ready" : "wizard.later")}
            </p>
            <button
              type="button"
              className={isConnected ? "primary" : ""}
              onClick={finish}
            >
              {t(isConnected ? "wizard.go" : "wizard.skip")}
            </button>
          </div>
        </>
      )}
    </>
  );
}
