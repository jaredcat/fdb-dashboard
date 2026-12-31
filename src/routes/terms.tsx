import { createFileRoute } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { LegalRoute } from "../components/legal";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/terms")({
  validateSearch,
  component: Page,
});

function Page() {
  const { tab = "action", view = "requests" } = Route.useSearch();
  return (
    <LegalRoute
      page="terms"
      taken={<App slug="terms" initialTab={tab} view={view} />}
    />
  );
}
