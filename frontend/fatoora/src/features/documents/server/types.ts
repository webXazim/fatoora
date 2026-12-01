export type RustDocumentListItem = {
  id: string;
  definition: string;
  document_number: string;
  title: string;
  definition_code: string;
  definition_name: string;
  status: string;
  document_mode: string;
  workspace_area: string;
  issue_date?: string | null;
  due_date?: string | null;
  currency: string;
  seller_party_name?: string | null;
  buyer_party_name?: string | null;
  subtotal_amount: string;
  discount_amount: string;
  tax_amount: string;
  total_amount: string;
  outstanding_amount: string;
  input_payload?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  current_artifact?: {
    id?: string;
    kind?: string;
    created_at?: string;
  } | null;
  has_current_artifact?: boolean;
  created_at: string;
  updated_at: string;
};

export type RustDocumentListPage = {
  results: RustDocumentListItem[];
  next_cursor?: string | null;
  has_more: boolean;
  page_size: number;
  engine?: string;
};

export type RustDocumentOverviewSummary = {
  business_id: string;
  workspace: "general" | "phase2" | string;
  document_count: number;
  edited_today: number;
  pdfs_generated_this_month: number;
  needs_attention: number;
  editable_count: number;
  issued_count: number;
  archived_count: number;
  runtime_owner?: string;
};

export type DocumentReadStatus =
  | "Editable"
  | "Issued"
  | "Archived"
  | "Needs review"
  | "Cancelled"
  | "Void"
  | "Other";

export type DocumentReadRow = {
  backendId: string;
  number: string;
  type: string;
  definitionCode: string;
  party: string;
  date: string;
  total: string;
  status: DocumentReadStatus;
  rawStatus: string;
  documentMode?: string;
  isLocked?: boolean;
  updatedAt: string;
};

export type GeneralDocumentWorkflowDefinition = {
  id: string;
  code: string;
  name: string;
  lifecycle_stage: string;
  purpose: string;
  money_effect: string;
  typical_next_documents: string[];
};

export type GeneralDocumentWorkflowRelationship = {
  source_definition_id: string;
  source_document_code: string;
  source_document_name: string;
  target_definition_id: string;
  target_document_code: string;
  target_document_name: string;
  action_key: string;
  label: string;
  relation_type: string;
  lifecycle_group: string;
  description: string;
  required_source_statuses: string[];
  builder_behavior: "create_related_draft" | "open_related_builder" | string;
  active: boolean;
};

export type GeneralDocumentWorkflowRegistry = {
  business_id: string;
  definitions: GeneralDocumentWorkflowDefinition[];
  relationships: GeneralDocumentWorkflowRelationship[];
  relationship_count: number;
  runtime_owner?: string;
};
