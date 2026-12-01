export function localAuthUrl(mode: "login" | "signup" = "login"): string {
  const path = mode === "signup" ? "/signup" : "/login";
  return typeof window === "undefined" ? path : `${window.location.origin}${path}`;
}

export function localLogoutUrl(): string {
  return typeof window === "undefined" ? "/login" : `${window.location.origin}/login`;
}

export function redirectToLocalAuth(mode: "login" | "signup" = "login"): void {
  window.location.assign(localAuthUrl(mode));
}

export function redirectToLocalLogout(): void {
  window.location.assign(localLogoutUrl());
}
