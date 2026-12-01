import { useLayoutEffect, useId, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useLocation } from "react-router-dom";
import { ServiceLogo } from "./ServiceLogo";
import { brandLogos, SERVICE_BRANDS, type ServiceKey } from "./serviceBrands";
import "../../styles/components/service-brand-switcher.css";

// Read tokens at the trigger because some services scope their theme to the app,
// while the floating menu is rendered under document.body.
const themeTokens: Record<ServiceKey, readonly [string, string, string, string, string, string]> = {
  connect: ["--ms-color-surface", "--ms-color-ink", "--ms-color-ink-muted", "--ms-color-line", "--ms-color-surface-subtle", "--ms-color-ink"],
  mail: ["--cs-mail-panel-raised", "--cs-mail-paper", "--cs-mail-copy", "--cs-mail-line", "--cs-mail-panel-soft", "--cs-mail-accent"],
  mailer: ["--surface", "--text", "--muted", "--line", "--surface-soft", "--blue"],
  docs: ["--ui-v2-surface", "--ui-v2-text", "--ui-v2-text-secondary", "--ui-v2-border", "--ui-v2-surface-hover", "--ui-v2-border-focus"],
  notes: ["--surface", "--foreground", "--muted", "--border", "--surface-hover", "--focus-ring"],
  keylang: ["--surface", "--ink", "--muted", "--line", "--surface-muted", "--teal"],
};
const themeProperties = ["--service-menu-surface", "--service-menu-text", "--service-menu-muted", "--service-menu-line", "--service-menu-hover", "--service-menu-focus"];
const themeFallbacks = ["#ffffff", "#171817", "#5f625f", "#e4e5e3", "#f5f5f4", "#989d98"];

type ServiceBrandSwitcherProps = { activeService?: ServiceKey; compact?: boolean; mobile?: boolean; onOpen?: () => void };

export function ServiceBrandSwitcher(props: ServiceBrandSwitcherProps) {
  const location = useLocation();
  // A route change starts a fresh menu and cleans up the old panel's listeners.
  return <ServiceBrandMenu key={JSON.stringify([location.pathname, location.search])} {...props} />;
}

function ServiceBrandMenu({ activeService = "connect", compact = false, mobile = false, onOpen }: ServiceBrandSwitcherProps) {
  const activeBrand = SERVICE_BRANDS.find((brand) => brand.key === activeService)!;
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ top: 12, left: 12, width: 400 });
  const [panelTheme, setPanelTheme] = useState<CSSProperties>({});
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const menuId = useId();
  useLayoutEffect(() => {
    if (!open) return;
    const positionPanel = () => {
      const trigger = triggerRef.current?.getBoundingClientRect();
      if (!trigger) return;
      const viewportWidth = document.documentElement.clientWidth || window.innerWidth;
      const width = Math.min(400, viewportWidth - 24);
      const height = Math.min(panelRef.current?.offsetHeight ?? 232, window.innerHeight - 24);
      const below = trigger.bottom + 8;
      const above = trigger.top - height - 8;
      const top = mobile || (below + height > window.innerHeight - 12 && above >= 12) ? above : below;
      setPosition({
        width,
        left: Math.max(12, Math.min(trigger.left, viewportWidth - width - 12)),
        top: Math.max(12, Math.min(top, window.innerHeight - height - 12)),
      });
    };
    const syncTheme = () => {
      if (!triggerRef.current) return;
      const style = getComputedStyle(triggerRef.current);
      const tokens = triggerRef.current.closest(".cs-auth")
        ? ["--auth-paper", "--auth-ink", "--auth-muted", "--auth-line", "--auth-soft", "--auth-accent"]
        : themeTokens[activeService];
      setPanelTheme(Object.fromEntries(themeProperties.map((property, index) => [property, style.getPropertyValue(tokens[index] ?? "").trim() || themeFallbacks[index]])) as CSSProperties);
    };
    syncTheme();
    const colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
    colorScheme.addEventListener("change", syncTheme);
    const themeObserver = new MutationObserver(syncTheme);
    for (let ancestor: HTMLElement | null = triggerRef.current; ancestor; ancestor = ancestor.parentElement) {
      themeObserver.observe(ancestor, { attributes: true, attributeFilter: ["class", "style", "data-theme"] });
    }
    positionPanel();
    const resizeObserver = typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(positionPanel);
    if (panelRef.current) resizeObserver?.observe(panelRef.current);
    panelRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    const dismiss = (event: PointerEvent | FocusEvent) => {
      if (event.target instanceof Node && !panelRef.current?.contains(event.target) && !triggerRef.current?.contains(event.target)) setOpen(false);
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    window.addEventListener("resize", positionPanel);
    window.addEventListener("scroll", positionPanel, true);
    return () => {
      resizeObserver?.disconnect();
      themeObserver.disconnect();
      colorScheme.removeEventListener("change", syncTheme);
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
      window.removeEventListener("resize", positionPanel);
      window.removeEventListener("scroll", positionPanel, true);
    };
  }, [open, mobile, activeService]);

  const showMenu = () => { onOpen?.(); setOpen(true); };
  const navigateMenu = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(panelRef.current?.querySelectorAll<HTMLAnchorElement>('[role="menuitem"]') ?? []);
    const index = items.indexOf(document.activeElement as HTMLAnchorElement);
    let next: number;
    if (event.key === "ArrowDown" || event.key === "ArrowRight") next = (index + 1) % items.length;
    else if (event.key === "ArrowUp" || event.key === "ArrowLeft") next = (index - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    else return;
    event.preventDefault();
    items[next]?.focus();
  };

  return (
    <div className={`service-brand-switcher${compact ? " service-brand-switcher--compact" : ""}${mobile ? " service-brand-switcher--mobile" : ""}`}>
      <button ref={triggerRef} type="button" className="service-brand-switcher__trigger" aria-label={`${activeBrand.label}. Switch service`} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined}
        onClick={() => { if (open) { setOpen(false); triggerRef.current?.focus(); } else showMenu(); }}
        onKeyDown={(event) => { if (["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft"].includes(event.key)) { event.preventDefault(); showMenu(); } }}>
        <span className="service-brand-switcher__mark"><ServiceLogo state={activeService} src={brandLogos[activeService]} /></span>
        {!compact && <strong>{activeBrand.label}</strong>}
        {!compact && !mobile && <svg className="service-brand-switcher__chevron" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>}
        {mobile && <span className="ms-navigation__label">Services</span>}
      </button>
      {open && createPortal(
        <div ref={panelRef} id={menuId} className="service-brand-switcher__panel" role="menu" aria-label="Switch CrescentSphere service" style={{ ...position, ...panelTheme }} onKeyDown={navigateMenu}>
          {SERVICE_BRANDS.map((brand) => (
            <a key={brand.key} className="service-brand-switcher__item" role="menuitem" aria-label={brand.label} aria-description={brand.description} aria-current={brand.key === activeService ? "page" : undefined}
              href={brand.key === "connect" ? "https://connect.crescentsphere.com" : brand.href} onClick={() => setOpen(false)}>
              <span className="service-brand-switcher__mark"><ServiceLogo state={brand.key} src={brandLogos[brand.key]} /></span>
              <span><strong>{brand.label}</strong><small>{brand.key === activeService ? "Current service" : brand.description}</small></span>
            </a>
          ))}
        </div>, document.body,
      )}
    </div>
  );
}

/** Shared mobile header placement; menus keep the regular service-picker behavior. */
export function MobileServiceSwitcher({ className = "" }: { className?: string }) {
  return <div className={`ms-mobile-service-switcher ${className}`}><ServiceBrandSwitcher compact /></div>;
}
