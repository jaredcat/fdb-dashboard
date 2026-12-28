import { createFileRoute } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/$person")({
  validateSearch,
  component: PersonPage,
});

function PersonPage() {
  const { person } = Route.useParams();
  const { tab = "action", view = "requests" } = Route.useSearch();
  return <App key={person} slug={person} initialTab={tab} view={view} />;
}
