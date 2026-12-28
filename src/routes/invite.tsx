import { createFileRoute, useLocation } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { Invite } from "../components/join";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/invite")({
  validateSearch,
  component: InvitePage,
});

// Without a config directory, a person may still use this address.
function InvitePage() {
  const { tab = "action", view = "requests" } = Route.useSearch();
  const token = useLocation({ select: (location) => location.hash });
  return token ? (
    <Invite key={token} token={token} />
  ) : (
    <App slug="invite" initialTab={tab} view={view} />
  );
}
