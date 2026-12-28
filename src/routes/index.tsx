import { createFileRoute } from "@tanstack/react-router";

import { App } from "../components/dashboard";
import { validateSearch } from "../lib/search";

export const Route = createFileRoute("/")({
  validateSearch,
  component: Home,
});

function Home() {
  return <App slug="" />;
}
