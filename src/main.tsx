import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "@tanstack/react-router";

import { startI18n, t, useLocale } from "./lib/i18n";
import { startTheme } from "./lib/theme";
import { getRouter } from "./router";
import "./style.css";

startTheme();
startI18n();

function Root() {
  useLocale();
  return <RouterProvider router={getRouter()} />;
}

const root = document.querySelector("#root");
if (!root) throw new Error(t("app.root_missing"));
createRoot(root).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
