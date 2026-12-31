import { createFileRoute } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { LegalRoute } from "../components/legal";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/privacy")({
  validateSearch,
  component: Page,
});

function Page() {
  const { tab = "action", view = "requests" } = Route.useSearch();
  return (
    <LegalRoute
      page="privacy"
      taken={<App slug="privacy" initialTab={tab} view={view} />}
    />
  );
}
