import { useEffect, useRef, useState } from "react";
import { Wifi, WifiOff } from "lucide-react";

type NetworkState = "online" | "offline" | "restored";

export default function NetworkStatusBanner() {
  const [state, setState] = useState<NetworkState>(() =>
    typeof navigator === "undefined" || navigator.onLine ? "online" : "offline",
  );
  const hasObservedOffline = useRef(state === "offline");

  useEffect(() => {
    let restoreTimer = 0;
    const handleOffline = () => {
      hasObservedOffline.current = true;
      window.clearTimeout(restoreTimer);
      setState("offline");
    };
    const handleOnline = () => {
      if (!hasObservedOffline.current) {
        setState("online");
        return;
      }
      setState("restored");
      restoreTimer = window.setTimeout(() => setState("online"), 3200);
    };

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.clearTimeout(restoreTimer);
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  if (state === "online") return null;

  const restored = state === "restored";
  return (
    <div
      className={`network-status-banner network-status-banner--${restored ? "restored" : "offline"}`}
      role="status"
      aria-live="polite"
      aria-atomic="true"
    >
      {restored ? <Wifi size={15} aria-hidden="true" /> : <WifiOff size={15} aria-hidden="true" />}
      <span>
        <strong>{restored ? "Connection restored" : "You are offline"}</strong>
        <small>{restored ? "Server-backed actions are available again." : "Viewing can continue. Save, issue, post and submit actions wait for a connection."}</small>
      </span>
    </div>
  );
}
