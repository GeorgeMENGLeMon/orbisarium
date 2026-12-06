import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import { workbenchApi, type WorkbenchClient } from "./api/workbench";
import { createResearchClient, researchApi } from "./api/research";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@fontsource-variable/inter";
import "./styles/tokens.css";
import "./styles/global.css";
import "./styles/workbench.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root in index.html");

const courseMode = import.meta.env.MODE === "course";
const courseClient: WorkbenchClient = {
  ...workbenchApi,
  timeline: async (params) => {
    const value = await workbenchApi.timeline(params);
    return { ...value, items: value.items.map((item) => ({ ...item, dataKind: "demo" as const })) };
  },
  reader: async (id) => ({ ...await workbenchApi.reader(id), dataKind: "demo" }),
};

createRoot(root).render(
  <StrictMode>
    <App client={courseMode ? courseClient : workbenchApi}
      researchClient={courseMode ? createResearchClient("synthetic") : researchApi} />
  </StrictMode>,
);
