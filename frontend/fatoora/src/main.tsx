import './lib/systemAppearance';
import { AuthenticatorGate } from './components/auth/AuthenticatorGate';
import React from "react";
import ReactDOM from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { router } from "./app/router";
import { AppProviders } from "./app/providers";
import "./styles/base/application.css";
import "./styles/shared/system-feedback.css";
import "./lib/pwa";
import './styles/lunar-components.css';

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthenticatorGate />
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  </React.StrictMode>,
);
