import { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { t, useLocale } from "../lib/i18n";
import type { Broker, BrokerList, Platform, Policy } from "../lib/types";
import { External, LinkedText } from "./shared";
import { fixCommand, newBrokerCommand, type Command } from "./tools";

function refreshCommand(): Command {
  return {
    name: "refresh_brokers",
    label: t("brokers.refresh"),
    explain: t("brokers.refresh_help"),
  };
}

function policyWords(id: Policy["id"]) {
  return {
    label: t(`brokers.${id === "avoid_apps" ? "avoid_apps" : id}`),
    about: t(`brokers.${id === "avoid_apps" ? "avoid_about" : id + "_about"}`),
    on: t(`brokers.${id === "avoid_apps" ? "avoid_on" : id + "_on"}`),
    off: t(`brokers.${id === "avoid_apps" ? "avoid_off" : id + "_off"}`),
  };
}

function policyCommand(policy: Policy): Command {
  const words = policyWords(policy.id);
  const lost = policy.discarded
    ? " " + t("brokers.discard", { count: policy.discarded })
    : "";
  return {
    name: "broker_policy",
    label: words.label,
    explain: (policy.on ? words.off : words.on) + lost,
    preset: { policy: policy.id, on: !policy.on },
  };
}

function writeCommand(target: Broker | Platform, isPlatform: boolean): Command {
  const preset = { key: target.key };
  if (target.write === "form")
    return {
      name: "broker_write",
      label: t("brokers.prepare_form"),
      about: target.name,
      explain: t("brokers.prepare_form_help"),
      preset,
    };
  return {
    name: "broker_write",
    label: t("brokers.write_letter"),
    about: target.name,
    explain: t(isPlatform ? "brokers.platform_letter" : "brokers.letter_help"),
    preset,
    fields: isPlatform
      ? [
          {
            key: "everything",
            label: t("tools.everything"),
            type: "check",
            value: false,
            hint: t("brokers.everything_hint"),
          },
        ]
      : [],
  };
}

function skipCommand(broker: Broker): Command {
  return broker.skipped
    ? {
        name: "broker_skip",
        label: t("brokers.unskip"),
        about: broker.name,
        explain: t("tools.unskip_help", { name: broker.name }),
        preset: { key: broker.key, undo: true },
      }
    : {
        name: "broker_skip",
        label: t("brokers.skip"),
        about: broker.name,
        explain: t("tools.skip_one_help", { name: broker.name }),
        preset: { key: broker.key, undo: false },
      };
}

function correctCommand(broker: Broker): Command {
  const base = fixCommand();
  const fields = (base.fields ?? []).filter(
    (field) => field.key !== "text" && (broker.fixed || field.key !== "undo"),
  );
  return {
    ...base,
    label: t("brokers.correct"),
    about: broker.name,
    preset: { text: broker.match },
    fields: fields.map((field) => {
      if (field.key === "email" && broker.email)
        return { ...field, hint: t("brokers.now", { value: broker.email }) };
      if (field.key === "page" && broker.form)
        return { ...field, hint: t("brokers.now", { value: broker.form }) };
      return field;
    }),
  };
}

function badgeClass(broker: Broker) {
  if (broker.status === t("brokers.already_asked")) return "badge badge-sent";
  if (
    broker.status === t("brokers.letter_waiting") ||
    broker.status === t("brokers.form_waiting")
  )
    return "badge badge-draft";
  return "badge";
}

function summary(list: BrokerList, query: string) {
  const shown = list.brokers.length;
  if (!query)
    return shown < list.total
      ? t("brokers.showing_total", { shown: String(shown), count: list.total })
      : t("brokers.on_list", { count: list.total });
  if (shown < list.matching)
    return t("brokers.showing_match", {
      shown: String(shown),
      count: list.matching,
    });
  return t("brokers.matches", { count: list.matching });
}

export function Brokers({
  base,
  revision,
  demo,
  run,
  expired,
  openRequest,
}: Readonly<{
  base: string;
  revision: number;
  demo: boolean;
  run: (command: Command) => void;
  expired: () => Promise<void>;
  openRequest: (reference: string) => void;
}>) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [list, setList] = useState<BrokerList | null>(null);
  const [listed, setListed] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const active = useLocale();

  useEffect(() => {
    const timer = globalThis.setTimeout(() => {
      setQuery(search.trim());
    }, 250);
    return () => {
      globalThis.clearTimeout(timer);
    };
  }, [search]);

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<BrokerList>(
          `${base}/brokers?q=${encodeURIComponent(query)}`,
        );
        if (!isCurrent) return;
        setList(result);
        setListed(query);
        setError("");
      } catch (error_) {
        if (!isCurrent) return;
        if (error_ instanceof ApiError && error_.status === 401) void expired();
        setError((error_ as Error).message);
      }
    }
    void load();
    return () => {
      isCurrent = false;
    };
  }, [base, query, revision, attempt, expired, active]);

  const failure = error && (
    <div className="alert" role="alert">
      <span>{error}</span>
      <button
        type="button"
        onClick={() => {
          setAttempt((n) => n + 1);
        }}
      >
        {t("app.try_again")}
      </button>
    </div>
  );
  if (!list) return failure || <p role="status">{t("brokers.loading")}</p>;

  const wanted = listed.toLowerCase();
  const platforms = list.platforms.filter((p) =>
    p.name.toLowerCase().includes(wanted),
  );
  const isExcluded = list.policies.some((p) => p.id === "avoid_apps" && p.on);

  return (
    <>
      {failure}
      <div className="filters">
        <label className="search">
          <span className="sr-only">{t("brokers.search")}</span>
          <input
            type="search"
            placeholder={t("brokers.search_placeholder")}
            maxLength={200}
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </label>
        {!list.regional && (
          <button
            type="button"
            onClick={() => {
              run(newBrokerCommand());
            }}
          >
            {t("tools.add_broker")}
          </button>
        )}
        <button
          type="button"
          disabled={demo}
          title={demo ? t("brokers.demo_list") : undefined}
          onClick={() => {
            run(refreshCommand());
          }}
        >
          {t("brokers.refresh")}
        </button>
      </div>

      <details className="tools">
        <summary>{t("brokers.who")}</summary>
        <ul className="policies">
          {list.policies.map((policy) => {
            const words = policyWords(policy.id);
            return (
              <li key={policy.id}>
                <label className="policy">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={policy.on}
                    onChange={() => {
                      run(policyCommand(policy));
                    }}
                  />
                  <strong>{words.label}</strong>
                  <span className="muted">
                    {words.about}{" "}
                    {t("brokers.companies", { count: policy.count })}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      </details>

      {platforms.length > 0 && (
        <details className="tools">
          <summary>
            {t("brokers.platforms", { count: platforms.length })}
          </summary>
          <p className="muted">
            {t(
              isExcluded
                ? "brokers.platforms_excluded"
                : "brokers.platforms_help",
            )}
          </p>
          <ul className="platforms">
            {platforms.map((p) => (
              <li key={p.key}>
                <strong>{p.name}</strong>
                <div className="buttons">
                  <External className="button" href={p.privacy}>
                    {t("brokers.privacy")}
                  </External>
                  <External className="button" href={p.download}>
                    {t("brokers.download")}
                  </External>
                  <External className="button" href={p.delete}>
                    {t("brokers.delete")}
                  </External>
                  {p.write && (
                    <button
                      type="button"
                      onClick={() => {
                        run(writeCommand(p, true));
                      }}
                    >
                      {t(
                        p.write === "form"
                          ? "brokers.prepare_form"
                          : "brokers.write_letter",
                      )}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}

      {list.self_service.length > 0 && (
        <details className="tools">
          <summary>
            {t("brokers.self_service", { count: list.self_service.length })}
          </summary>
          <ul className="platforms">
            {list.self_service.map((row) => (
              <li key={row.name}>
                <strong>{row.name}</strong>
                <p className="muted">
                  <LinkedText text={row.guidance} />
                </p>
                <External className="button" href={row.link}>
                  {t("brokers.open_page")}
                </External>
              </li>
            ))}
          </ul>
        </details>
      )}

      <p className="muted broker-count" role="status">
        {summary(list, listed)}
      </p>
      <div className="list">
        {list.brokers.length === 0 && (
          <div className="panel empty">
            <h2>{t(listed ? "brokers.no_match" : "brokers.none")}</h2>
            <p className="muted">
              {t(listed ? "brokers.try_name" : "brokers.refresh_empty")}
            </p>
          </div>
        )}
        {list.brokers.map((b) => {
          const latest = b.requests.at(-1);
          return (
            <article className="request" key={b.key}>
              <div className="request-main">
                <div className="request-heading">
                  <div className="broker">
                    <h2>{b.name}</h2>
                    <div className="meta">
                      {b.email && <span>{b.email}</span>}
                      {!b.email && b.form && (
                        <span>{t("brokers.form_only")}</span>
                      )}
                      {b.type && <span>{b.type}</span>}
                      {b.source && <span>{b.source}</span>}
                      {b.fixed && <span>{t("brokers.corrected")}</span>}
                    </div>
                  </div>
                  <span className={badgeClass(b)}>{b.status}</span>
                </div>
                {b.guidance && (
                  <p className="muted broker-guidance">
                    <LinkedText text={b.guidance} />
                  </p>
                )}
                <div className="buttons broker-actions">
                  {b.write && (
                    <button
                      type="button"
                      onClick={() => {
                        run(writeCommand(b, b.platform));
                      }}
                    >
                      {t(
                        b.write === "form"
                          ? "brokers.prepare_form"
                          : "brokers.write_letter",
                      )}
                    </button>
                  )}
                  {latest && (
                    <button
                      type="button"
                      onClick={() => {
                        openRequest(latest);
                      }}
                    >
                      {t("brokers.view_request")}
                    </button>
                  )}
                  {!list.regional && (
                    <button
                      type="button"
                      onClick={() => {
                        run(correctCommand(b));
                      }}
                    >
                      {t("brokers.correct")}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      run(skipCommand(b));
                    }}
                  >
                    {t(b.skipped ? "brokers.unskip" : "brokers.skip")}
                  </button>
                  <External className="button quiet" href={b.website || b.form}>
                    {t("brokers.website")}
                  </External>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}
