import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import vm from "node:vm";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const require = createRequire(import.meta.url);
function load(file, dependencies = {}, globals = {}) {
  const source = readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2023, jsx: ts.JsxEmit.ReactJSX,
  } });
  const sandbox = { exports: {}, URL, URLSearchParams, ...globals, require: name => {
    if (Object.hasOwn(dependencies, name)) return dependencies[name];
    if (name.endsWith(".css")) return {};
    assert.ok(!name.startsWith("."), `Unexpected dependency: ${name}`);
    return require(name);
  } };
  vm.runInNewContext(compiled.outputText, sandbox, { filename: file });
  return sandbox.exports;
}
const policy = load("src/lib/crossServiceLogin.ts");
const forbidden = () => assert.fail("Disabled cross-login must not be invoked");
function browser() {
  const values = new Map([
    ["notes:pending-messenger-link", "retired-ticket"],
    ["cs:pending-sign-in-method:v1:docs", "retired-hint"],
    ["native-session", "preserve-me"],
  ]);
  return { values, sessionStorage: {
    getItem: key => values.get(key) ?? null,
    removeItem: key => values.delete(key),
  } };
}
function pending(window) {
  return load("src/features/auth/pendingServiceLink.ts", {
    "../../lib/crossServiceLogin": policy,
  }, { window });
}

test("retired tickets cannot affect native sign-in or erase unrelated state", () => {
  assert.equal(policy.CROSS_SERVICE_LOGIN_ENABLED, false);
  const window = browser();
  assert.equal(pending(window).pendingServiceLink(), null);
  assert.deepEqual([...window.values], [["native-session", "preserve-me"]]);
});

test("blocked browser storage does not prevent native sign-in", () => {
  const window = { get sessionStorage() { throw new Error("Storage blocked"); } };
  assert.equal(pending(window).pendingServiceLink(), null);
});

test("old federation APIs and session discovery cannot make network requests", async () => {
  const api = load("src/features/auth/api.ts", {
    "../../lib/crossServiceLogin": policy,
    "../../api/client": { AUTH_BASE_URL: "/api/v1/", authClient: { post: forbidden, get: forbidden } },
    "./store": {},
  }, { fetch: forbidden });
  assert.equal((await api.getMessengerFederationStatusApi()).enabled, false);
  assert.equal((await api.getFederationSessionAccountApi("invalid retired URL")).signed_in, false);
  await assert.rejects(api.startMessengerFederationApi(), /currently unavailable/);
  await assert.rejects(api.completeMessengerFederationApi("old-ticket"), /currently unavailable/);
});

test("native password and email-code APIs still use the Docs auth client", async () => {
  const requests = [];
  const api = load("src/features/auth/api.ts", {
    "../../lib/crossServiceLogin": policy,
    "../../api/client": { AUTH_BASE_URL: "/api/v1/", authClient: { post: async (url, payload) => {
      requests.push({ url, payload }); return { data: { native: true } };
    } } }, "./store": {},
  });
  assert.equal((await api.loginApi({ email: "member@example.com", password: "test-password" })).native, true);
  assert.equal((await api.passwordlessStartApi({ email: "member@example.com" })).native, true);
  assert.equal((await api.passwordlessConfirmApi({ email: "member@example.com", code: "123456", challenge_id: "challenge" })).native, true);
  assert.deepEqual(requests.map(row => row.url), ["auth/token/", "auth/passwordless/start/", "auth/passwordless/confirm/"]);
});

test("remembered service accounts cannot render a cross-login picker", () => {
  const { ServiceAccountPicker } = load("src/components/auth/ServiceAccountPicker.tsx", {
    "../../lib/crossServiceLogin": policy,
    "../navigation/serviceBrands": {},
    "../../lib/serviceAccountSessions": { useServiceAccountSessions: forbidden },
    "../../lib/signInHistory": { useSignInHistory: forbidden, stageServiceSignIn: forbidden },
  });
  assert.equal(renderToStaticMarkup(React.createElement(ServiceAccountPicker, {
    current: "docs", available: ["connect", "mail"], onChoose: forbidden,
  })), "");
});

test("authenticator challenges still wait for verified second-factor credentials", async () => {
  let challenge, settled = false;
  const mfa = load("src/lib/authMfa.ts", {}, {
    CustomEvent, window: { dispatchEvent: event => { challenge = event.detail; } },
  });
  const result = mfa.completeMfa({ requires_mfa: true, challenge_token: "native-challenge" }, async payload => {
    assert.equal(payload.challenge_token, "native-challenge");
    assert.equal(payload.code, "123456");
    return { access: "verified-access", refresh: "verified-refresh" };
  });
  result.then(() => { settled = true; });
  await Promise.resolve();
  assert.equal(settled, false);
  challenge.resolve(await challenge.verify("123456"));
  assert.equal((await result).access, "verified-access");
});

