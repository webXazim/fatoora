export type DocumentFormat = "pdf" | "docx";
export type PreviewDocumentFormat = DocumentFormat;

export interface OptionItem {
  label: string;
  value: string;
}

export type Phase2Lane = "b2b" | "b2c";
export type DocumentMode = "general" | "zatca_phase2_sandbox" | "zatca_phase2_production";
export type Phase2InvoiceProfile = "standard" | "simplified";

export interface DocumentDefinitionListParams {
  workspace?: "phase2" | "general" | string;
  phase2Lane?: Phase2Lane | null;
}

export interface DocumentUiSchemaParams {
  workspace?: "phase2" | string;
  phase2Lane?: Phase2Lane | null;
  invoiceProfile?: Phase2InvoiceProfile | null;
  invoiceExperience?: string | null;
}

export interface DocumentDefinition {
  id: string;
  code: string;
  name: string;
  description?: string;
  module_path?: string;
  category?: string;
  is_enabled?: boolean;
  schema_version?: string;
  phase2_supported?: boolean;
  phase2_lanes?: Phase2Lane[];
  phase2_profiles?: Partial<Record<Phase2Lane, Phase2InvoiceProfile>>;
  capabilities?: {
    formats?: string[];
    allowed_output_formats?: string[];
    supports_preview?: boolean;
    supports_versioning?: boolean;
    [key: string]: unknown;
  };
  supported_formats?: string[];
  ui_schema_url?: string | null;
}

export interface DocumentArtifact {
  id: string;
  kind?: DocumentFormat | string;
  file?: string;
  download_url?: string | null;
  has_file?: boolean;
  storage_mode?: "persisted" | "ephemeral" | string;
  version?: number;
  checksum?: string;
  mime_type?: string;
  size_bytes?: number;
  metadata?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
}

export interface DocumentAttachment {
  id: string;
  document?: string;
  file_url?: string | null;
  display_name?: string | null;
  original_filename?: string;
  label?: string;
  mime_type?: string;
  size_bytes?: number | null;
  checksum?: string;
  is_public_verification_visible?: boolean;
  recipient_download_enabled?: boolean;
  metadata?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
}

export type DocumentPaperLayout = "standard" | "letterhead";
export type DocumentVerificationFooter = "full" | "minimal";
export type DocumentLetterheadSelection = "auto" | "explicit" | "blank";
export type DocumentPaperSize = "a4" | "letter" | "legal";
export type DocumentPaperOrientation = "portrait" | "landscape";

export interface DocumentOutputPreferenceInput {
  paper_layout: DocumentPaperLayout;
  letterhead_selection: DocumentLetterheadSelection;
  letterhead_profile_id?: string | null;
  letterhead_version_id?: string | null;
  verification_footer: DocumentVerificationFooter;
  paper_size: DocumentPaperSize;
  orientation: DocumentPaperOrientation;
}

export interface DocumentOutputPreference extends DocumentOutputPreferenceInput {
  letterhead_profile_name?: string | null;
  letterhead_version_number?: number | null;
  locked_at?: string | null;
}

export interface DocumentUploadPolicy {
  max_files_per_upload: number;
  max_file_size_bytes: number;
  max_file_size_mb: number;
  allowed_extensions: string[];
  accept: string;
  compress_images: boolean;
  image_max_dimension_px: number;
  image_jpeg_quality: number;
}

export interface RelatedDocumentAction {
  action_key: string;
  label: string;
  source_document_code?: string;
  target_document_code: string;
  target_document_name?: string;
  target_definition_id?: string;
  create_mode?: string;
  available: boolean;
  blocked_reason?: string | null;
  primary_relation_type?: string | null;
  headline?: string;
  description?: string;
  when_to_create?: string;
  why_to_create?: string;
  lifecycle_group?: string;
  prefill_supported?: boolean;
  create_supported?: boolean;
  prefill_url?: string | null;
  create_url?: string | null;
  target_document_path?: string | null;
  required_source_statuses?: string[];
  current_source_status?: string | null;
  status_ready?: boolean;
  lifecycle_order?: number | null;
  button_tone?: string | null;
  opens_builder?: boolean;
  creates_directly?: boolean;
}

