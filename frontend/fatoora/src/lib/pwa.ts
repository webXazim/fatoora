import { useSyncExternalStore } from "react";

type InstallPrompt = Event & {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};
let pendingPrompt: InstallPrompt | null = null;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  pendingPrompt = event as InstallPrompt;
  notify();
});
window.addEventListener("appinstalled", () => { pendingPrompt = null; notify(); });

export function useFatooraInstallAvailable() {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => Boolean(pendingPrompt) && !window.matchMedia("(display-mode: standalone)").matches
      && !(navigator as Navigator & { standalone?: boolean }).standalone,
    () => false,
  );
}

export async function installFatoora() {
  const prompt = pendingPrompt;
  if (!prompt) return;
  pendingPrompt = null;
  notify();
  await prompt.prompt();
  await prompt.userChoice;
}

if (window.isSecureContext && "serviceWorker" in navigator) {
  // Installation does not depend on account access or notification permission.
  void navigator.serviceWorker.register("/fatoora-sw.js", { scope: "/", updateViaCache: "none" })
    .catch((error: unknown) => console.warn("CS Fatoora offline support could not start", error));
}
