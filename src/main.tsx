import React from "react";
import ReactDOM from "react-dom/client";
import "katex/dist/katex.min.css";
import App from "./App";
import "./styles.css";
import "./styles-craft.css";
import "./styles-reader-logically.css";
import "./styles-library-zotero.css";
import "./styles-papertable.css";
import "./styles-settings.css";
import "./styles-agent.css";

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