export interface RelatedDocumentActionsResponse {
  document: {
    id: string;
    document_number?: string;
    definition_code?: string;
    definition_name?: string;
    status?: string;
  };
  actions: RelatedDocumentAction[];
}

export interface DocumentActionAccessDecision {
  allowed: boolean;
  action?: string;
  reason?: string;
  detail?: string;
  plan?: string;
  plan_code?: string;
  checkout_url?: string;
  billing_url?: string;
  upgrade_url?: string;
  trial_available?: boolean;
  trial_active?: boolean;
  [key: string]: unknown;
}

export interface DocumentActionAccessResponse {
  allowed: boolean;
  actions: Record<string, DocumentActionAccessDecision>;
}

export interface RelatedDocumentPrefillResponse {
  source_document: {
    id: string;
    document_number?: string;
    document_code?: string;
    document_name?: string;
    status?: string;
  };
  target_document: {
    definition_id: string;
    definition_code: string;
    definition_name?: string;
  };
  action: {
    action_key: string;
    label: string;
    primary_relation_type?: string | null;
    headline?: string;
    description?: string;
    when_to_create?: string;
    why_to_create?: string;
    lifecycle_group?: string;
  };
  draft: {
    definition: string;
    definition_code: string;
    title?: string | null;
    issue_date?: string | null;
    due_date?: string | null;
    currency?: string | null;
    seller_party?: string | null;
    buyer_party?: string | null;
    input_payload: Record<string, unknown>;
    metadata?: Record<string, unknown>;
    ui_state?: Record<string, unknown>;
  };
}

export interface RelatedDocumentPrefillNavigationState {
  relatedPrefill?: RelatedDocumentPrefillResponse | null;
  flashMessage?: string;
}


export interface ZatcaBusinessAction {
  key: string;
  label: string;
  tone?: "primary" | "secondary" | "danger" | string;
}

export interface ZatcaArtifactIntegrityItem {
  reference?: string;
  exists?: boolean;
  kind?: string;
  size_bytes?: number;
  sha256?: string;
  path_scope?: string;
}

export interface ZatcaPdfA3Validation {
  status?: string;
  label?: string;
  can_claim_pdfa3?: boolean;
  xml_embedded?: boolean;
  validator?: string;
  return_code?: number | null;
  message?: string;
  details?: Record<string, unknown>;
  policy?: string;
}

export interface ZatcaEvidenceSecurity {
  available?: boolean;
  official_xml_available?: boolean;
  official_xml_source?: string;
  official_xml_sha256?: string;
  signed_xml_sha256?: string;
  cleared_xml_sha256?: string;
  customer_pdf_evidence_available?: boolean;
  customer_pdf_sha256?: string;
  customer_pdf_size_bytes?: number;
  customer_pdf_label?: string;
  pdfa3_claim_allowed?: boolean;
  pdfa3_status?: string;
  pdfa3_validation?: ZatcaPdfA3Validation;
  artifact_integrity?: {
    available?: boolean;
    all_existing?: boolean;
    artifacts?: ZatcaArtifactIntegrityItem[];
    policy?: string;
  };
  is_immutable?: boolean;
  locked_at?: string | null;
  business_status?: string;
  policy?: string;
}

export interface ZatcaBusinessLifecycle {
  applicable: boolean;
  business_status?: string;
  business_status_key?: string;
  invoice_profile?: Phase2InvoiceProfile | string;
  invoice_kind?: string;
  lane?: Phase2Lane | string;
  is_b2b?: boolean;
  is_b2c?: boolean;
  is_note?: boolean;
  is_production?: boolean;
  editable?: boolean;
  preview_allowed?: boolean;
  customer_copy_allowed?: boolean;
  final_pdf_allowed?: boolean;
  official_xml_allowed?: boolean;
  send_allowed?: boolean;
  can_create_credit_note?: boolean;
  can_create_debit_note?: boolean;
  can_retry_reporting?: boolean;
  needs_attention?: boolean;
  blocking_reason?: string;
  allowed_actions?: ZatcaBusinessAction[];
  allowed_action_keys?: string[];
  evidence?: Record<string, unknown>;
  reporting?: Record<string, unknown>;
  technical_status?: string;
  message?: string;
}



