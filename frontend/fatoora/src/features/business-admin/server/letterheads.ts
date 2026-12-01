import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";

export type LetterheadMargins = {
  top: string;
  right: string;
  bottom: string;
  left: string;
};

export type LetterheadVersion = {
  id: string;
  version: number;
  status: "draft" | "processing" | "ready" | "failed" | string;
  calibrationRevision: number;
  calibratedAt?: string | null;
  originalFilename: string;
  mimeType: string;
  sizeBytes: number;
  checksum: string;
  paperSize: "a4" | "letter" | "legal" | string;
  orientation: "portrait" | "landscape" | string;
  pageMode: "single" | "first_continuation" | string;
  pageCount: number;
  firstPageIndex: number;
  continuationPageIndex?: number | null;
  firstMarginsMm: LetterheadMargins;
  continuationMarginsMm: LetterheadMargins;
  previewAvailable: boolean;
  sourceUrl: string;
  previewUrl: string;
  imageWidthPx?: number | null;
  imageHeightPx?: number | null;
  createdAt: string;
  updatedAt: string;
};

export type LetterheadProfile = {
  id: string;
  name: string;
  description: string;
  locale: string;
  isActive: boolean;
  archivedAt?: string | null;
  currentVersionId?: string | null;
  isBusinessDefault: boolean;
  defaultDefinitionCodes: string[];
  currentVersion?: LetterheadVersion | null;
  versions: LetterheadVersion[];
  createdAt: string;
  updatedAt: string;
};

export type LetterheadLibrarySnapshot = {
  businessId: string;
  canManage: boolean;
  businessDefaultProfileId?: string | null;
  profiles: LetterheadProfile[];
  uploadPolicy: {
    allowedExtensions: string[];
    maxFileSizeBytes: number;
    maxFileSizeMb: number;
    maxPdfPages: number;
    maxImageEdgePx: number;
    supportedPageModes: string[];
  };
};

export type LetterheadUploadInput = {
  name: string;
  description?: string;
  locale?: string;
  paperSize: "a4" | "letter" | "legal";
  orientation: "portrait" | "landscape";
  pageMode: "single" | "first_continuation";
  file: File;
};

export type LetterheadVersionUploadInput = Omit<LetterheadUploadInput, "name" | "description" | "locale">;

export type LetterheadCalibrationInput = {
  expectedCalibrationRevision: number;
  firstMarginsMm: LetterheadMargins;
  continuationMarginsMm: LetterheadMargins;
};

function formData(input: LetterheadUploadInput | LetterheadVersionUploadInput) {
  const data = new FormData();
  if ("name" in input) {
    data.set("name", input.name);
    data.set("description", input.description ?? "");
    data.set("locale", input.locale ?? "any");
  }
  data.set("paper_size", input.paperSize);
  data.set("orientation", input.orientation);
  data.set("page_mode", input.pageMode);
  data.set("file", input.file);
  return data;
}

export async function getLetterheadLibrary(businessId: string): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.get<LetterheadLibrarySnapshot>(`business-accounts/${businessId}/letterheads/`);
  return response.data;
}

export async function createLetterheadProfile(input: { businessId: string; upload: LetterheadUploadInput }): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.post<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/`,
    formData(input.upload),
  );
  return response.data;
}

export async function updateLetterheadProfile(input: {
  businessId: string;
  profileId: string;
  name: string;
  description: string;
  locale: string;
}): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.patch<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/${input.profileId}/`,
    { name: input.name, description: input.description, locale: input.locale },
  );
  return response.data;
}

export async function uploadLetterheadVersion(input: {
  businessId: string;
  profileId: string;
  upload: LetterheadVersionUploadInput;
}): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.post<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/${input.profileId}/versions/`,
    formData(input.upload),
  );
  return response.data;
}

export async function calibrateLetterheadVersion(input: {
  businessId: string;
  profileId: string;
  versionId: string;
  calibration: LetterheadCalibrationInput;
}): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.patch<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/${input.profileId}/versions/${input.versionId}/calibration/`,
    input.calibration,
  );
  return response.data;
}

export async function archiveLetterheadProfile(input: { businessId: string; profileId: string }): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.post<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/${input.profileId}/archive/`,
  );
  return response.data;
}

export async function restoreLetterheadProfile(input: { businessId: string; profileId: string }): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.post<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/${input.profileId}/restore/`,
  );
  return response.data;
}

export async function setLetterheadDefault(input: { businessId: string; profileId: string; definitionCode?: string | null }): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.put<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/defaults/`,
    { profile_id: input.profileId, definition_code: input.definitionCode ?? null },
  );
  return response.data;
}

export async function clearLetterheadDefault(input: { businessId: string; definitionCode?: string | null }): Promise<LetterheadLibrarySnapshot> {
  const response = await apiClient.delete<LetterheadLibrarySnapshot>(
    `business-accounts/${input.businessId}/letterheads/defaults/`,
    { params: input.definitionCode ? { definition_code: input.definitionCode } : undefined },
  );
  return response.data;
}

export async function getLetterheadAsset(assetUrl: string): Promise<Blob> {
  const response = await apiClient.get<Blob>(assetUrl, { responseType: "blob" });
  return response.data;
}

function updateCache(queryClient: ReturnType<typeof useQueryClient>, businessId: string, snapshot: LetterheadLibrarySnapshot) {
  queryClient.setQueryData(["business-letterheads", businessId], snapshot);
}

export function useLetterheadLibrary(businessId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["business-letterheads", businessId],
    queryFn: () => getLetterheadLibrary(businessId as string),
    enabled: enabled && Boolean(businessId),
    staleTime: 15_000,
  });
}

export function useCreateLetterheadProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createLetterheadProfile,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useUpdateLetterheadProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: updateLetterheadProfile,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useUploadLetterheadVersion() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: uploadLetterheadVersion,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useCalibrateLetterheadVersion() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: calibrateLetterheadVersion,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useArchiveLetterheadProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: archiveLetterheadProfile,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useRestoreLetterheadProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: restoreLetterheadProfile,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useSetLetterheadDefault() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: setLetterheadDefault,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}

export function useClearLetterheadDefault() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: clearLetterheadDefault,
    onSuccess: (snapshot, variables) => updateCache(queryClient, variables.businessId, snapshot),
  });
}
