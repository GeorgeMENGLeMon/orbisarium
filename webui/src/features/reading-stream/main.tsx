import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/geist";
import "@fontsource-variable/inter";
import "../../styles/tokens.css";
import ReadingStream from "./ReadingStream";

createRoot(document.getElementById("root")!).render(<StrictMode><ReadingStream /></StrictMode>);