export interface ZatcaDeliverySummary {
  send_allowed?: boolean;
  customer_email_available?: boolean;
  default_customer_email?: string;
  delivery_count?: number;
  failed_count?: number;
  latest_delivery?: Record<string, unknown> | null;
  latest_delivery_label?: string;
  delivery_page_enabled?: boolean;
  can_preview_delivery?: boolean;
  link_expiry_seconds?: number;
  link_expiry_label?: string;
}

export interface Phase2CustomerDeliveryPayload {
  recipient_email?: string;
  recipient_name?: string;
  message?: string;
  include_xml?: boolean;
  dry_run?: boolean;
}

export interface Phase2CustomerDeliveryResult {
  delivery_id: string;
  status: string;
  status_label?: string;
  recipient?: {
    email?: string;
    name?: string;
  };
  links?: {
    pdf_url?: string;
    xml_url?: string | null;
    page_url?: string | null;
    expires_in_seconds?: number;
    expires_in_label?: string;
  };
  email_sent?: boolean;
  message?: string;
  sent_at?: string | null;
  preview?: {
    subject?: string;
    text_body?: string;
    html_body?: string;
    customer_page_url?: string;
    document_label?: string;
    seller_name?: string;
    expires_in_label?: string;
  } | null;
}

export interface Phase2CustomerDeliveryHistory {
  document_id: string;
  events: Array<Record<string, unknown>>;
}

export type DocumentCustomerDeliveryPayload = Phase2CustomerDeliveryPayload;
export type DocumentCustomerDeliveryResult = Phase2CustomerDeliveryResult;
export type DocumentCustomerDeliveryHistory = Phase2CustomerDeliveryHistory;

export interface ZatcaActionPolicy {
  applicable?: boolean;
  can_edit?: boolean;
  can_hard_delete?: boolean;
  can_archive?: boolean;
  can_delete_attachments?: boolean;
  can_change_business_payload?: boolean;
  destructive_action?: "delete" | "archive" | string;
  destructive_action_label?: string;
  blocking_reason?: string;
  delete_blocking_reason?: string;
  archive_blocking_reason?: string;
  immutable_reason?: string;
  evidence_retained?: boolean;
  has_zatca_record?: boolean;
  has_submission_attempts?: boolean;
  has_reporting_job?: boolean;
  has_snapshot?: boolean;
  has_official_artifacts?: boolean;
  business_status?: string;
  allowed_list_actions?: string[];
}

export interface Document {
  id: string;

  business?: string | null;
  business_name?: string | null;

  definition: string;
  definition_code: string;
  definition_name?: string;

  created_by?: string;
  created_by_username?: string;

  template_version?: string | null;
  template_version_number?: number | null;

  seller_party?: string | null;
  seller_party_name?: string | null;

  buyer_party?: string | null;
  buyer_party_name?: string | null;

  title?: string;
  document_number?: string;

  issue_date?: string | null;
  due_date?: string | null;
  currency?: string;

  status: string;
  status_display?: string | null;
  is_locked?: boolean;

  input_payload: Record<string, unknown>;
  normalized_payload?: Record<string, unknown>;
  computed_snapshot?: Record<string, unknown>;
  ui_state?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  output_preference?: DocumentOutputPreference | null;

  subtotal_amount?: string | number | null;
  discount_amount?: string | number | null;
  tax_amount?: string | number | null;
  total_amount?: string | number | null;
  paid_amount?: string | number | null;
  credited_amount?: string | number | null;
  debited_amount?: string | number | null;
  outstanding_amount?: string | number | null;

  issued_at?: string | null;
  finalized_at?: string | null;
  cancelled_at?: string | null;
  voided_at?: string | null;
  archived_at?: string | null;

  current_artifact?: DocumentArtifact | null;
  attachments?: DocumentAttachment[];
  has_artifact?: boolean;
  download_url?: string | null;

  storage_mode?: "persisted" | "ephemeral" | string;

  generated_filename?: string | null;
  generated_mime_type?: string | null;
  generated_checksum?: string | null;
  generated_size_bytes?: number | null;
  generated_kind?: string | null;

  link_expires_in_seconds?: number | null;
  requested_format?: DocumentFormat | null;

  view_pdf_url?: string | null;
  download_pdf_url?: string | null;
  authenticated_view_pdf_url?: string | null;
  authenticated_download_pdf_url?: string | null;
  authenticated_zatca_xml_url?: string | null;

