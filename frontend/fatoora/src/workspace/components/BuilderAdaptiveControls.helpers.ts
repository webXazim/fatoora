import { useCallback, useState } from "react";

export function useBuilderOptionalDetails(initialKeys: string[] = []) {
  const [activeKeys, setActiveKeys] = useState<Set<string>>(() => new Set(initialKeys));
  const onToggle = useCallback((key: string, enabled: boolean) => {
    setActiveKeys((current) => {
      const next = new Set(current);
      if (enabled) next.add(key); else next.delete(key);
      return next;
    });
  }, []);
  return { activeKeys, onToggle, has: (key: string) => activeKeys.has(key) };
}