// Exercise the page's native submit callback while retaining state across renders.
// Child form rendering is covered by the shared form; no DOM or real API is used.
function hooks() {
  const values = [], effects = [];
  let cursor = 0;
  return { effects, reset: () => { cursor = 0; }, react: { ...React,
    useState: initial => {
      const index = cursor++;
      if (!(index in values)) values[index] = initial;
      return [values[index], value => { values[index] = typeof value === "function" ? value(values[index]) : value; }];
    },
    useMemo: fn => fn(), useRef: value => ({ current: value }),
    useEffect: effect => { effects.push(effect); },
  } };
}
function find(node, type) {
  if (!node || typeof node !== "object") return null;
  if (node.type === type) return node;
  const children = Array.isArray(node) ? node : [node.props?.children];
  for (const child of children) { const match = find(child, type); if (match) return match; }
  return null;
}

test("native password sign-in ignores an old linking URL and a stale ticket", async () => {
  const window = browser(), state = hooks(), saved = [], destinations = [], methods = [];
  const PasswordForm = () => null;
  const Page = load("src/pages/AuthRedirectPage.tsx", {
    react: state.react,
    "react-router-dom": { useNavigate: () => (...args) => destinations.push(args), useSearchParams: () => [new URLSearchParams("link=messenger&next=/dashboard")] },
    "../components/auth/EmailCodeLogin": {}, "../lib/authCodeState": {},
    "../lib/authReturnPath": load("src/lib/authReturnPath.ts"),
    "../components/auth/AuthScreen": { AuthScreen: () => null, AuthPasswordForm: PasswordForm },
    "../lib/signInHistory": { accountLinkMessage: forbidden, rememberSuccessfulSignIn: async (...args) => methods.push(args) },
    "../features/auth/api": { loginApi: async () => ({ access: "native-access", refresh: "native-refresh", user: { email: "member@example.com" } }), getMessengerFederationStatusApi: forbidden, completeMessengerFederationApi: forbidden, startMessengerFederationApi: forbidden },
    "../features/auth/store": { saveTokens: (...tokens) => saved.push(tokens) },
    "../components/auth/ServiceAccountPicker": { ServiceAccountPicker: forbidden },
    "../lib/rememberedAccounts": { rememberAccount: forbidden },
    "../lib/crossServiceLogin": policy, "../features/auth/pendingServiceLink": pending(window),
  }, { window }).default;
  const render = () => { state.reset(); return Page({ mode: "login" }); };
  const first = render();
  assert.equal(first.props.description, undefined);
  for (const effect of state.effects.splice(0)) effect();
  const form = find(first, PasswordForm);
  form.props.email.onChange({ target: { value: "member@example.com" } });
  form.props.password.onChange({ target: { value: "test-password" } });
  window.values.set("notes:pending-messenger-link", "ticket-added-after-mount");
  await find(render(), PasswordForm).props.onSubmit({ preventDefault() {} });
  assert.deepEqual(saved, [["native-access", "native-refresh"]]);
  assert.equal(methods[0][2], "password");
  assert.equal(destinations[0][0], "/dashboard");
  assert.equal(window.values.has("notes:pending-messenger-link"), false);
});

test("old federation callback links cannot exchange tickets or store credentials", () => {
  const window = browser(), state = hooks(), replaced = [], destinations = [];
  window.location = { pathname: "/auth/messenger/callback" };
  window.history = { replaceState: (...args) => replaced.push(args) };
  const Page = load("src/pages/MessengerFederationCallbackPage.tsx", {
    react: state.react,
    "react-router-dom": { useNavigate: () => (...args) => destinations.push(args), useSearchParams: () => [new URLSearchParams("ticket=retired-ticket")] },
    "../features/auth/api": { completeMessengerFederationApi: forbidden },
    "../features/auth/store": { saveTokens: forbidden },
    "../components/auth/AuthScreen": { AuthScreen: () => null },
    "../lib/rememberedAccounts": { rememberAccount: forbidden },
    "../lib/signInHistory": { rememberServiceSignIn: forbidden },
    "../lib/crossServiceLogin": policy,
    "../features/auth/pendingServiceLink": pending(window),
  }, { window }).default;
  const page = Page();
  assert.equal(page.props.title, "Sign-in unavailable");
  for (const effect of state.effects) effect();
  assert.equal(replaced[0][2], "/auth/messenger/callback");
  assert.equal(window.values.has("notes:pending-messenger-link"), false);
  page.props.children.props.onClick();
  assert.equal(destinations[0][0], "/login");
});