  download_file_url?: string | null;
  authenticated_download_file_url?: string | null;

  verification_code?: string | null;
  verification_url?: string | null;
  verification_api_url?: string | null;
  available_related_actions?: RelatedDocumentAction[];

  zatca_applicable?: boolean;
  zatca_phase?: string | null;
  zatca_status?: string | null;
  zatca_environment?: string | null;
  zatca_submission_mode?: string | null;
  zatca_onboarding_status?: string | null;
  zatca_clearance_status?: string | null;
  zatca_reporting_status?: string | null;
  zatca_submission_reference?: string | null;
  zatca_last_validated_at?: string | null;
  zatca_last_submission_at?: string | null;
  zatca_live_enabled?: boolean | null;
  zatca_validation_errors?: Record<string, unknown> | unknown[];
  zatca_business_lifecycle?: ZatcaBusinessLifecycle | null;
  zatca_business_status?: string | null;
  zatca_allowed_actions?: ZatcaBusinessAction[];
  zatca_allowed_action_keys?: string[];
  zatca_customer_copy_allowed?: boolean | null;
  zatca_final_pdf_allowed?: boolean | null;
  zatca_official_xml_allowed?: boolean | null;
  zatca_evidence_security?: ZatcaEvidenceSecurity | null;
  zatca_action_policy?: ZatcaActionPolicy | null;
  zatca_delivery_summary?: ZatcaDeliverySummary | null;

  workspace_area?: string | null;
  document_mode?: DocumentMode | string | null;
  document_mode_display?: string | null;
  document_mode_is_zatca?: boolean | null;
  document_mode_is_production?: boolean | null;
  phase2_isolated?: boolean | null;
  phase2_lane?: Phase2Lane | null;
  invoice_profile?: Phase2InvoiceProfile | null;
  source_document_id?: string | null;
  source_document_number?: string | null;
  source_document_title?: string | null;
  source_document_mode?: string | null;
  zatca_snapshot_frozen?: boolean | null;
  zatca_snapshot_hash?: string | null;
  zatca_snapshot_frozen_at?: string | null;
  zatca_snapshot_document_number?: string | null;
  zatca_snapshot_payload_hash?: string | null;

  created_at: string;
  updated_at: string;
}


export interface PublicDocumentVerificationRelationDocument {
  id?: string | null;
  document_type?: string | null;
  document_code?: string | null;
  document_number?: string | null;
  status?: string | null;
  issue_date?: string | null;
  currency?: string | null;
  total_amount?: string | number | null;
  total_amount_display?: string | null;
  verification_code?: string | null;
  verification_url?: string | null;
}

export interface PublicDocumentVerificationRelation {
  id?: string | null;
  direction?: string | null;
  direction_label?: string | null;
  relation_type?: string | null;
  relation_label?: string | null;
  headline?: string | null;
  description?: string | null;
  tone?: string | null;
  notes?: string | null;
  created_at?: string | null;
  related_document?: PublicDocumentVerificationRelationDocument | null;
}

export interface PublicDocumentVerificationAttachment {
  id?: string | null;
  display_name?: string | null;
  original_filename?: string | null;
  mime_type?: string | null;
  size_bytes?: number | null;
  checksum?: string | null;
  uploaded_at?: string | null;
  download_url?: string | null;
}

export interface PublicDocumentVerificationSummary {
  verification_code: string;
  verification_url?: string | null;
  verification_api_url?: string | null;
  status: string;
  document_type: string;
  document_code?: string | null;
  document_number?: string | null;
  business_name?: string | null;
  issuer_name?: string | null;
  counterparty_name?: string | null;
  issue_date?: string | null;
  currency?: string | null;
  total_amount?: string | number | null;
  total_amount_display?: string | null;
  fingerprint?: string | null;
  verified_at?: string | null;
  attachments?: PublicDocumentVerificationAttachment[] | null;
  attachment_count?: number;
  downloadable_attachment_count?: number;
  relations?: PublicDocumentVerificationRelation[] | null;
  has_relations?: boolean;
}


export interface GeneralDocumentWorkflowTransition {
  action_key: string;
  label: string;
  target_status: string;
  description: string;
  tone: "primary" | "secondary" | "quiet" | "danger" | string;
}

