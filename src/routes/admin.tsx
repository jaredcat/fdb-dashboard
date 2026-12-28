import { createFileRoute } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/admin")({
  validateSearch,
  component: AdminPage,
});

// Without a config directory, a person may still use this address.
function AdminPage() {
  const { tab = "action", view = "requests" } = Route.useSearch();
  return <App isAdminPage slug="admin" initialTab={tab} view={view} />;
}
