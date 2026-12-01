import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { brandLogos, SERVICE_BRANDS, type ServiceKey } from "../navigation/serviceBrands";
import { useServiceAccountSessions } from "../../lib/serviceAccountSessions";
import { stageServiceSignIn, useSignInHistory } from "../../lib/signInHistory";

import { CROSS_SERVICE_LOGIN_ENABLED } from "../../lib/crossServiceLogin";

/** History suggests a method; only the provider can confirm the account. */
type PickerProps = {
  current: ServiceKey;
  available: readonly ServiceKey[];
  busy?: boolean;
  onChoose: (service: ServiceKey) => void;
};

export function ServiceAccountPicker(props: PickerProps) {
  return CROSS_SERVICE_LOGIN_ENABLED ? <EnabledServiceAccountPicker {...props} /> : null;
}

function EnabledServiceAccountPicker({ current, available, busy = false, onChoose }: {
  current: ServiceKey;
  available: readonly ServiceKey[];
  busy?: boolean;
  onChoose: (service: ServiceKey) => void;
}) {
  const signedIn = useServiceAccountSessions(current, available);
  const history = useSignInHistory(current);
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ top: 0, left: 0, width: 0, maxHeight: 0, above: false });
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const firstFocus = useRef<'first' | 'last'>('first');
  const menuId = useId();
  const used = new Set(history.flatMap(row => row.methods));
  const lastMethod = history[0]?.method;
  const choices = SERVICE_BRANDS.filter(service => service.key !== current && available.includes(service.key) && signedIn.includes(service.key));
  const previousService = choices.find(service => service.key === lastMethod);
  const serviceWasLastUsed = Boolean(previousService) || lastMethod === 'service_account';
  const choiceKey = choices.map(service => service.key).join(',');
  useLayoutEffect(() => {
    if (!open) return;
    if (busy || choices.length < 2) { setOpen(false); return; }
    const positionPanel = () => {
      const anchor = trigger.current?.getBoundingClientRect();
      if (!anchor) return;
      const viewport = window.visualViewport;
      const viewportTop = viewport?.offsetTop ?? 0;
      const viewportLeft = viewport?.offsetLeft ?? 0;
      const viewportWidth = viewport?.width ?? document.documentElement.clientWidth;
      const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight);
      if (anchor.bottom <= viewportTop || anchor.top >= viewportBottom) { setOpen(false); return; }
      const below = Math.max(0, viewportBottom - anchor.bottom - 20);
      const above = Math.max(0, anchor.top - viewportTop - 20);
      const naturalHeight = choices.length * 44 + (choices.length - 1) * 2 + 14;
      const flip = below < naturalHeight && above > below;
      const height = Math.min(naturalHeight, flip ? above : below);
      const width = Math.min(anchor.width, viewportWidth - 24);
      setPosition({
        width, maxHeight: height, above: flip,
        left: Math.max(viewportLeft + 12, Math.min(anchor.left, viewportLeft + viewportWidth - width - 12)),
        top: flip ? anchor.top - height - 8 : anchor.bottom + 8,
      });
    };
    positionPanel();
    const items = panel.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]');
    const item = firstFocus.current === 'last' ? items?.[items.length - 1] : items?.[0];
    item?.focus({ preventScroll: true });
    const dismiss = (event: PointerEvent | FocusEvent) => {
      if (event.target instanceof Node && !panel.current?.contains(event.target) && !trigger.current?.contains(event.target)) setOpen(false);
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setOpen(false);
        trigger.current?.focus({ preventScroll: true });
      }
    };
    const observer = new ResizeObserver(positionPanel);
    if (trigger.current) observer.observe(trigger.current);
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    document.addEventListener('keydown', escape);
    window.addEventListener('resize', positionPanel);
    window.addEventListener('scroll', positionPanel, true);
    window.visualViewport?.addEventListener('resize', positionPanel);
    window.visualViewport?.addEventListener('scroll', positionPanel);
    return () => {
      observer.disconnect();
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
      document.removeEventListener('keydown', escape);
      window.removeEventListener('resize', positionPanel);
      window.removeEventListener('scroll', positionPanel, true);
      window.visualViewport?.removeEventListener('resize', positionPanel);
      window.visualViewport?.removeEventListener('scroll', positionPanel);
    };
  }, [open, busy, choiceKey]);
  if (!choices.length) return null;
  const tag = (service: ServiceKey) => used.has(service) && <span className="cs-auth-method-tag">{lastMethod === service ? 'Last used' : 'Used before'}</span>;
  const choose = (service: ServiceKey) => {
    if (busy) return;
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
    stageServiceSignIn(current, service);
    onChoose(service);
  };
  const buttons = choices.map(service => <button className="auth-federation-button" type="button" key={service.key} disabled={busy} role={choices.length > 1 ? 'menuitem' : undefined} aria-label={`Sign in with ${service.label}`} aria-description={used.has(service.key) ? lastMethod === service.key ? 'Last used on this browser' : 'Used before on this browser' : undefined} onClick={() => choose(service.key)}>
      <img src={brandLogos[service.key]} width="24" height="24" alt="" />
      <span className="auth-account-picker__label">{choices.length === 1 ? `Sign in with ${service.label}` : service.label}</span>{tag(service.key)}
    </button>);
  const navigate = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    let next: number;
    if (event.key === 'ArrowDown') next = (index + 1) % items.length;
    else if (event.key === 'ArrowUp') next = (index - 1 + items.length) % items.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = items.length - 1;
    else if (event.key === 'Tab') {
      event.preventDefault();
      const controls = Array.from(document.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), input:not(:disabled), summary, [tabindex="0"]')).filter(node => !panel.current?.contains(node) && node.getClientRects().length > 0);
      const target = event.shiftKey ? trigger.current : controls[controls.indexOf(trigger.current!) + 1];
      setOpen(false);
      (target ?? trigger.current)?.focus({ preventScroll: true });
      return;
    } else return;
    event.preventDefault();
    items[next]?.focus({ preventScroll: true });
    items[next]?.scrollIntoView({ block: 'nearest' });
  };
  return <div className="auth-account-picker">
    {choices.length === 1 ? <fieldset disabled={busy} className="auth-account-picker__choices" aria-label="Service sign-in options">{buttons}</fieldset> : <div className="auth-account-picker__dropdown">
      <button className="auth-account-picker__trigger" ref={trigger} type="button" disabled={busy} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined} aria-description={serviceWasLastUsed ? `Last used on this browser${previousService ? `: ${previousService.label}` : ''}` : undefined}
        onClick={() => { firstFocus.current = 'first'; setOpen(value => !value); }}
        onKeyDown={event => { if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); firstFocus.current = event.key === 'ArrowUp' ? 'last' : 'first'; setOpen(true); } }}>
        {previousService ? <img src={brandLogos[previousService.key]} width="24" height="24" alt="" /> : <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><circle cx="9" cy="8" r="3" /><path d="M3.5 20v-2a5.5 5.5 0 0 1 11 0v2M16 5a3 3 0 0 1 0 6m1 3a5 5 0 0 1 3.5 4.8V20" strokeLinecap="round" /></svg>}
        <span className="auth-account-picker__label">Sign in with</span>
        {serviceWasLastUsed && <span className="cs-auth-method-tag">Last used</span>}
        <svg className="auth-account-picker__chevron" width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m4 6 4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </button>
      {open && !busy && createPortal(<div ref={panel} id={menuId} className="cs-account-menu auth-account-picker__choices" role="menu" aria-label="Other service accounts" data-side={position.above ? 'top' : 'bottom'} style={{ top: position.top, left: position.left, width: position.width || 240, maxHeight: position.width ? position.maxHeight : undefined }} onKeyDown={navigate}>{buttons}</div>, document.body)}
    </div>}
  </div>;
}