export interface GeneralDocumentWorkflowState {
  document: {
    id: string;
    document_number?: string;
    definition_code: string;
    definition_name?: string;
    status: string;
  };
  current_status: string;
  allowed_transitions: GeneralDocumentWorkflowTransition[];
  transition_count: number;
  workflow_authority: string;
  runtime_owner: string;
}

export interface WorkflowDocumentSummary {
  code: string;
  name: string;
  lifecycle_stage?: string;
  purpose?: string;
  when_to_create?: string;
  why_to_create?: string;
  money_effect?: string;
}

export interface WorkflowRelationRule {
  from_document: WorkflowDocumentSummary;
  to_document: WorkflowDocumentSummary;
  allowed_relation_types: string[];
  primary_relation_type?: string | null;
  lifecycle_group?: string | null;
  when_to_create?: string;
  why_to_create?: string;
  headline?: string;
  description?: string;
  recommended?: boolean;
  payload_reference_keys?: string[];
}

export interface DocumentWorkflowGuide {
  code: string;
  name: string;
  lifecycle_stage?: string;
  purpose?: string;
  when_to_create?: string;
  why_to_create?: string;
  money_effect?: string;
  typical_previous_documents?: WorkflowDocumentSummary[];
  typical_next_documents?: WorkflowDocumentSummary[];
  notes?: string[];
  incoming_relations?: WorkflowRelationRule[];
  outgoing_relations?: WorkflowRelationRule[];
  document?: {
    id?: string;
    document_number?: string;
    status?: string;
    definition_code?: string;
    definition_name?: string;
    issue_date?: string;
    currency?: string;
    total_amount?: string | number | null;
  };
}

export interface FormalRelationshipMatrix {
  version: string;
  documents: WorkflowDocumentSummary[];
  guides: DocumentWorkflowGuide[];
  relations: WorkflowRelationRule[];
}

export interface CreateDocumentPayload {
  definition: string;
  payload: Record<string, unknown>;
  template_version_id?: string | null;

  seller_party_id?: string | null;
  buyer_party_id?: string | null;

  title?: string;
  document_number?: string;
  issue_date?: string | null;
  due_date?: string | null;
  currency?: string;

  ui_state?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  output_preference?: DocumentOutputPreferenceInput;
  workspace_area?: "phase2" | string;
  phase2_lane?: Phase2Lane | null;
  zatca_environment?: "sandbox" | "simulation" | "production" | string | null;
  document_mode?: DocumentMode | string | null;
  invoice_profile?: Phase2InvoiceProfile | null;
}

export interface UpdateDocumentPayload {
  title?: string;
  document_number?: string;
  issue_date?: string | null;
  due_date?: string | null;
  currency?: string;

  seller_party?: string | null;
  buyer_party?: string | null;
  template_version?: string | null;

  input_payload?: Record<string, unknown>;
  ui_state?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  output_preference?: DocumentOutputPreferenceInput;
  workspace_area?: "phase2" | string;
  phase2_lane?: Phase2Lane | null;
  zatca_environment?: "sandbox" | "simulation" | "production" | string | null;
  document_mode?: DocumentMode | string | null;
  invoice_profile?: Phase2InvoiceProfile | null;
}

export interface GenerateDocumentPayload {
  requested_format?: DocumentFormat;
  payload?: Record<string, unknown>;
  workspace_area?: "phase2" | string;
  phase2_lane?: Phase2Lane | null;
  zatca_environment?: "sandbox" | "simulation" | "production" | string | null;
  document_mode?: DocumentMode | string | null;
  invoice_profile?: Phase2InvoiceProfile | null;
}

export interface IssueDocumentPayload {
  requested_format?: DocumentFormat;
  payload?: Record<string, unknown>;
  workspace_area?: "phase2" | string;
  phase2_lane?: Phase2Lane | null;
  zatca_environment?: "sandbox" | "simulation" | "production" | string | null;
  document_mode?: DocumentMode | string | null;
  invoice_profile?: Phase2InvoiceProfile | null;
}

export interface CreateDocumentCorrectionPayload {
  note_date?: string | null;
  reason?: string;
  notes?: string;
}

export interface CreateZatcaPhase2CopyPayload {
  profile_id: string;
  phase2_lane?: Phase2Lane | null;
  confirm_production_copy?: boolean;
}

