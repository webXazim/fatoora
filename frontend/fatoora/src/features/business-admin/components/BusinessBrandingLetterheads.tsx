import {
  Archive,
  AlertTriangle,
  Check,
  Copy,
  FileImage,
  FileText,
  Image as ImageIcon,
  Pencil,
  Plus,
  RefreshCcw,
  RotateCcw,
  Ruler,
  ShieldCheck,
  Star,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import LetterheadPdfPreview from "./LetterheadPdfPreview";
import PrototypeButton from "../../../workspace/components/PrototypeButton";
import PrototypeConfirmDialog from "../../../workspace/components/PrototypeConfirmDialog";
import PrototypeField from "../../../workspace/components/PrototypeField";
import PrototypeFormDrawer, {
  PrototypeFormCancelButton,
  PrototypeFormFooter,
  PrototypeFormSubmitButton,
} from "../../../workspace/components/PrototypeFormDrawer";
import { PrototypeBackendErrorBanner } from "../../../workspace/components/PrototypeServerState";
import type {
  LetterheadCalibrationInput,
  LetterheadLibrarySnapshot,
  LetterheadMargins,
  LetterheadProfile,
  LetterheadUploadInput,
  LetterheadVersion,
  LetterheadVersionUploadInput,
} from "../server/letterheads";

export type LetterheadAuthority = {
  snapshot?: LetterheadLibrarySnapshot;
  loading: boolean;
  saving: boolean;
  error?: unknown;
  onCreate: (input: LetterheadUploadInput) => Promise<LetterheadLibrarySnapshot>;
  onUpdate: (profileId: string, input: { name: string; description: string; locale: string }) => Promise<LetterheadLibrarySnapshot>;
  onReplace: (profileId: string, input: LetterheadVersionUploadInput) => Promise<LetterheadLibrarySnapshot>;
  onCalibrate: (profileId: string, versionId: string, input: LetterheadCalibrationInput) => Promise<LetterheadLibrarySnapshot>;
  onArchive: (profileId: string) => Promise<LetterheadLibrarySnapshot>;
  onRestore: (profileId: string) => Promise<LetterheadLibrarySnapshot>;
  onSetBusinessDefault: (profileId: string) => Promise<LetterheadLibrarySnapshot>;
  onClearBusinessDefault: () => Promise<LetterheadLibrarySnapshot>;
  onPreview: (assetUrl: string) => Promise<Blob>;
  onReload: () => void;
};

type Props = {
  businessName: string;
  authority?: LetterheadAuthority;
  productionAuthority: boolean;
};

type UploadDraft = {
  name: string;
  description: string;
  locale: string;
  paperSize: "a4" | "letter" | "legal";
  orientation: "portrait" | "landscape";
  pageMode: "single" | "first_continuation";
  file: File | null;
};

const EMPTY_UPLOAD: UploadDraft = {
  name: "",
  description: "",
  locale: "any",
  paperSize: "a4",
  orientation: "portrait",
  pageMode: "single",
  file: null,
};

type CalibrationDraft = {
  expectedCalibrationRevision: number;
  firstMarginsMm: LetterheadMargins;
  continuationMarginsMm: LetterheadMargins;
};

type CalibrationAsset = { url: string; mime: string } | null;
type CalibrationPage = "first" | "continuation";

const PAPER_DIMENSIONS_MM = {
  a4: { width: 210, height: 297 },
  letter: { width: 215.9, height: 279.4 },
  legal: { width: 215.9, height: 355.6 },
} as const;

function cloneMargins(value: LetterheadMargins): LetterheadMargins {
  return { top: String(value.top), right: String(value.right), bottom: String(value.bottom), left: String(value.left) };
}

function calibrationFromVersion(version: LetterheadVersion): CalibrationDraft {
  return {
    expectedCalibrationRevision: version.calibrationRevision ?? 0,
    firstMarginsMm: cloneMargins(version.firstMarginsMm),
    continuationMarginsMm: cloneMargins(version.continuationMarginsMm),
  };
}

function paperDimensions(version: LetterheadVersion) {
  const base = version.paperSize === "letter" ? PAPER_DIMENSIONS_MM.letter : version.paperSize === "legal" ? PAPER_DIMENSIONS_MM.legal : PAPER_DIMENSIONS_MM.a4;
  return version.orientation === "landscape" ? { width: base.height, height: base.width } : base;
}

function marginNumber(value: string) {
  const normalized = value.trim();
  if (!normalized) return Number.NaN;
  const parsed = Number(normalized);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

function marginPercent(value: number, total: number) {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.max(0, Math.min(100, value / total * 100));
}

function safeArea(version: LetterheadVersion, margins: LetterheadMargins) {
  const page = paperDimensions(version);
  const top = marginNumber(margins.top);
  const right = marginNumber(margins.right);
  const bottom = marginNumber(margins.bottom);
  const left = marginNumber(margins.left);
  return {
    page, top, right, bottom, left,
    width: page.width - left - right,
    height: page.height - top - bottom,
  };
}

function calibrationErrors(version: LetterheadVersion, draft: CalibrationDraft) {
  const errors: string[] = [];
  const validate = (label: string, margins: LetterheadMargins) => {
    const area = safeArea(version, margins);
    const values = [area.top, area.right, area.bottom, area.left];
    if (values.some((value) => !Number.isFinite(value) || value < 0 || value > 1000)) {
      errors.push(`${label} margins must be numbers from 0 to 1000 mm.`);
      return;
    }
    if (area.width < 80 || area.height < 90) errors.push(`${label} must leave at least 80 × 90 mm of usable document space.`);
  };
  validate("First page", draft.firstMarginsMm);
  validate("Following pages", draft.continuationMarginsMm);
  return errors;
}

function imageAspectWarning(version: LetterheadVersion) {
  if (!version.imageWidthPx || !version.imageHeightPx) return "";
  const page = paperDimensions(version);
  const sourceRatio = version.imageWidthPx / version.imageHeightPx;
  const pageRatio = page.width / page.height;
  const variance = Math.abs(sourceRatio / pageRatio - 1);
  if (variance <= 0.04) return "";
  return `The uploaded image aspect ratio differs from ${paperLabel(version)}. Re-exporting it at the selected paper ratio will avoid scaling or unused edge space.`;
}

function formatBytes(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`;
}

function formatDate(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" }).format(date);
}

function sourceLabel(version?: LetterheadVersion | null) {
  if (!version) return "No file";
  if (version.mimeType === "application/pdf") return version.pageCount === 2 ? "PDF · 2 pages" : "PDF · 1 page";
  if (version.mimeType === "image/png") return "PNG image";
  if (version.mimeType === "image/webp") return "WebP image";
  return "JPEG image";
}

function paperLabel(version?: LetterheadVersion | null) {
  if (!version) return "—";
  const size = version.paperSize === "a4" ? "A4" : version.paperSize === "letter" ? "US Letter" : "US Legal";
  return `${size} · ${version.orientation === "landscape" ? "Landscape" : "Portrait"}`;
}

function localeLabel(locale: string) {
  if (!locale || locale === "any") return "Any language";
  if (locale === "en") return "English";
  if (locale === "ar") return "Arabic";
  return locale.toUpperCase();
}

function errorText(error: unknown) {
  if (!error) return "";
  if (typeof error === "object" && error && "response" in error) {
    const data = (error as { response?: { data?: { detail?: string; message?: string } } }).response?.data;
    if (data?.detail) return data.detail;
    if (data?.message) return data.message;
  }
  return error instanceof Error ? error.message : "The letterhead operation could not be completed.";
}

function validateUpload(draft: UploadDraft, snapshot?: LetterheadLibrarySnapshot, requireName = true) {
  const errors: string[] = [];
  if (requireName && !draft.name.trim()) errors.push("Enter a letterhead name.");
  if (!draft.file) errors.push("Choose a PDF, PNG, JPG/JPEG, or WebP letterhead file.");
  if (draft.file && snapshot && draft.file.size > snapshot.uploadPolicy.maxFileSizeBytes) {
    errors.push(`Letterhead files are limited to ${formatBytes(snapshot.uploadPolicy.maxFileSizeBytes)}.`);
  }
  if (draft.file) {
    const ext = draft.file.name.split(".").pop()?.toLowerCase() ?? "";
    if (snapshot && !snapshot.uploadPolicy.allowedExtensions.includes(ext)) errors.push("This file type is not supported for letterheads.");
    if (draft.pageMode === "first_continuation" && ext !== "pdf") errors.push("First-page / continuation-page mode requires a two-page PDF.");
  }
  return errors;
}

export default function BusinessBrandingLetterheads({ businessName, authority, productionAuthority }: Props) {
  const [showArchived, setShowArchived] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [createDraft, setCreateDraft] = useState<UploadDraft>(EMPTY_UPLOAD);
  const [createErrors, setCreateErrors] = useState<string[]>([]);
  const [editProfile, setEditProfile] = useState<LetterheadProfile | null>(null);
  const [editDraft, setEditDraft] = useState({ name: "", description: "", locale: "any" });
  const [replaceProfile, setReplaceProfile] = useState<LetterheadProfile | null>(null);
  const [replaceDraft, setReplaceDraft] = useState<UploadDraft>(EMPTY_UPLOAD);
  const [replaceErrors, setReplaceErrors] = useState<string[]>([]);
  const [archiveCandidate, setArchiveCandidate] = useState<LetterheadProfile | null>(null);
  const [feedback, setFeedback] = useState("");
  const [operationError, setOperationError] = useState("");
  const [preview, setPreview] = useState<{ url: string; mime: string; name: string } | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [calibrationProfile, setCalibrationProfile] = useState<LetterheadProfile | null>(null);
  const [calibrationDraft, setCalibrationDraft] = useState<CalibrationDraft | null>(null);
  const [calibrationPage, setCalibrationPage] = useState<CalibrationPage>("first");
  const [calibrationAsset, setCalibrationAsset] = useState<CalibrationAsset>(null);
  const [calibrationLoading, setCalibrationLoading] = useState(false);
  const [calibrationValidation, setCalibrationValidation] = useState<string[]>([]);

  const snapshot = authority?.snapshot;
  const profiles = useMemo(() => (snapshot?.profiles ?? []).filter((profile) => showArchived || !profile.archivedAt), [showArchived, snapshot?.profiles]);
  const activeCount = (snapshot?.profiles ?? []).filter((profile) => profile.isActive && !profile.archivedAt).length;
  const archivedCount = (snapshot?.profiles ?? []).filter((profile) => Boolean(profile.archivedAt)).length;
  const defaultProfile = (snapshot?.profiles ?? []).find((profile) => profile.id === snapshot?.businessDefaultProfileId) ?? null;

  useEffect(() => () => { if (preview?.url) URL.revokeObjectURL(preview.url); }, [preview?.url]);
  useEffect(() => () => { if (calibrationAsset?.url) URL.revokeObjectURL(calibrationAsset.url); }, [calibrationAsset?.url]);

  if (productionAuthority && !authority) {
    return <PrototypeBackendErrorBanner error={new Error("Letterhead library authority is not connected.")} />;
  }
  if (authority?.loading && !snapshot) {
    return <section className="ui-v2-surface ui-v2-branding-letterheads"><div className="ui-v2-branding-letterheads__loading"><RefreshCcw size={17} /><div><strong>Loading letterhead library</strong><span>Reading the business-owned stationery profiles and immutable versions.</span></div></div></section>;
  }
  if (authority?.error && !snapshot) {
    return <PrototypeBackendErrorBanner error={authority.error} onRetry={authority.onReload} />;
  }

  const canManage = snapshot?.canManage ?? !productionAuthority;

  async function run(action: () => Promise<unknown>, success: string) {
    setOperationError("");
    setFeedback("");
    try {
      await action();
      setFeedback(success);
    } catch (error) {
      setOperationError(errorText(error));
      throw error;
    }
  }

  async function submitCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!authority) return;
    const errors = validateUpload(createDraft, snapshot, true);
    setCreateErrors(errors);
    if (errors.length || !createDraft.file) return;
    try {
      await run(() => authority.onCreate({
        name: createDraft.name.trim(), description: createDraft.description.trim(), locale: createDraft.locale,
        paperSize: createDraft.paperSize, orientation: createDraft.orientation, pageMode: createDraft.pageMode, file: createDraft.file as File,
      }), `${createDraft.name.trim()} was added to the letterhead library.`);
      setCreateOpen(false);
      setCreateDraft(EMPTY_UPLOAD);
      setCreateErrors([]);
    } catch (error) { setCreateErrors([errorText(error)]); }
  }

  async function submitEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!authority || !editProfile) return;
    if (!editDraft.name.trim()) return;
    try {
      await run(() => authority.onUpdate(editProfile.id, { ...editDraft, name: editDraft.name.trim(), description: editDraft.description.trim() }), `${editDraft.name.trim()} was updated.`);
      setEditProfile(null);
    } catch { /* feedback is already set */ }
  }

  async function submitReplace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!authority || !replaceProfile) return;
    const errors = validateUpload(replaceDraft, snapshot, false);
    setReplaceErrors(errors);
    if (errors.length || !replaceDraft.file) return;
    try {
      await run(() => authority.onReplace(replaceProfile.id, {
        paperSize: replaceDraft.paperSize, orientation: replaceDraft.orientation, pageMode: replaceDraft.pageMode, file: replaceDraft.file as File,
      }), `Version ${(replaceProfile.currentVersion?.version ?? 0) + 1} of ${replaceProfile.name} is now current.`);
      setReplaceProfile(null);
      setReplaceDraft(EMPTY_UPLOAD);
      setReplaceErrors([]);
    } catch (error) { setReplaceErrors([errorText(error)]); }
  }

  function openEdit(profile: LetterheadProfile) {
    setEditProfile(profile);
    setEditDraft({ name: profile.name, description: profile.description, locale: profile.locale || "any" });
  }

  function openReplace(profile: LetterheadProfile) {
    const current = profile.currentVersion;
    setReplaceProfile(profile);
    setReplaceDraft({
      ...EMPTY_UPLOAD,
      paperSize: (current?.paperSize === "letter" || current?.paperSize === "legal" ? current.paperSize : "a4"),
      orientation: current?.orientation === "landscape" ? "landscape" : "portrait",
      pageMode: current?.pageMode === "first_continuation" ? "first_continuation" : "single",
    });
    setReplaceErrors([]);
  }

  async function openPreview(profile: LetterheadProfile) {
    if (!authority || !profile.currentVersion) return;
    setPreviewLoading(true);
    setOperationError("");
    try {
      const version = profile.currentVersion;
      const blob = await authority.onPreview(version.previewAvailable ? version.previewUrl : version.sourceUrl);
      if (preview?.url) URL.revokeObjectURL(preview.url);
      setPreview({ url: URL.createObjectURL(blob), mime: blob.type || version.mimeType, name: profile.name });
    } catch (error) {
      setOperationError(errorText(error));
    } finally {
      setPreviewLoading(false);
    }
  }

  async function openCalibration(profile: LetterheadProfile) {
    if (!authority || !profile.currentVersion) return;
    const version = profile.currentVersion;
    setCalibrationProfile(profile);
    setCalibrationDraft(calibrationFromVersion(version));
    setCalibrationPage("first");
    setCalibrationValidation([]);
    setCalibrationLoading(true);
    setOperationError("");
    try {
      const assetUrl = version.mimeType === "application/pdf" ? version.sourceUrl : (version.previewAvailable ? version.previewUrl : version.sourceUrl);
      const blob = await authority.onPreview(assetUrl);
      if (calibrationAsset?.url) URL.revokeObjectURL(calibrationAsset.url);
      setCalibrationAsset({ url: URL.createObjectURL(blob), mime: blob.type || version.mimeType });
    } catch (error) {
      setOperationError(errorText(error));
      setCalibrationAsset(null);
    } finally {
      setCalibrationLoading(false);
    }
  }

  function closeCalibration() {
    if (calibrationAsset?.url) URL.revokeObjectURL(calibrationAsset.url);
    setCalibrationAsset(null);
    setCalibrationProfile(null);
    setCalibrationDraft(null);
    setCalibrationValidation([]);
    setCalibrationPage("first");
  }

  async function submitCalibration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!authority || !calibrationProfile?.currentVersion || !calibrationDraft) return;
    const errors = calibrationErrors(calibrationProfile.currentVersion, calibrationDraft);
    setCalibrationValidation(errors);
    if (errors.length) return;
    try {
      await run(
        () => authority.onCalibrate(calibrationProfile.id, calibrationProfile.currentVersion!.id, calibrationDraft),
        `${calibrationProfile.name} safe areas were calibrated.`,
      );
      closeCalibration();
    } catch { /* feedback is already set */ }
  }

  return <div className="ui-v2-company-control-content ui-v2-branding-letterheads">
    <section className="ui-v2-branding-letterheads__hero">
      <div>
        <span className="ui-v2-eyebrow">Business branding</span>
        <h2>Business stationery</h2>
        <p>Upload official stationery once, keep its source private, and make it available to invoices and other CS Fatoora documents. Calibrate the safe area before choosing the letterhead in a document’s Paper menu. Replacing a file creates a new version.</p>
      </div>
      <div className="ui-v2-branding-letterheads__hero-actions">
        {canManage ? <PrototypeButton variant="primary" onClick={() => { setCreateDraft(EMPTY_UPLOAD); setCreateErrors([]); setCreateOpen(true); }}><Plus size={14} />Upload letterhead</PrototypeButton> : null}
      </div>
    </section>

    {operationError ? <div className="ui-v2-branding-letterheads__message" data-tone="danger"><X size={14} /><span>{operationError}</span></div> : null}
    {feedback ? <div className="ui-v2-branding-letterheads__message" data-tone="success"><Check size={14} /><span>{feedback}</span></div> : null}

    <section className="ui-v2-surface ui-v2-branding-letterheads__summary">
      <div><span>Active profiles</span><strong>{activeCount}</strong></div>
      <div><span>Business default</span><strong>{defaultProfile?.name ?? "Not set"}</strong></div>
      <div><span>Archived</span><strong>{archivedCount}</strong></div>
      <div className="ui-v2-branding-letterheads__security"><ShieldCheck size={15} /><span>Private source files · authenticated preview · immutable versions</span></div>
    </section>

    <section className="ui-v2-surface ui-v2-branding-letterheads__library">
      <header>
        <div><h3>Letterhead library</h3><p>{businessName} can keep multiple stationery profiles for different document contexts.</p></div>
        {archivedCount ? <label className="ui-v2-branding-letterheads__archived-toggle"><input type="checkbox" checked={showArchived} onChange={(event) => setShowArchived(event.target.checked)} /><span>Show archived</span></label> : null}
      </header>

      {!profiles.length ? <div className="ui-v2-branding-letterheads__empty"><FileImage size={25} /><div><strong>No letterheads yet</strong><span>Upload an official PDF or image to make the Letterhead output mode useful.</span></div>{canManage ? <PrototypeButton onClick={() => setCreateOpen(true)}><Upload size={14} />Upload first letterhead</PrototypeButton> : null}</div> :
      <div className="ui-v2-branding-letterheads__table-wrap"><table className="ui-v2-branding-letterheads__table"><thead><tr><th>Letterhead</th><th>Source</th><th>Paper</th><th>Usage</th><th>Updated</th><th aria-label="Actions" /></tr></thead><tbody>{profiles.map((profile) => {
        const version = profile.currentVersion;
        const archived = Boolean(profile.archivedAt);
        return <tr key={profile.id} data-archived={archived || undefined}>
          <td><div className="ui-v2-branding-letterheads__identity"><span className="ui-v2-branding-letterheads__file-icon">{version?.mimeType === "application/pdf" ? <FileText size={16} /> : <ImageIcon size={16} />}</span><div><strong>{profile.name}</strong><span>{profile.description || localeLabel(profile.locale)}</span><small>{profile.isBusinessDefault ? <><Star size={11} />Business default</> : archived ? "Archived" : `Version ${version?.version ?? "—"}`}</small></div></div></td>
          <td><strong>{sourceLabel(version)}</strong><span>{version?.originalFilename ?? "—"} · {formatBytes(version?.sizeBytes ?? 0)}</span></td>
          <td><strong>{paperLabel(version)}</strong><span>{version?.pageMode === "first_continuation" ? "Page 1 + continuation" : "Same stationery every page"}</span></td>
          <td><strong>{localeLabel(profile.locale)}</strong><span>{profile.defaultDefinitionCodes.length ? `${profile.defaultDefinitionCodes.length} document-type default${profile.defaultDefinitionCodes.length === 1 ? "" : "s"}` : "No document-type override"}</span></td>
          <td><strong>{formatDate(profile.updatedAt)}</strong><span>{version?.calibrationRevision ? `Calibrated · r${version.calibrationRevision}` : version?.status === "ready" ? "Default safe area" : version?.status ?? "—"}</span></td>
          <td><div className="ui-v2-branding-letterheads__actions">
            <PrototypeButton size="sm" variant="quiet" disabled={previewLoading || !version} onClick={() => { void openPreview(profile); }}>Preview</PrototypeButton>
            {canManage && !archived ? <>
              <PrototypeButton size="sm" variant="quiet" disabled={!version || calibrationLoading} onClick={() => { void openCalibration(profile); }}><Ruler size={13} />Calibrate</PrototypeButton>
              {profile.isBusinessDefault ? <PrototypeButton size="sm" variant="quiet" onClick={() => { void run(() => authority!.onClearBusinessDefault(), "Business default letterhead was cleared.").catch(() => undefined); }}><Star size={13} />Clear default</PrototypeButton> : <PrototypeButton size="sm" variant="quiet" onClick={() => { void run(() => authority!.onSetBusinessDefault(profile.id), `${profile.name} is now the business default.`).catch(() => undefined); }}><Star size={13} />Set default</PrototypeButton>}
              <PrototypeButton size="sm" variant="quiet" onClick={() => openReplace(profile)}><Upload size={13} />Replace</PrototypeButton>
              <PrototypeButton iconOnly size="sm" variant="quiet" aria-label={`Edit ${profile.name}`} onClick={() => openEdit(profile)}><Pencil size={14} /></PrototypeButton>
              <PrototypeButton iconOnly size="sm" variant="quiet" aria-label={`Archive ${profile.name}`} onClick={() => setArchiveCandidate(profile)}><Archive size={14} /></PrototypeButton>
            </> : canManage && archived ? <PrototypeButton size="sm" variant="quiet" onClick={() => { void run(() => authority!.onRestore(profile.id), `${profile.name} was restored.`).catch(() => undefined); }}><RotateCcw size={13} />Restore</PrototypeButton> : null}
          </div></td>
        </tr>;
      })}</tbody></table></div>}
      <footer><span>Accepted: PDF, PNG, JPG/JPEG and WebP · PDF sources may contain up to {snapshot?.uploadPolicy.maxPdfPages ?? 2} pages · maximum {snapshot ? formatBytes(snapshot.uploadPolicy.maxFileSizeBytes) : "15 MB"}.</span></footer>
    </section>

    {createOpen ? <PrototypeFormDrawer eyebrow="Business branding" title="Upload letterhead" description="Create a reusable stationery profile. The source remains private and this upload becomes version 1." size="standard" onClose={() => setCreateOpen(false)} onSubmit={submitCreate} submitting={authority?.saving} dirty={Boolean(createDraft.name || createDraft.description || createDraft.file)} validationErrors={createErrors} footer={<PrototypeFormFooter note={<span>A two-page PDF can use page 1 for the first document page and page 2 for continuation pages.</span>}><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={authority?.saving}>{authority?.saving ? "Uploading…" : "Upload letterhead"}</PrototypeFormSubmitButton></PrototypeFormFooter>}>
      <section><div className="ui-v2-business-admin-editor-title"><FileImage size={15} /><div><strong>Profile</strong><small>Name the stationery so document users can recognize it later.</small></div></div><div className="ui-v2-form-grid"><PrototypeField className="ui-v2-col-8" label="Letterhead name" required value={createDraft.name} onChange={(event) => setCreateDraft((current) => ({ ...current, name: event.target.value }))} /><PrototypeField className="ui-v2-col-4" label="Language" kind="select" value={createDraft.locale} onChange={(event) => setCreateDraft((current) => ({ ...current, locale: event.target.value }))} options={[{ label: "Any language", value: "any" }, { label: "English", value: "en" }, { label: "Arabic", value: "ar" }]} /><PrototypeField className="ui-v2-col-12" label="Description" kind="textarea" rows={3} value={createDraft.description} onChange={(event) => setCreateDraft((current) => ({ ...current, description: event.target.value }))} /></div></section>
      <UploadFileFields draft={createDraft} onChange={setCreateDraft} maxBytes={snapshot?.uploadPolicy.maxFileSizeBytes ?? 15 * 1024 * 1024} />
    </PrototypeFormDrawer> : null}

    {editProfile ? <PrototypeFormDrawer eyebrow="Letterhead library" title={`Edit ${editProfile.name}`} description="Rename or describe the profile without changing its immutable file versions." onClose={() => setEditProfile(null)} onSubmit={submitEdit} submitting={authority?.saving} dirty={editDraft.name !== editProfile.name || editDraft.description !== editProfile.description || editDraft.locale !== editProfile.locale} footer={<PrototypeFormFooter note={<span>Existing document references and version history remain unchanged.</span>}><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!editDraft.name.trim() || authority?.saving}>Save profile</PrototypeFormSubmitButton></PrototypeFormFooter>}>
      <section><div className="ui-v2-form-grid"><PrototypeField className="ui-v2-col-8" label="Letterhead name" required value={editDraft.name} onChange={(event) => setEditDraft((current) => ({ ...current, name: event.target.value }))} /><PrototypeField className="ui-v2-col-4" label="Language" kind="select" value={editDraft.locale} onChange={(event) => setEditDraft((current) => ({ ...current, locale: event.target.value }))} options={[{ label: "Any language", value: "any" }, { label: "English", value: "en" }, { label: "Arabic", value: "ar" }]} /><PrototypeField className="ui-v2-col-12" label="Description" kind="textarea" rows={4} value={editDraft.description} onChange={(event) => setEditDraft((current) => ({ ...current, description: event.target.value }))} /></div></section>
    </PrototypeFormDrawer> : null}

    {replaceProfile ? <PrototypeFormDrawer eyebrow="Immutable versioning" title={`Replace ${replaceProfile.name}`} description={`Upload a new source as version ${(replaceProfile.currentVersion?.version ?? 0) + 1}. Older versions remain retained for historical documents.`} onClose={() => setReplaceProfile(null)} onSubmit={submitReplace} submitting={authority?.saving} dirty={Boolean(replaceDraft.file)} validationErrors={replaceErrors} footer={<PrototypeFormFooter note={<span>The previous source is not overwritten or deleted.</span>}><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!replaceDraft.file || authority?.saving}>Upload new version</PrototypeFormSubmitButton></PrototypeFormFooter>}>
      <UploadFileFields draft={replaceDraft} onChange={setReplaceDraft} maxBytes={snapshot?.uploadPolicy.maxFileSizeBytes ?? 15 * 1024 * 1024} hideName />
    </PrototypeFormDrawer> : null}

    <PrototypeConfirmDialog open={Boolean(archiveCandidate)} title={`Archive ${archiveCandidate?.name ?? "letterhead"}?`} description="It will no longer be available as a new default. Existing versions stay retained, and historical documents can continue to reference them. Any default rules pointing to this profile are cleared." confirmLabel="Archive letterhead" onCancel={() => setArchiveCandidate(null)} busy={authority?.saving} onConfirm={() => { if (!archiveCandidate || !authority) return; const name=archiveCandidate.name; void run(() => authority.onArchive(archiveCandidate.id), `${name} was archived.`).then(() => setArchiveCandidate(null)).catch(() => undefined); }} />

    {calibrationProfile?.currentVersion && calibrationDraft ? <LetterheadCalibrationDialog
      profile={calibrationProfile}
      version={calibrationProfile.currentVersion}
      draft={calibrationDraft}
      onDraftChange={(updater) => setCalibrationDraft((current) => current ? updater(current) : current)}
      page={calibrationPage}
      onPageChange={setCalibrationPage}
      asset={calibrationAsset}
      loadingAsset={calibrationLoading}
      saving={Boolean(authority?.saving)}
      errors={calibrationValidation}
      onClose={closeCalibration}
      onSubmit={submitCalibration}
    /> : null}

    {preview ? <div className="ui-v2-branding-letterheads__preview-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPreview(null); }}><section className="ui-v2-branding-letterheads__preview" role="dialog" aria-modal="true" aria-label={`${preview.name} preview`}><header><div><span className="ui-v2-eyebrow">Private preview</span><h3>{preview.name}</h3></div><PrototypeButton iconOnly size="sm" variant="quiet" aria-label="Close preview" onClick={() => setPreview(null)}><X size={16} /></PrototypeButton></header><div className="ui-v2-branding-letterheads__preview-stage">{preview.mime === "application/pdf" ? <LetterheadPdfPreview title={`${preview.name} PDF preview`} url={preview.url} /> : <img src={preview.url} alt={`${preview.name} letterhead preview`} />}</div></section></div> : null}
  </div>;
}

function UploadFileFields({ draft, onChange, maxBytes, hideName = false }: { draft: UploadDraft; onChange: (next: UploadDraft | ((current: UploadDraft) => UploadDraft)) => void; maxBytes: number; hideName?: boolean }) {
  return <section>
    <div className="ui-v2-business-admin-editor-title"><Upload size={15} /><div><strong>Source & page use</strong><small>CS Fatoora validates the real file content. Source files stay private and are never exposed as public storage URLs.</small></div></div>
    <div className="ui-v2-form-grid">
      <div className="ui-v2-field ui-v2-col-12"><div className="ui-v2-field__label-row"><label className="ui-v2-field__label">Letterhead file <span className="ui-v2-field__required">*</span></label></div><label className="ui-v2-branding-letterheads__file-input"><input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp" onChange={(event) => { const file=event.target.files?.[0] ?? null; onChange((current) => ({ ...current, file, ...(!hideName && file && !current.name.trim() ? { name: file.name.replace(/\.[^.]+$/, "") } : {}) })); }} /><span><Upload size={16} /><strong>{draft.file?.name ?? "Choose PDF or image"}</strong><small>{draft.file ? `${formatBytes(draft.file.size)} selected` : `PDF, PNG, JPG/JPEG or WebP · up to ${formatBytes(maxBytes)}`}</small></span></label></div>
      <PrototypeField className="ui-v2-col-4" label="Paper size" kind="select" value={draft.paperSize} onChange={(event) => onChange((current) => ({ ...current, paperSize: event.target.value as UploadDraft["paperSize"] }))} options={[{ label: "A4", value: "a4" }, { label: "US Letter", value: "letter" }, { label: "US Legal", value: "legal" }]} />
      <PrototypeField className="ui-v2-col-4" label="Orientation" kind="select" value={draft.orientation} onChange={(event) => onChange((current) => ({ ...current, orientation: event.target.value as UploadDraft["orientation"] }))} options={[{ label: "Portrait", value: "portrait" }, { label: "Landscape", value: "landscape" }]} />
      <PrototypeField className="ui-v2-col-4" label="Page usage" kind="select" value={draft.pageMode} onChange={(event) => onChange((current) => ({ ...current, pageMode: event.target.value as UploadDraft["pageMode"] }))} options={[{ label: "Same on every page", value: "single" }, { label: "Page 1 + continuation", value: "first_continuation" }]} help={draft.pageMode === "first_continuation" ? "Requires a two-page PDF." : "The same stationery is used on all document pages."} />
    </div>
  </section>;
}

type CalibrationDialogProps = {
  profile: LetterheadProfile;
  version: LetterheadVersion;
  draft: CalibrationDraft;
  onDraftChange: (updater: (current: CalibrationDraft) => CalibrationDraft) => void;
  page: CalibrationPage;
  onPageChange: (page: CalibrationPage) => void;
  asset: CalibrationAsset;
  loadingAsset: boolean;
  saving: boolean;
  errors: string[];
  onClose: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
};

function LetterheadCalibrationDialog({
  profile,
  version,
  draft,
  onDraftChange,
  page,
  onPageChange,
  asset,
  loadingAsset,
  saving,
  errors,
  onClose,
  onSubmit,
}: CalibrationDialogProps) {
  const margins = page === "first" ? draft.firstMarginsMm : draft.continuationMarginsMm;
  const area = safeArea(version, margins);
  const aspectWarning = imageAspectWarning(version);
  const localErrors = calibrationErrors(version, draft);
  const dirty = JSON.stringify(calibrationFromVersion(version)) !== JSON.stringify(draft);
  const paper = area.page;
  const updateMargins = (edge: keyof LetterheadMargins, value: string) => {
    onDraftChange((current) => {
      const key = page === "first" ? "firstMarginsMm" : "continuationMarginsMm";
      return { ...current, [key]: { ...current[key], [edge]: value } };
    });
  };
  const previewPage = page === "first" ? (version.firstPageIndex || 1) : (version.pageMode === "first_continuation" ? (version.continuationPageIndex ?? 2) : (version.firstPageIndex || 1));
  const safeStyle = {
    top: `${marginPercent(area.top, paper.height)}%`,
    right: `${marginPercent(area.right, paper.width)}%`,
    bottom: `${marginPercent(area.bottom, paper.height)}%`,
    left: `${marginPercent(area.left, paper.width)}%`,
  };

  return <div className="ui-v2-letterhead-calibration-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
    <form className="ui-v2-letterhead-calibration" role="dialog" aria-modal="true" aria-label={`Calibrate ${profile.name}`} onSubmit={onSubmit}>
      <header className="ui-v2-letterhead-calibration__header">
        <div>
          <span className="ui-v2-eyebrow">Letterhead calibration</span>
          <h3>{profile.name}</h3>
          <p>Reserve safe document space without changing the uploaded stationery source.</p>
        </div>
        <PrototypeButton type="button" iconOnly size="sm" variant="quiet" aria-label="Close calibration" disabled={saving} onClick={onClose}><X size={16} /></PrototypeButton>
      </header>

      <div className="ui-v2-letterhead-calibration__body">
        <section className="ui-v2-letterhead-calibration__preview-pane">
          <div className="ui-v2-letterhead-calibration__page-switch" role="tablist" aria-label="Page calibration">
            <button type="button" role="tab" aria-selected={page === "first"} data-active={page === "first" || undefined} onClick={() => onPageChange("first")}>First page</button>
            <button type="button" role="tab" aria-selected={page === "continuation"} data-active={page === "continuation" || undefined} onClick={() => onPageChange("continuation")}>{version.pageMode === "first_continuation" ? "Continuation page" : "Following pages"}</button>
          </div>
          <div className="ui-v2-letterhead-calibration__paper-shell">
            <div className="ui-v2-letterhead-calibration__paper" style={{ aspectRatio: `${paper.width} / ${paper.height}` }}>
              {loadingAsset ? <div className="ui-v2-letterhead-calibration__asset-state"><RefreshCcw size={18} /><span>Loading private stationery preview…</span></div> : asset ? <>
                {asset.mime === "application/pdf" ? <LetterheadPdfPreview title={`${profile.name} page ${previewPage}`} url={asset.url} page={previewPage} /> : <img src={asset.url} alt="" aria-hidden="true" />}
              </> : <div className="ui-v2-letterhead-calibration__asset-state"><FileImage size={20} /><span>Preview unavailable. You can still calibrate using the paper guides.</span></div>}
              <div className="ui-v2-letterhead-calibration__safe-area" style={safeStyle}>
                <span className="ui-v2-letterhead-calibration__safe-label">Document safe area</span>
                <div className="ui-v2-letterhead-calibration__sample" aria-hidden="true">
                  <div className="ui-v2-letterhead-calibration__sample-heading" />
                  <div className="ui-v2-letterhead-calibration__sample-meta"><i /><i /></div>
                  <div className="ui-v2-letterhead-calibration__sample-table"><i /><i /><i /><i /></div>
                  <div className="ui-v2-letterhead-calibration__sample-total" />
                  <div className="ui-v2-letterhead-calibration__sample-footer" />
                </div>
              </div>
            </div>
          </div>
          <div className="ui-v2-letterhead-calibration__legend">
            <span><i />Safe content boundary</span>
            <span>{paper.width.toFixed(1)} × {paper.height.toFixed(1)} mm</span>
            <span>{version.pageMode === "first_continuation" ? `PDF page ${previewPage}` : "Same stationery source"}</span>
          </div>
        </section>

        <aside className="ui-v2-letterhead-calibration__controls">
          <div className="ui-v2-letterhead-calibration__control-heading">
            <div><Ruler size={15} /><span><strong>{page === "first" ? "First page" : version.pageMode === "first_continuation" ? "Continuation page" : "Following pages"}</strong><small>Content clearance in millimetres</small></span></div>
            {page === "continuation" ? <PrototypeButton type="button" size="sm" variant="quiet" onClick={() => onDraftChange((current) => ({ ...current, continuationMarginsMm: cloneMargins(current.firstMarginsMm) }))}><Copy size={13} />Copy first page</PrototypeButton> : null}
          </div>

          <div className="ui-v2-letterhead-calibration__margin-grid">
            <PrototypeField label="Top" type="number" min="0" max="1000" step="0.5" inputMode="decimal" value={margins.top} onChange={(event) => updateMargins("top", event.target.value)} />
            <PrototypeField label="Right" type="number" min="0" max="1000" step="0.5" inputMode="decimal" value={margins.right} onChange={(event) => updateMargins("right", event.target.value)} />
            <PrototypeField label="Bottom" type="number" min="0" max="1000" step="0.5" inputMode="decimal" value={margins.bottom} onChange={(event) => updateMargins("bottom", event.target.value)} />
            <PrototypeField label="Left" type="number" min="0" max="1000" step="0.5" inputMode="decimal" value={margins.left} onChange={(event) => updateMargins("left", event.target.value)} />
          </div>

          <div className="ui-v2-letterhead-calibration__geometry">
            <span>Paper</span><strong>{paperLabel(version)}</strong>
            <span>Usable width</span><strong data-invalid={area.width < 80 || undefined}>{Number.isFinite(area.width) ? `${Math.max(0, area.width).toFixed(1)} mm` : "—"}</strong>
            <span>Usable height</span><strong data-invalid={area.height < 90 || undefined}>{Number.isFinite(area.height) ? `${Math.max(0, area.height).toFixed(1)} mm` : "—"}</strong>
            <span>Calibration revision</span><strong>r{version.calibrationRevision ?? 0}</strong>
          </div>

          {aspectWarning ? <div className="ui-v2-letterhead-calibration__notice" data-tone="warning"><AlertTriangle size={14} /><span>{aspectWarning}</span></div> : null}
          {localErrors.length ? <div className="ui-v2-letterhead-calibration__notice" data-tone="danger"><AlertTriangle size={14} /><span>{localErrors[0]}</span></div> : null}
          {errors.length ? <div className="ui-v2-letterhead-calibration__errors" role="alert">{errors.map((error) => <span key={error}>{error}</span>)}</div> : null}

          <div className="ui-v2-letterhead-calibration__notes">
            <strong>What these guides control</strong>
            <p>The renderer will paginate document content inside this safe area. The uploaded letterhead remains a separate page layer, so headers and footers do not move with invoice content.</p>
            <p>Use the bottom clearance to reserve room for stationery text, the Powered by CS Fatoora footer, or recipient attachment links.</p>
          </div>
        </aside>
      </div>

      <footer className="ui-v2-letterhead-calibration__footer">
        <div><span>Source version {version.version}</span><small>{version.calibratedAt ? `Last calibrated ${formatDate(version.calibratedAt)}` : "Using default safe-area values"}</small></div>
        <div><PrototypeButton type="button" variant="quiet" disabled={saving} onClick={onClose}>Cancel</PrototypeButton><PrototypeButton type="submit" variant="primary" disabled={saving || !dirty || localErrors.length > 0}>{saving ? "Saving…" : "Save calibration"}</PrototypeButton></div>
      </footer>
    </form>
  </div>;
}
