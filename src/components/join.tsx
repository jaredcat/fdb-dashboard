import { useNavigate } from "@tanstack/react-router";
import React, { useEffect, useState } from "react";

import { api } from "../lib/api";
import { t } from "../lib/i18n";
import type { Person } from "../lib/types";
import { LanguageSelect } from "./language-select";
import { LegalLinks } from "./legal";
import { ThemeToggle } from "./theme-toggle";

function AccountForm({
  title,
  intro,
  action,
  initial,
  needsCode = false,
  submit,
}: Readonly<{
  title: string;
  intro: string;
  action: string;
  initial: string;
  needsCode?: boolean;
  submit: (values: {
    code: string;
    username: string;
    password: string;
  }) => Promise<void>;
}>) {
  const [code, setCode] = useState("");
  const [username, setUsername] = useState(initial);
  const [password, setPassword] = useState("");
  const [repeated, setRepeated] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (password !== repeated) {
      setError(t("auth.password_mismatch"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      await submit({ code: code.trim(), username: username.trim(), password });
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="panel login"
      onSubmit={(event) => {
        void send(event);
      }}
    >
      <h1>{title}</h1>
      <p className="muted">{intro}</p>
      {needsCode && (
        <label>
          <span>{t("auth.setup_code")}</span>
          <input
            required
            name="code"
            autoComplete="off"
            spellCheck={false}
            value={code}
            onChange={(event) => {
              setCode(event.target.value);
            }}
          />
        </label>
      )}
      <label>
        <span>{t("auth.username")}</span>
        <input
          required
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={64}
          value={username}
          onChange={(event) => {
            setUsername(event.target.value);
          }}
        />
      </label>
      <label>
        <span>{t("auth.password")}</span>
        <input
          required
          type="password"
          name="password"
          autoComplete="new-password"
          minLength={12}
          value={password}
          onChange={(event) => {
            setPassword(event.target.value);
          }}
        />
        <small className="muted">{t("auth.password_length")}</small>
      </label>
      <label>
        <span>{t("auth.repeat_password")}</span>
        <input
          required
          type="password"
          name="repeat-password"
          autoComplete="new-password"
          value={repeated}
          onChange={(event) => {
            setRepeated(event.target.value);
          }}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {busy ? t("auth.creating_account") : action}
      </button>
    </form>
  );
}

function Page({
  children,
  newTab = false,
}: Readonly<{ children: React.ReactNode; newTab?: boolean }>) {
  return (
    <main className="center with-links">
      <div className="corner">
        <LanguageSelect />
        <ThemeToggle />
      </div>
      {children}
      <LegalLinks newTab={newTab} />
    </main>
  );
}

export function Bootstrap({ done }: Readonly<{ done: () => Promise<void> }>) {
  return (
    <Page>
      <AccountForm
        needsCode
        title={t("auth.setup_title")}
        intro={t("auth.setup_intro")}
        action={t("auth.create_account")}
        initial="admin"
        submit={async (values) => {
          await api("/api/bootstrap", values);
          await done();
        }}
      />
    </Page>
  );
}

export function Invite({ token }: Readonly<{ token: string }>) {
  const navigate = useNavigate();
  const [person, setPerson] = useState<Person | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<Person>("/api/invite", { token });
        if (isCurrent) setPerson(result);
      } catch (error_) {
        if (isCurrent) setError((error_ as Error).message);
      }
    }
    void load();
    return () => {
      isCurrent = false;
    };
  }, [token]);

  if (error)
    return (
      <Page>
        <div className="panel login">
          <h1>{t("auth.invite_unavailable")}</h1>
          <p className="error" role="alert">
            {error}
          </p>
        </div>
      </Page>
    );
  if (!person)
    return (
      <Page>
        <p role="status">{t("auth.checking_invite")}</p>
      </Page>
    );
  return (
    <Page newTab>
      <AccountForm
        title={t("auth.welcome", { name: person.name })}
        intro={t("auth.invite_intro")}
        action={t("auth.create_account")}
        initial={person.slug}
        submit={async ({ username, password }) => {
          const joined = await api<Person>("/api/invite", {
            token,
            username,
            password,
          });
          await navigate({
            to: "/$person",
            params: { person: joined.slug },
            search: {},
            replace: true,
          });
        }}
      />
    </Page>
  );
}