export interface CreateAndGeneratePayload {
  document_code: string;
  payload: Record<string, unknown>;
  requested_format?: DocumentFormat;
  template_version_id?: string | null;
  seller_party_id?: string | null;
  buyer_party_id?: string | null;
  issue_date?: string | null;
  due_date?: string | null;
  currency?: string;
  workspace_area?: "phase2" | string;
  phase2_lane?: Phase2Lane | null;
  zatca_environment?: "sandbox" | "simulation" | "production" | string | null;
  document_mode?: DocumentMode | string | null;
  invoice_profile?: Phase2InvoiceProfile | null;
}

export interface DocumentListParams {
  status?: string;
  definitionCode?: string;
  search?: string;
  workspace?: string;
  phase2Lane?: Phase2Lane;
}

export interface UiSchemaField {
  name: string;
  label?: string;
  section?: string;
  width?: "full" | "half" | "third" | string;
  type:
    | "text"
    | "number"
    | "date"
    | "textarea"
    | "select"
    | "email"
    | "tel"
    | "currency"
    | "money"
    | "checkbox";
  required?: boolean;
  placeholder?: string;
  help_text?: string;
  read_only?: boolean;
  default?: unknown;
  options?: OptionItem[];
  rows?: number;
  min?: number;
  max?: number;
  step?: number;
  suffix?: string;
}

export interface UiSchemaArray {
  type: "array";
  name: string;
  label?: string;
  section?: string;
  min_items?: number;
  allow_add_remove?: boolean;
  allow_reorder?: boolean;
  item?: {
    fields: UiSchemaField[];
  };
  columns?: UiSchemaField[];
}

export interface UiSchemaObject {
  type: "object";
  name: string;
  label?: string;
  section?: string;
  fields: UiSchemaField[];
}

export interface UiSchemaSection {
  key: string;
  title: string;
  description?: string;
  layout?: "grid" | "two_column" | "full_width" | "table";
  fields?: UiSchemaField[];
}

export interface UiSchemaSelectorConfig {
  label?: string;
  endpoint?: string;
  required?: boolean;
}

export interface DocumentUiExperience {
  recommended_renderer?: string;
  custom_page_key?: string;
  route_hint?: string;
}

export interface DocumentUiSchema {
  title?: string;
  description?: string;
  version?: string;
  layout?: string;
  default_format?: DocumentFormat;
  default_currency?: string;
  default_vat_rate?: number;
  fields?: UiSchemaField[];
  sections?: UiSchemaSection[];
  arrays?: UiSchemaArray[];
  objects?: UiSchemaObject[];
  selectors?: Record<string, UiSchemaSelectorConfig>;
  items?: {
    label?: string;
    section?: string;
    allow_add_remove?: boolean;
    allow_reorder?: boolean;
    columns?: UiSchemaField[];
  };
  bank_details?: {
    label?: string;
    section?: string;
    fields?: UiSchemaField[];
  };
  dynamic_columns?: {
    enabled?: boolean;
    hidden_in_main_ui?: boolean;
    label?: string;
    item_fields?: UiSchemaField[];
  };
  experience?: DocumentUiExperience;
  actions?: {
    save_draft?: boolean;
    preview_pdf?: boolean;
    generate?: boolean;
    regenerate?: boolean;
    issue?: boolean;
  };
}

export interface DocumentUiSchemaResponse {
  mode: "ui_schema" | "json_schema";
  document_code: string;
  schema: DocumentUiSchema | Record<string, unknown>;
}

export interface BusinessParty {
  id: string;
  business?: string;
  business_name?: string;
  created_by?: string;
  created_by_username?: string;

  kind: "seller" | "buyer" | "directory" | string;
  code?: string;

  name: string;
  name_ar?: string | null;

  legal_name?: string | null;
  legal_name_ar?: string | null;

  vat_number?: string | null;
  commercial_registration_number?: string | null;

  email?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  country?: string | null;
  postal_code?: string | null;

  bank_name?: string | null;
  beneficiary_name?: string | null;
  account_number?: string | null;
  iban?: string | null;

