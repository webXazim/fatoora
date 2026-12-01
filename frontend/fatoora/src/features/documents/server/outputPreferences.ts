import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import {
  useLetterheadLibrary,
  type LetterheadProfile,
} from "../../business-admin/server/letterheads";
import type {
  Document,
  DocumentLetterheadSelection,
  DocumentOutputPreferenceInput,
  DocumentPaperLayout,
  DocumentPaperOrientation,
  DocumentPaperSize,
  DocumentVerificationFooter,
} from "../types";

type BuilderOutputState = {
  layout: DocumentPaperLayout;
  footer: DocumentVerificationFooter;
  selection: DocumentLetterheadSelection;
  profileId: string | null;
  paperSize: DocumentPaperSize;
  orientation: DocumentPaperOrientation;
};

export type BuilderOutputPreferencesController = {
  layout: DocumentPaperLayout;
  footer: DocumentVerificationFooter;
  selection: DocumentLetterheadSelection;
  profileId: string | null;
  profileChoice: string;
  paperSize: DocumentPaperSize;
  orientation: DocumentPaperOrientation;
  locked: boolean;
  libraryLoading: boolean;
  libraryError: string;
  readyProfiles: LetterheadProfile[];
  defaultProfile: LetterheadProfile | null;
  resolvedProfile: LetterheadProfile | null;
  validationMessage: string;
  setLayout: (value: string) => void;
  setFooter: (value: string) => void;
  setProfileChoice: (value: string) => void;
  toApiInput: () => DocumentOutputPreferenceInput;
  legacyUiState: Record<string, unknown>;
};

const AUTO_CHOICE = "__auto__";

function normalizedLayout(value: unknown): DocumentPaperLayout {
  return String(value || "").trim().toLowerCase() === "letterhead" ? "letterhead" : "standard";
}

function normalizedFooter(value: unknown): DocumentVerificationFooter {
  return String(value || "").trim().toLowerCase() === "minimal" ? "minimal" : "full";
}

function normalizedPaperSize(value: unknown): DocumentPaperSize {
  const normalized = String(value || "").trim().toLowerCase();
  return normalized === "letter" || normalized === "legal" ? normalized : "a4";
}

function normalizedOrientation(value: unknown): DocumentPaperOrientation {
  return String(value || "").trim().toLowerCase() === "landscape" ? "landscape" : "portrait";
}

function stateFromDocument(documentRecord?: Document | null): BuilderOutputState {
  const typed = documentRecord?.output_preference;
  if (typed) {
    return {
      layout: normalizedLayout(typed.paper_layout),
      footer: normalizedFooter(typed.verification_footer),
      selection: typed.letterhead_selection === "blank" ? "blank" : typed.letterhead_selection === "explicit" ? "explicit" : "auto",
      profileId: typed.letterhead_profile_id ?? null,
      paperSize: normalizedPaperSize(typed.paper_size),
      orientation: normalizedOrientation(typed.orientation),
    };
  }
  const uiState = documentRecord?.ui_state ?? {};
  return {
    layout: normalizedLayout(uiState.layout),
    footer: normalizedFooter(uiState.footer),
    selection: uiState.letterhead_selection === "blank" ? "blank" : "auto",
    profileId: null,
    paperSize: "a4",
    orientation: "portrait",
  };
}

function profileGeometry(profile: LetterheadProfile | null): Pick<BuilderOutputState, "paperSize" | "orientation"> | null {
  const version = profile?.currentVersion;
  if (!version || version.status !== "ready") return null;
  return {
    paperSize: normalizedPaperSize(version.paperSize),
    orientation: normalizedOrientation(version.orientation),
  };
}

