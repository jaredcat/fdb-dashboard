import { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import type { Broker, BrokerList, Platform, Policy } from "../lib/types";
import { External, LinkedText } from "./shared";
import { newBrokerCommand, fixCommand, type Command } from "./tools";

const refreshCommand: Command = {
  name: "refresh_brokers",
  label: "Refresh list",
  explain:
    "Downloads the latest broker list from the registries. Your requests and corrections are kept.",
};

const policyWords: Record<
  Policy["id"],
  { label: string; about: string; on: string; off: string }
> = {
  business: {
    label: "Write to sellers of work contacts",
    about:
      "Companies that sell work names, jobs, emails and phone numbers to sales teams.",
    on: "Includes sellers of work contacts when you write letters or prepare forms.",
    off: "Stops including sellers of work contacts unless you choose one by name.",
  },
  registered: {
    label: "Only brokers on a government registry",
    about:
      "Leaves out brokers that were reported with evidence but are not on a public registry.",
    on: "Writes only to brokers on a government registry, unless you choose another by name.",
    off: "Writes to every broker on the list again.",
  },
  avoid_apps: {
    label: "Exclude platforms",
    about:
      "Social media, shops and big tech you may have an account with. They only get letters when you choose one.",
    on: "Never writes to platforms, even when you choose one.",
    off: "Lets you write to the platforms you choose.",
  },
};

function plural(count: number, word: string, many = word + "s") {
  return `${String(count)} ${count === 1 ? word : many}`;
}

function policyCommand(policy: Policy): Command {
  const words = policyWords[policy.id];
  const lost = policy.discarded
    ? ` ${plural(policy.discarded, "unsent draft")} will be discarded.`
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
      label: "Prepare form",
      about: target.name,
      explain: "Prepares this broker's form for you to fill in yourself.",
      preset,
    };
  return {
    name: "broker_write",
    label: "Write letter",
    about: target.name,
    explain: isPlatform
      ? "Writes a letter asking this platform to stop selling or sharing your data. Your account stays open. Nothing is sent."
      : "Writes a deletion request for review. Nothing is sent.",
    preset,
    fields: isPlatform
      ? [
          {
            key: "everything",
            label: "Ask for everything, account included",
            type: "check",
            value: false,
            hint: "Asks them to close your account and delete all of it. Download your data first.",
          },
        ]
      : [],
  };
}

function skipCommand(broker: Broker): Command {
  return broker.skipped
    ? {
        name: "broker_skip",
        label: "Unskip",
        about: broker.name,
        explain: `${broker.name} can receive requests again.`,
        preset: { key: broker.key, undo: true },
      }
    : {
        name: "broker_skip",
        label: "Skip",
        about: broker.name,
        explain: `Stops writing to ${broker.name}. Unsent email for this broker is discarded. Requests already sent stay on record.`,
        preset: { key: broker.key, undo: false },
      };
}

function correctCommand(broker: Broker): Command {
  const fields = (fixCommand.fields ?? []).filter(
    (field) => field.key !== "text" && (broker.fixed || field.key !== "undo"),
  );
  return {
    ...fixCommand,
    label: "Correct",
    about: broker.name,
    preset: { text: broker.match },
    fields: fields.map((field) => {
      if (field.key === "email" && broker.email)
        return { ...field, hint: `Now ${broker.email}` };
      if (field.key === "page" && broker.form)
        return { ...field, hint: `Now ${broker.form}` };
      return field;
    }),
  };
}

function badgeClass(broker: Broker) {
  if (broker.status === "Already asked") return "badge badge-sent";
  if (broker.status.endsWith("waiting")) return "badge badge-draft";
  return "badge";
}

function summary(list: BrokerList, query: string) {
  const shown = list.brokers.length;
  if (!query)
    return shown < list.total
      ? `Showing the first ${String(shown)} of ${plural(list.total, "broker")}. Search to find others.`
      : `${plural(list.total, "broker")} on your list.`;
  if (shown < list.matching)
    return `Showing the first ${String(shown)} of ${plural(list.matching, "match", "matches")}. Narrow your search to see the rest.`;
  return `${plural(list.matching, "match", "matches")}.`;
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
  }, [base, query, revision, attempt, expired]);

  const failure = error && (
    <div className="alert" role="alert">
      <span>{error}</span>
      <button
        type="button"
        onClick={() => {
          setAttempt((n) => n + 1);
        }}
      >
        Try again
      </button>
    </div>
  );
  if (!list) return failure || <p role="status">Loading brokers…</p>;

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
          <span className="sr-only">Search brokers</span>
          <input
            type="search"
            placeholder="Search brokers by name"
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
              run(newBrokerCommand);
            }}
          >
            Add a broker
          </button>
        )}
        <button
          type="button"
          disabled={demo}
          title={
            demo ? "The demo doesn't download the broker list." : undefined
          }
          onClick={() => {
            run(refreshCommand);
          }}
        >
          Refresh list
        </button>
      </div>

      <details className="tools">
        <summary>Who gets letters</summary>
        <ul className="policies">
          {list.policies.map((policy) => {
            const words = policyWords[policy.id];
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
                    {words.about} {plural(policy.count, "company", "companies")}{" "}
                    on your list.
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      </details>

      {platforms.length > 0 && (
        <details className="tools">
          <summary>Platforms ({platforms.length})</summary>
          <p className="muted">
            {isExcluded
              ? "Platforms are excluded. You can still use their own pages."
              : "A platform only gets a letter when you choose it. Download your data before closing an account."}
          </p>
          <ul className="platforms">
            {platforms.map((p) => (
              <li key={p.key}>
                <strong>{p.name}</strong>
                <div className="buttons">
                  <External className="button" href={p.privacy}>
                    Privacy page ↗
                  </External>
                  <External className="button" href={p.download}>
                    Download your data ↗
                  </External>
                  <External className="button" href={p.delete}>
                    Delete account ↗
                  </External>
                  {p.write && (
                    <button
                      type="button"
                      onClick={() => {
                        run(writeCommand(p, true));
                      }}
                    >
                      {p.write === "form" ? "Prepare form" : "Write letter"}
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
          <summary>Self-service ({list.self_service.length})</summary>
          <ul className="platforms">
            {list.self_service.map((row) => (
              <li key={row.name}>
                <strong>{row.name}</strong>
                <p className="muted">
                  <LinkedText text={row.guidance} />
                </p>
                <External className="button" href={row.link}>
                  Open page ↗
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
            <h2>{listed ? "No matching brokers" : "No brokers yet"}</h2>
            <p className="muted">
              {listed
                ? "Try a different name."
                : "Refresh the list to load brokers."}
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
                      {!b.email && b.form && <span>Form only</span>}
                      {b.type && <span>{b.type}</span>}
                      {b.source && <span>{b.source}</span>}
                      {b.fixed && <span>Corrected by you</span>}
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
                      {b.write === "form" ? "Prepare form" : "Write letter"}
                    </button>
                  )}
                  {latest && (
                    <button
                      type="button"
                      onClick={() => {
                        openRequest(latest);
                      }}
                    >
                      View request
                    </button>
                  )}
                  {!list.regional && (
                    <button
                      type="button"
                      onClick={() => {
                        run(correctCommand(b));
                      }}
                    >
                      Correct
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      run(skipCommand(b));
                    }}
                  >
                    {b.skipped ? "Unskip" : "Skip"}
                  </button>
                  <External className="button quiet" href={b.website || b.form}>
                    Website ↗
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