  accounting_customer?: boolean;
  accounting_supplier?: boolean;
  is_active?: boolean;
  is_default?: boolean;
  revision?: number;
  updated_by?: string | null;
  archived_at?: string | null;
  archived_by?: string | null;
  metadata?: Record<string, unknown>;

  created_at?: string;
  updated_at?: string;
  document_count?: number;
}

export interface BusinessPartyPayload {
  kind: "seller" | "buyer" | "directory";
  code?: string;
  name: string;
  name_ar?: string;
  legal_name?: string;
  legal_name_ar?: string;
  vat_number?: string;
  commercial_registration_number?: string;
  email?: string;
  phone?: string;
  address?: string;
  city?: string;
  country?: string;
  postal_code?: string;
  bank_name?: string;
  beneficiary_name?: string;
  account_number?: string;
  iban?: string;
  accounting_customer?: boolean;
  accounting_supplier?: boolean;
  is_active?: boolean;
  is_default?: boolean;
  metadata?: Record<string, unknown>;
}

export interface BusinessPartyListParams {
  kind?: "seller" | "buyer" | "directory";
  isActive?: boolean;
  isDefault?: boolean;
  search?: string;
  ordering?:
    | "name"
    | "-name"
    | "created_at"
    | "-created_at"
    | "updated_at"
    | "-updated_at";
}

export interface BusinessAccount {
  id: string;
  owner?: string;
  owner_username?: string;

  name: string;
  slug?: string;
  legal_name?: string | null;
  vat_number?: string | null;
  commercial_registration_number?: string | null;
  default_currency?: string;
  timezone?: string;
  is_active?: boolean;
  profile_revision?: number;
  metadata?: Record<string, unknown>;
  can_manage?: boolean;
  access_role?: "owner" | "member" | string;

  created_at?: string;
  updated_at?: string;
}

export interface BusinessAccountPayload {
  name: string;
  slug?: string;
  legal_name?: string;
  vat_number?: string;
  commercial_registration_number?: string;
  default_currency?: string;
  timezone?: string;
  is_active?: boolean;
  metadata?: Record<string, unknown>;
}


export interface DocumentSequence {
  id: string;
  business?: string;
  business_name?: string;
  definition: string;
  definition_code?: string;
  definition_name?: string;
  prefix?: string;
  suffix?: string;
  separator?: string;
  padding?: number;
  reset_yearly?: boolean;
  current_year?: number | null;
  last_number?: number;
  is_active?: boolean;
  metadata?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
}

export interface DocumentSequencePayload {
  definition: string;
  business?: string;
  prefix?: string;
  suffix?: string;
  separator?: string;
  padding?: number;
  reset_yearly?: boolean;
  current_year?: number | null;
  last_number?: number;
  is_active?: boolean;
  metadata?: Record<string, unknown>;
}

export interface DocumentSequencePreviewResponse {
  sequence_id: string;
  definition_code: string;
  preview_next_number: string;
}

export interface DocumentSequenceBootstrapResponse {
  business_id?: string;
  created_count?: number;
  existing_count?: number;
  skipped_count?: number;
  created?: string[];
  existing?: string[];
  skipped?: string[];
  [key: string]: unknown;
}


export interface DocumentMoneyEntry {
  id: string;
  business?: string;
  document?: string;
  document_number?: string | null;
  related_document?: string | null;
  related_document_number?: string | null;
  entry_type: string;
  direction: string;
  status: string;
  amount: string | number;
  currency: string;
  entry_date?: string | null;
  effective_at?: string | null;
  reference?: string | null;
  payment_method?: string | null;
  notes?: string | null;
  metadata?: Record<string, unknown>;
  posted_at?: string | null;
  voided_at?: string | null;
  created_by?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface FinanceSummary {
  business_id?: string;
  currency: string;
  receivables_created: string | number;
  credits_applied: string | number;
  debits_applied: string | number;
  payments_received: string | number;
  payments_sent: string | number;
  outstanding_receivables: string | number;
  net_cash_in: string | number;
  entry_count: number;
  document_count?: number;
  raw?: Record<string, unknown>;
}

export interface FinanceEntryListParams {
  entryType?: string;
  direction?: string;
  status?: string;
  documentId?: string;
  relatedDocumentId?: string;
  dateFrom?: string;
  dateTo?: string;
  workspace?: string;
  phase2Lane?: Phase2Lane;
}