export function useBuilderOutputPreferences(
  documentRecord: Document | null | undefined,
  definitionCode: string,
  enabled = true,
): BuilderOutputPreferencesController {
  const runtime = useBackendRuntime();
  const [state, setState] = useState<BuilderOutputState>(() => stateFromDocument(documentRecord));
  const hydratedKeyRef = useRef("");
  const interactedRef = useRef(false);
  const authoritativeBusiness = runtime.mode === "server" && Boolean(runtime.businessId);
  const library = useLetterheadLibrary(runtime.businessId, enabled && authoritativeBusiness);

  useEffect(() => {
    const scope = `${runtime.businessId}:${definitionCode}`;
    const key = `${scope}:${documentRecord?.id ?? "new"}`;
    if (hydratedKeyRef.current === key) return;
    const createdFromThisEditor = hydratedKeyRef.current === `${scope}:new` && Boolean(documentRecord) && interactedRef.current;
    hydratedKeyRef.current = key;
    if (createdFromThisEditor) return;
    interactedRef.current = false;
    setState(stateFromDocument(documentRecord));
  }, [definitionCode, documentRecord, runtime.businessId]);

  const readyProfiles = useMemo(
    () => (library.data?.profiles ?? []).filter((profile) => (
      profile.isActive && !profile.archivedAt && profile.currentVersion?.status === "ready"
    )),
    [library.data?.profiles],
  );

  const defaultProfile = useMemo(() => {
    const definitionDefault = readyProfiles.find((profile) => profile.defaultDefinitionCodes.includes(definitionCode));
    if (definitionDefault) return definitionDefault;
    const businessDefaultId = library.data?.businessDefaultProfileId;
    return readyProfiles.find((profile) => profile.id === businessDefaultId) ?? null;
  }, [definitionCode, library.data?.businessDefaultProfileId, readyProfiles]);

  const resolvedProfile = useMemo(() => {
    if (state.layout !== "letterhead" || state.selection === "blank") return null;
    if (state.selection === "explicit") {
      return readyProfiles.find((profile) => profile.id === state.profileId) ?? null;
    }
    return defaultProfile;
  }, [defaultProfile, readyProfiles, state.layout, state.profileId, state.selection]);

  useEffect(() => {
    if (state.layout !== "letterhead" || !resolvedProfile) return;
    const geometry = profileGeometry(resolvedProfile);
    if (!geometry || (geometry.paperSize === state.paperSize && geometry.orientation === state.orientation)) return;
    setState((current) => ({ ...current, ...geometry }));
  }, [resolvedProfile, state.layout, state.orientation, state.paperSize]);

  const validationMessage = useMemo(() => {
    if (state.layout !== "letterhead" || state.selection === "blank" || documentRecord?.output_preference?.locked_at) return "";
    if (!authoritativeBusiness) return "Letterhead selection requires the production business workspace.";
    if (library.isPending) return "Loading business letterheads…";
    if (library.isError) return "Business letterheads could not be loaded. Standard and blank paper remain available.";
    if (readyProfiles.length === 0) return "Upload and calibrate a ready letterhead in Business Administration before using Letterhead output.";
    if (state.selection === "auto" && !defaultProfile) return "No default letterhead is configured. Choose another paper option.";
    if (state.selection === "explicit" && !resolvedProfile) return "The selected letterhead is unavailable. Choose another ready letterhead.";
    return "";
  }, [authoritativeBusiness, defaultProfile, documentRecord?.output_preference?.locked_at, library.isError, library.isPending, readyProfiles.length, resolvedProfile, state.layout, state.selection]);

  const setLayout = useCallback((value: string) => {
    interactedRef.current = true;
    const layout = normalizedLayout(value);
    setState((current) => {
      if (layout === "standard") return { ...current, layout };
      if (defaultProfile) {
        return { ...current, layout, selection: "auto", profileId: null, ...(profileGeometry(defaultProfile) ?? {}) };
      }
      if (readyProfiles.length === 1) {
        const profile = readyProfiles[0];
        return { ...current, layout, selection: "explicit", profileId: profile.id, ...(profileGeometry(profile) ?? {}) };
      }
      return { ...current, layout, selection: "explicit", profileId: null };
    });
  }, [defaultProfile, readyProfiles]);

  const setFooter = useCallback((value: string) => {
    interactedRef.current = true;
    setState((current) => ({ ...current, footer: normalizedFooter(value) }));
  }, []);

  const setProfileChoice = useCallback((value: string) => {
    interactedRef.current = true;
    if (value === "__standard__" || value === "__blank__") {
      setState((current) => ({
        ...current,
        layout: value === "__blank__" ? "letterhead" : "standard",
        selection: value === "__blank__" ? "blank" : "auto",
        profileId: null,
        paperSize: "a4",
        orientation: "portrait",
      }));
      return;
    }
    if (value === AUTO_CHOICE) {
      setState((current) => ({
        ...current,
        layout: "letterhead",
        selection: "auto",
        profileId: null,
        ...(profileGeometry(defaultProfile) ?? {}),
      }));
      return;
    }
    const profile = readyProfiles.find((item) => item.id === value) ?? null;
    setState((current) => ({
      ...current,
      layout: "letterhead",
      selection: "explicit",
      profileId: profile?.id ?? null,
      ...(profileGeometry(profile) ?? {}),
    }));
  }, [defaultProfile, readyProfiles]);

  const toApiInput = useCallback((): DocumentOutputPreferenceInput => {
    if (validationMessage) throw new Error(validationMessage);
    return {
      paper_layout: state.layout,
      letterhead_selection: state.layout === "letterhead" ? state.selection : "auto",
      letterhead_profile_id: state.layout === "letterhead" && state.selection === "explicit" ? state.profileId : null,
      letterhead_version_id: null,
      verification_footer: state.footer,
      paper_size: state.paperSize,
      orientation: state.orientation,
    };
  }, [state, validationMessage]);

  const legacyUiState = useMemo<Record<string, unknown>>(() => ({
    layout: state.layout,
    footer: state.footer,
    letterhead_selection: state.layout === "letterhead" ? state.selection : "auto",
    letterhead_profile_id: state.layout === "letterhead" && state.selection === "explicit" ? state.profileId : null,
    output_preferences_contract: "typed-v1-upgrade113",
  }), [state.footer, state.layout, state.profileId, state.selection]);

  return {
    layout: state.layout,
    footer: state.footer,
    selection: state.selection,
    profileId: state.profileId,
    profileChoice: state.layout === "standard" ? "__standard__" : state.selection === "blank" ? "__blank__" : state.selection === "auto" ? AUTO_CHOICE : state.profileId ?? "",
    paperSize: state.paperSize,
    orientation: state.orientation,
    locked: Boolean(documentRecord?.output_preference?.locked_at),
    libraryLoading: library.isPending,
    libraryError: library.isError ? "Business letterheads could not be loaded." : "",
    readyProfiles,
    defaultProfile,
    resolvedProfile,
    validationMessage,
    setLayout,
    setFooter,
    setProfileChoice,
    toApiInput,
    legacyUiState,
  };
}
