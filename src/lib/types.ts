export interface Person {
  slug: string;
  name: string;
}
export interface Session {
  user: string | null;
  mode: string;
  provider: string | null;
  people: Person[];
  admin: boolean;
  bootstrap: boolean;
  demo: boolean;
  versions: { dashboard: string; fdb: string } | null;
}
export interface LegalInfo {
  operator_name: string;
  contact_email: string;
  taken: string[];
}
export interface Message {
  key: string;
  ref: string;
  sender: string;
  subject: string;
  time: number;
  kind: string;
  summary: string;
}
export interface Action {
  key: string;
  ref: string;
  title: string;
  kind: string;
  description: string;
  form: string;
  can_submit: boolean;
  dismissed: boolean;
  fingerprint: string;
}
export interface History {
  time: number;
  date: string;
  text: string;
  exact: boolean;
  message?: string;
}
export interface FormHelp {
  guidance: string[];
  source: string;
  fields: { label: string; value: string }[];
  alternate: boolean;
}
export interface RequestItem {
  ref: string;
  broker: string;
  website: string;
  status: string;
  status_label: string;
  category: string;
  sent_at: number | null;
  due_at: number | null;
  via: string;
  form: string;
  form_note: string;
  form_help: FormHelp | null;
  subject: string;
  body: string;
  history: History[];
  messages: Message[];
  to: string;
  their_ref: string;
  skipped: boolean;
  queued: number;
  commands: {
    sent: string;
    submit: boolean;
    noid: boolean;
    formproblem: string[];
  };
}
export interface OutboxItem {
  id: string;
  ref: string;
  label: string;
  kind: string;
  broker: string;
  to: string;
  sender: string;
  subject: string;
  body: string;
  held: boolean;
  refused: boolean;
}
export interface Dashboard {
  configured: boolean;
  name?: string;
  mailbox?: string;
  requests: RequestItem[];
  outbox: OutboxItem[];
  manual_mail: boolean;
  actions: Action[];
  dismissed: Action[];
  messages: Message[];
  counts: Record<string, number>;
  issues: string[];
  teach_kinds?: [string, string][];
  last_scan: number | null;
  updated: number;
  language?: string | null;
}
export type Route = "" | "letter" | "form";
export interface Broker {
  key: string;
  name: string;
  match: string;
  email: string;
  website: string;
  form: string;
  source: string;
  type: string;
  registered: boolean;
  status: string;
  skipped: boolean;
  fixed: boolean;
  platform: boolean;
  write: Route;
  guidance: string;
  requests: string[];
}
export interface Platform {
  key: string;
  name: string;
  privacy: string;
  download: string;
  delete: string;
  write: Route;
}
export interface Policy {
  id: "business" | "registered" | "avoid_apps";
  on: boolean;
  count: number;
  discarded: number;
}
export interface BrokerList {
  total: number;
  matching: number;
  brokers: Broker[];
  regional: boolean;
  policies: Policy[];
  platforms: Platform[];
  self_service: { name: string; guidance: string; link: string }[];
}
export type EmailNode =
  | string
  | {
      tag: string;
      children?: EmailNode[];
      href?: string;
      host?: string;
      span?: number;
    };
export interface Email {
  title: string;
  details: [string, string][];
  date?: string;
  sent_at?: number;
  email_text: string;
  email_body?: EmailNode[];
  extra_links: string[];
  body_extra_links?: string[];
  gmail_link: string;
}
export type Tab =
  "action" | "outbox" | "waiting" | "completed" | "dismissed" | "all";
export const tabs: { id: Tab; label: string }[] = [
  { id: "action", label: "nav.action" },
  { id: "outbox", label: "nav.outbox" },
  { id: "waiting", label: "nav.waiting" },
  { id: "completed", label: "nav.completed" },
  { id: "dismissed", label: "nav.dismissed" },
  { id: "all", label: "nav.all" },
];
export type View = "requests" | "brokers" | "settings";
export const views: { id: View; label: string }[] = [
  { id: "requests", label: "nav.requests" },
  { id: "brokers", label: "nav.brokers" },
  { id: "settings", label: "nav.settings" },
];
export interface Profile {
  name: string;
  email: string;
  email2: string;
  city: string;
  region: string;
  country: string;
  place: string;
  reply_only: boolean;
}
export interface Place {
  id: string;
  label: string;
  group: string;
}
export interface ProfileSettings {
  configured: boolean;
  profile: Profile;
  alias_domain: string;
  email_locked: boolean;
  places: Place[];
}
export type MailProvider = "gmail" | "graph";
export interface SmtpSettings {
  smtp_server: string;
  smtp_security: string;
  imap_server: string;
  imap_security: string;
  username: string;
}
export interface MailStatus {
  transport: "" | MailProvider | "smtp";
  label: string;
  email: string;
  connected: boolean;
  saved: boolean;
  managed: boolean;
  problem: string;
  providers: MailProvider[];
  needs_url: boolean;
  smtp: SmtpSettings;
  message?: string;
}
export interface ProfileSaved extends ProfileSettings {
  message: string;
  rewritten: number;
  notes: string[];
}
export interface ScheduleSummary {
  fdb_enabled: boolean;
  auto_send: boolean;
  next_fdb: number | null;
  next_digest: number | null;
  last_fdb_run: number | null;
  last_digest: number | null;
  last_error: string;
  timezone: string;
}
export interface PersonSchedule extends ScheduleSummary {
  weekday: number;
  time: string;
  limit: number;
  digest_enabled: boolean;
  digest_delay_hours: number;
  digest_weekday: number;
  digest_time: string;
  weekdays: string[];
  scheduled: boolean;
}
export interface AdminPerson extends Person {
  configured: boolean;
  users: string[];
  groups: string[];
  invitable: boolean;
  invited_until: number | null;
  schedule: ScheduleSummary;
}
export interface ManagedValue<T> {
  value: T;
  managed: boolean;
}
export interface InstanceSettings {
  url: ManagedValue<string>;
  operator_name: ManagedValue<string>;
  contact_email: ManagedValue<string>;
  refresh_seconds: ManagedValue<number>;
  allow_private_mail: ManagedValue<boolean>;
  notify_transport: ManagedValue<string>;
  notify_url: ManagedValue<string>;
  notify_topic: ManagedValue<string>;
  notify_token_set: boolean;
  notify_managed: boolean;
  notify_events: {
    loop_failed: boolean;
    startup_error: boolean;
  };
}
export interface PersonNotify {
  transport: string;
  url: string;
  topic: string;
  token_set: boolean;
  events: {
    mailbox_expired: boolean;
    actionable_reply: boolean;
    job_failed: boolean;
    run_summary: boolean;
  };
}
export interface AdminPeople {
  mode: string;
  people: AdminPerson[];
}
export interface MailClient {
  client_id: string;
  tenant: string;
  ready: boolean;
  managed: boolean;
  redirect: string;
}
export type MailClients = Record<MailProvider, MailClient> & { base: string };
