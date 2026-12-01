import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { DocumentAutosave, type DocumentSaveOptions } from "./documentAutosave";

export function useDocumentAutosave(
  scope: string,
  save: ((options: DocumentSaveOptions) => unknown | Promise<unknown>) | undefined,
  enabled: boolean,
  ready: boolean,
) {
  const controller = useMemo(() => new DocumentAutosave(() => undefined), [scope]);
  const latestContext = useRef({ scope, enabled });
  useLayoutEffect(() => {
    latestContext.current = { scope, enabled };
    controller.updateSave((options) => save?.(options));
  }, [controller, enabled, save, scope]);
  const [snapshot, setSnapshot] = useState(controller.snapshot);
  useEffect(() => {
    setSnapshot(controller.snapshot);
    const unsubscribe = controller.subscribe(setSnapshot);
    controller.resume();
    return () => {
      unsubscribe();
      if (latestContext.current.scope === scope && latestContext.current.enabled && controller.snapshot.dirty) void controller.flush(false, true);
      controller.pause();
    };
  }, [controller, enabled]);
  useEffect(() => { controller.configure(enabled, ready); }, [controller, enabled, ready]);
  return { ...snapshot, changed: () => controller.changed(), flush: (force = false) => controller.flush(force) };
}
