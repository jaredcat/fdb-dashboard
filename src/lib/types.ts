export interface Person {
  slug: string;
  name: string;
}
export interface Session {
  user: string | null;
  mode: string;
  provider: string | null;
  people: Person[];
  demo: boolean;
  versions: { dashboard: string; fdb: string } | null;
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
}
export interface Email {
  title: string;
  details: [string, string][];
  email_text: string;
  extra_links: string[];
  gmail_link: string;
}
export type Tab =
  "action" | "outbox" | "waiting" | "completed" | "dismissed" | "all";
export const tabs: { id: Tab; label: string }[] = [
  { id: "action", label: "Needs action" },
  { id: "outbox", label: "Outbox" },
  { id: "waiting", label: "Waiting on broker" },
  { id: "completed", label: "Completed" },
  { id: "dismissed", label: "Dismissed" },
  { id: "all", label: "All requests" },
];
export type View = "requests";
export const views: { id: View; label: string }[] = [
  { id: "requests", label: "Requests" },
];
