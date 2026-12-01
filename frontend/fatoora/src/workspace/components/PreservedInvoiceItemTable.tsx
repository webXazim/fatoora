import { omitProperties } from "../../shared/utils/objects";
import InvoiceTableFrame from "./InvoiceTableFrame";
import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type InputHTMLAttributes,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import type { Phase2DocumentAdjustmentSnapshot, Phase2InvoiceLineSnapshot, Phase2TaxBreakdownSnapshot, Phase2VatCategory } from "../features/phase2/types";

export type DiscountType = "%" | "#";
type AdjustmentType = "shipping_charges" | "convenience_fee" | "courier_charges" | "deduction" | "delivery_charges" | "gratuity" | "retention" | "round_off" | "other_charges" | "discount";
type AmountType = "%" | "#";

const CUSTOM_UOM_SELECT_VALUE = "__custom__";
const DEFAULT_QUANTITY_LABEL = "Qty";
const UOM_OPTION_GROUPS: Array<{ label: string; options: string[] }> = [
  { label: "Basic quantity", options: ["Qty", "Unit", "Each", "Piece", "Set", "Pair", "Pack", "Box", "Carton", "Bundle", "Roll", "Lot", "Job", "Service"] },
  { label: "Time / labor", options: ["Hour", "Day", "Week", "Month", "Year", "Shift", "Visit", "Trip"] },
  { label: "Length / area / volume", options: ["Meter", "Centimeter", "Millimeter", "Kilometer", "Square Meter", "Square Foot", "Cubic Meter", "Foot", "Inch", "Yard"] },
  { label: "Weight", options: ["Kg", "Gram", "Ton", "Pound"] },
  { label: "Liquid / capacity", options: ["Liter", "Milliliter", "Gallon", "Barrel"] },
  { label: "Construction / materials", options: ["Bag", "Sheet", "Panel", "Tile", "Block", "Brick", "Drum", "Can", "Bucket", "Cylinder", "Pallet"] },
  { label: "Transport / delivery", options: ["Load", "Delivery", "Shipment", "Container", "Vehicle", "Kilometer Trip"] },
];
const UOM_OPTION_VALUES = new Set(UOM_OPTION_GROUPS.flatMap((group) => group.options));

type BuilderColumnKey = "move" | "description" | "qty" | "rate" | "discount" | "vat" | "amount" | "action";
type BuilderColumnWidths = Record<BuilderColumnKey, number>;

// Keep the prototype aligned with the production VAT invoice table. These are
// the same default/min/max dimensions used by VatInvoiceBuilder.tsx.
const DEFAULT_BUILDER_COLUMN_WIDTHS: BuilderColumnWidths = {
  move: 42,
  description: 510,
  qty: 280,
  rate: 140,
  discount: 165,
  vat: 170,
  amount: 185,
  action: 54,
};

const MIN_BUILDER_COLUMN_WIDTHS: BuilderColumnWidths = {
  move: 34,
  description: 280,
  qty: 170,
  rate: 110,
  discount: 130,
  vat: 145,
  amount: 125,
  action: 44,
};

const MAX_BUILDER_COLUMN_WIDTHS: BuilderColumnWidths = {
  move: 54,
  description: 980,
  qty: 380,
  rate: 260,
  discount: 300,
  vat: 280,
  amount: 280,
  action: 80,
};

// Isolated from the production builder key so prototype testing cannot change
// a user's real builder preferences. The widths are shared by every prototype
// invoice/tax-note table, matching the real product behaviour.
const BUILDER_COLUMN_STORAGE_KEY = "a2docs.prototype.invoiceTable.builderColumnWidths.v1";
const FITTED_COLUMN_STORAGE_SUFFIX = ".fitted";

function buildBuilderColumnStyle(widths: BuilderColumnWidths, showDiscountColumn: boolean): CSSProperties {
  return {
    "--zatca-move-col": `${widths.move}px`,
    "--zatca-description-col": `${widths.description}px`,
    "--zatca-qty-col": `${widths.qty}px`,
    "--zatca-rate-col": `${widths.rate}px`,
    "--zatca-discount-col": `${widths.discount}px`,
    "--zatca-vat-col": `${widths.vat}px`,
    "--zatca-amount-col": `${widths.amount}px`,
    "--zatca-action-col": `${widths.action}px`,
    "--docgen-visible-table-width": `${totalBuilderColumnWidth(widths, showDiscountColumn)}px`,
  } as CSSProperties;
}

function clampBuilderColumnWidth(column: BuilderColumnKey, value: unknown): number {
  const numericValue = Number(value);
  const fallback = DEFAULT_BUILDER_COLUMN_WIDTHS[column];
  if (!Number.isFinite(numericValue)) return fallback;
  return Math.min(MAX_BUILDER_COLUMN_WIDTHS[column], Math.max(MIN_BUILDER_COLUMN_WIDTHS[column], numericValue));
}

function loadBuilderColumnWidths(storageKey: string): BuilderColumnWidths {
  if (typeof window === "undefined") return DEFAULT_BUILDER_COLUMN_WIDTHS;
  try {
    const parsed = JSON.parse(window.localStorage.getItem(storageKey) || "{}") as Partial<BuilderColumnWidths>;
    return {
      move: clampBuilderColumnWidth("move", parsed.move),
      description: clampBuilderColumnWidth("description", parsed.description),
      qty: clampBuilderColumnWidth("qty", parsed.qty),
      rate: clampBuilderColumnWidth("rate", parsed.rate),
      discount: clampBuilderColumnWidth("discount", parsed.discount),
      vat: clampBuilderColumnWidth("vat", parsed.vat),
      amount: clampBuilderColumnWidth("amount", parsed.amount),
      action: clampBuilderColumnWidth("action", parsed.action),
    };
  } catch {
    return DEFAULT_BUILDER_COLUMN_WIDTHS;
  }
}

function loadFittedBuilderColumnWidths(storageKey: string, preferred: BuilderColumnWidths): BuilderColumnWidths {
  if (typeof window === "undefined" || !window.localStorage.getItem(`${storageKey}${FITTED_COLUMN_STORAGE_SUFFIX}`)) return { ...preferred };
  return loadBuilderColumnWidths(`${storageKey}${FITTED_COLUMN_STORAGE_SUFFIX}`);
}

function sameBuilderColumnWidths(left: BuilderColumnWidths, right: BuilderColumnWidths) {
  return (Object.keys(left) as BuilderColumnKey[]).every((column) => Math.abs(left[column] - right[column]) < 0.25);
}

function totalBuilderColumnWidth(widths: BuilderColumnWidths, showDiscountColumn = true): number {
  return Object.entries(widths).reduce((total, [column, width]) => total + (column === "discount" && !showDiscountColumn ? 0 : width), 0);
}

function fitBuilderColumnWidths(widths: BuilderColumnWidths, availableWidth: number, showDiscountColumn = true): BuilderColumnWidths {
  if (!availableWidth) return { ...widths };

  const activeColumns = (Object.keys(widths) as BuilderColumnKey[]).filter((column) => showDiscountColumn || column !== "discount");
  const totalWidth = activeColumns.reduce((total, column) => total + widths[column], 0);
  if (totalWidth <= availableWidth) return { ...widths };

  const minimumWidth = activeColumns.reduce((total, column) => total + MIN_BUILDER_COLUMN_WIDTHS[column], 0);
  const next = { ...widths };

  // If even the real minimum cannot fit, horizontal scrolling is genuinely
  // necessary. Otherwise consume the available shrink capacity proportionally
  // so a hidden/optional column can never create phantom overflow.
  if (minimumWidth >= availableWidth) {
    activeColumns.forEach((column) => { next[column] = MIN_BUILDER_COLUMN_WIDTHS[column]; });
    return next;
  }

  const excess = totalWidth - availableWidth;
  const capacity = activeColumns.reduce((total, column) => total + Math.max(0, widths[column] - MIN_BUILDER_COLUMN_WIDTHS[column]), 0);
  if (capacity <= 0) return next;

  activeColumns.forEach((column) => {
    const columnCapacity = Math.max(0, widths[column] - MIN_BUILDER_COLUMN_WIDTHS[column]);
    next[column] = widths[column] - excess * (columnCapacity / capacity);
  });

  return next;
}

function startBuilderColumnResize(
  event: ReactPointerEvent<HTMLButtonElement>,
  column: BuilderColumnKey,
  widths: BuilderColumnWidths,
  setWidths: (updater: (current: BuilderColumnWidths) => BuilderColumnWidths) => void,
) {
  event.preventDefault();
  event.stopPropagation();

  const startX = event.clientX;
  const startWidth = widths[column];
  const minWidth = MIN_BUILDER_COLUMN_WIDTHS[column];
  const maxWidth = MAX_BUILDER_COLUMN_WIDTHS[column];

  const resize = (moveEvent: PointerEvent) => {
    const nextWidth = Math.min(maxWidth, Math.max(minWidth, startWidth + moveEvent.clientX - startX));
    setWidths((current) => ({ ...current, [column]: nextWidth }));
  };

  const stop = () => {
    window.removeEventListener("pointermove", resize);
    window.removeEventListener("pointerup", stop);
    document.body.classList.remove("zatca-column-resizing");
  };

  document.body.classList.add("zatca-column-resizing");
  window.addEventListener("pointermove", resize);
  window.addEventListener("pointerup", stop, { once: true });
}

type InvoiceRow = {
  id: number;
  description: string;
  quantity: number;
  unitPrice: number;
  discount: number;
  vatRate: number;
  taxCategory: Phase2VatCategory;
  taxExemptionReasonCode: string;
  taxExemptionReason: string;
  unitType: string;
};

export type PreservedInvoiceItemSeed = Omit<InvoiceRow, "id" | "taxCategory" | "taxExemptionReasonCode" | "taxExemptionReason" | "unitType"> & Partial<Pick<InvoiceRow, "taxCategory" | "taxExemptionReasonCode" | "taxExemptionReason" | "unitType">> & {
  discountType?: DiscountType;
  unit_type?: string;
  unit_price?: number | string;
  discount_value?: number | string;
  discount_type?: DiscountType;
  vat_rate?: number | string;
};

type Adjustment = {
  id: number;
  type: AdjustmentType;
  amountType: AmountType;
  amount: number;
  taxCategory: Phase2VatCategory;
  vatRate: number;
  taxExemptionReasonCode: string;
  taxExemptionReason: string;
};

export type PreservedInvoiceAdjustmentSeed = Omit<Adjustment, "id"> & {
  amount_type?: AmountType;
  value?: number | string;
  value_type?: AmountType;
  vat_rate?: number | string;
  vat_category?: string;
  tax_exemption_reason_code?: string;
  tax_exemption_reason?: string;
};

export type Phase2InvoiceTaxState = {
  valid: boolean;
  issues: string[];
  requiresNamedBuyer: boolean;
  requiresNationalBuyerId: boolean;
  lineSnapshot: Phase2InvoiceLineSnapshot[];
  adjustmentSnapshot: Phase2DocumentAdjustmentSnapshot[];
  breakdown: Phase2TaxBreakdownSnapshot[];
};

const phase2TaxReasonOptions: Record<Exclude<Phase2VatCategory, "S">, Array<{ value: string; label: string }>> = {
  Z: [
    { value: "VATEX-SA-32", label: "Export of goods" },
    { value: "VATEX-SA-33", label: "Export of services" },
    { value: "VATEX-SA-34-1", label: "International transport of goods" },
    { value: "VATEX-SA-34-2", label: "International passenger transport" },
    { value: "VATEX-SA-34-3", label: "Services related to international passenger transport" },
    { value: "VATEX-SA-34-4", label: "Qualifying means of transport" },
    { value: "VATEX-SA-34-5", label: "Goods/services related to qualifying transport" },
    { value: "VATEX-SA-35", label: "Qualifying medicines / medical equipment" },
    { value: "VATEX-SA-36", label: "Qualifying metals" },
    { value: "VATEX-SA-EDU", label: "Private education to citizens" },
    { value: "VATEX-SA-HEA", label: "Private healthcare to citizens" },
    { value: "VATEX-SA-MLTRY", label: "Qualifying military goods" },
  ],
  E: [
    { value: "VATEX-SA-29", label: "Exempt financial services" },
    { value: "VATEX-SA-29-7", label: "Life insurance" },
    { value: "VATEX-SA-30", label: "Exempt real-estate transaction" },
  ],
  O: [{ value: "VATEX-SA-OOS", label: "Outside scope of VAT" }],
};

function phase2ReasonLabel(category: Phase2VatCategory, code: string) {
  if (category === "S") return "";
  return phase2TaxReasonOptions[category].find((item) => item.value === code)?.label ?? "";
}

const defaultInitialRows: PreservedInvoiceItemSeed[] = [
  { description: "Business document platform implementation", quantity: 1, unitPrice: 12500, discount: 0, vatRate: 15 },
  { description: "Deployment and production configuration", quantity: 1, unitPrice: 3370, discount: 0, vatRate: 15 },
];

const adjustmentLabels: Record<AdjustmentType, string> = {
  shipping_charges: "Shipping Charges",
  convenience_fee: "Convenience Fee",
  courier_charges: "Courier Charges",
  deduction: "Deduction",
  delivery_charges: "Delivery Charges",
  gratuity: "Gratuity",
  retention: "Retention",
  round_off: "Round Off",
  other_charges: "Other Charges",
  discount: "Additional Discount",
};

const adjustmentOptions: AdjustmentType[] = ["shipping_charges", "convenience_fee", "courier_charges", "deduction", "delivery_charges", "gratuity", "retention", "round_off"];

function finiteNumber(value: unknown, fallback = 0) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : fallback;
}

function normalizeTaxCategory(value: unknown, vatRate: number): Phase2VatCategory {
  const normalized = String(value ?? "").trim().toUpperCase().replaceAll("-", "_");
  if (["Z", "ZERO", "ZERO_RATED"].includes(normalized)) return "Z";
  if (["E", "EXEMPT"].includes(normalized)) return "E";
  if (["O", "OUT_OF_SCOPE", "OUTSIDE_SCOPE"].includes(normalized)) return "O";
  return vatRate > 0 ? "S" : "Z";
}

function normalizeInitialRow(seed: PreservedInvoiceItemSeed, index: number): InvoiceRow {
  const source = seed as PreservedInvoiceItemSeed & Record<string, unknown>;
  const rawRate = finiteNumber(source.vatRate ?? source.vat_rate ?? source.tax_rate, 15);
  const taxCategory = normalizeTaxCategory(source.taxCategory ?? source.vat_category, rawRate);
  return {
    id: index + 1,
    description: String(source.description ?? ""),
    quantity: finiteNumber(source.quantity, 1),
    unitPrice: finiteNumber(source.unitPrice ?? source.unit_price, 0),
    discount: finiteNumber(source.discount ?? source.discount_value ?? source.discount_amount, 0),
    vatRate: taxCategory === "S" ? Math.min(100, Math.max(0, rawRate)) : 0,
    taxCategory,
    taxExemptionReasonCode: String(source.taxExemptionReasonCode ?? source.tax_exemption_reason_code ?? ""),
    taxExemptionReason: String(source.taxExemptionReason ?? source.tax_exemption_reason ?? ""),
    unitType: String(source.unitType ?? source.unit_type ?? source.unit ?? DEFAULT_QUANTITY_LABEL),
  };
}

function normalizeInitialAdjustment(seed: PreservedInvoiceAdjustmentSeed, index: number, forceStandard = false): Adjustment {
  const source = seed as PreservedInvoiceAdjustmentSeed & Record<string, unknown>;
  const rawType = String(source.type ?? "shipping_charges");
  const type = ({ other_charges: "convenience_fee", discount: "deduction" } as Record<string, AdjustmentType>)[rawType] ?? rawType as AdjustmentType;
  const amountType = String(source.amountType ?? source.amount_type ?? source.value_type) === "%" ? "%" : "#";
  const rawRate = finiteNumber(source.vatRate ?? source.vat_rate, 15);
  const taxCategory = forceStandard ? "S" : normalizeTaxCategory(source.taxCategory ?? source.vat_category, rawRate);
  return {
    id: index + 1,
    type: type in adjustmentLabels ? type : "shipping_charges",
    amountType,
    // The runtime stores the calculated monetary amount separately from the
    // percentage entered by the user. Rehydrate the original percentage.
    amount: Math.abs(finiteNumber(amountType === "%" ? source.value ?? source.amount : source.amount, 0)),
    taxCategory,
    vatRate: taxCategory === "S" ? 15 : 0,
    taxExemptionReasonCode: String(source.taxExemptionReasonCode ?? source.tax_exemption_reason_code ?? ""),
    taxExemptionReason: String(source.taxExemptionReason ?? source.tax_exemption_reason ?? ""),
  };
}

function adjustmentIsDeduction(type: AdjustmentType) {
  return ["discount", "deduction", "retention", "round_off"].includes(type);
}

function adjustmentAffectsTax(type: AdjustmentType) {
  // Retention and rounding settle the amount payable after VAT; they do not
  // reduce the taxable supply or create a second line discount.
  return !["retention", "round_off"].includes(type);
}

function money(value: number) {
  return new Intl.NumberFormat("en-SA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value || 0);
}

function FieldInput(props: InputHTMLAttributes<HTMLInputElement>) {
  return <div className="field"><input aria-label={props["aria-label"] ?? "Line item value"} {...props} className={`input ${props.className || ""}`.trim()} /></div>;
}

export type PreservedInvoiceItemTotals = {
  subtotal: number;
  vat: number;
  adjustments: number;
  total: number;
};

export type InvoiceTableSettings = {
  quantityLabel: string;
  priceLabel: string;
};

type PreservedInvoiceItemTableProps = {
  initialRows?: PreservedInvoiceItemSeed[];
  initialAdjustments?: PreservedInvoiceAdjustmentSeed[];
  storageKey?: string;
  restoreColumnWidths?: boolean;
  currency?: string;
  initialTableSettings?: Partial<InvoiceTableSettings>;
  descriptionLabel?: string;
  descriptionPlaceholder?: string;
  defaultPriceLabel?: string;
  subtotalLabel?: string;
  netLabel?: string;
  ariaLabel?: string;
  onTotalsChange?: (totals: PreservedInvoiceItemTotals) => void;
  onRowsChange?: (rows: PreservedInvoiceItemSeed[]) => void;
  onTableSettingsChange?: (settings: InvoiceTableSettings) => void;
  onAdjustmentsChange?: (adjustments: PreservedInvoiceAdjustmentSeed[]) => void;
  onPhase2TaxStateChange?: (state: Phase2InvoiceTaxState) => void;
  phase2TaxMode?: boolean;
  showDiscountColumn?: boolean;
};

export default function PreservedInvoiceItemTable({
  initialRows = defaultInitialRows,
  initialAdjustments,
  storageKey = BUILDER_COLUMN_STORAGE_KEY,
  restoreColumnWidths = true,
  currency = "SAR",
  initialTableSettings,
  descriptionLabel = "Description",
  descriptionPlaceholder = "Product/service description.",
  defaultPriceLabel = "Rate",
  subtotalLabel = "Total",
  netLabel = "Net Amount",
  ariaLabel = "VAT invoice row editor",
  onTotalsChange,
  onRowsChange,
  onTableSettingsChange,
  onAdjustmentsChange,
  onPhase2TaxStateChange,
  phase2TaxMode = false,
  showDiscountColumn = true,
}: PreservedInvoiceItemTableProps) {
  const [rows, setRows] = useState<InvoiceRow[]>(() => initialRows.map(normalizeInitialRow));
  const [discountType, setDiscountType] = useState<DiscountType>(() => initialRows.find((row) => row.discountType ?? row.discount_type)?.discountType ?? initialRows.find((row) => row.discount_type)?.discount_type ?? "#");
  const initialUnitLabel = String(initialTableSettings?.quantityLabel ?? initialRows[0]?.unitType ?? initialRows[0]?.unit_type ?? DEFAULT_QUANTITY_LABEL);
  const [unitLabel, setUnitLabel] = useState(initialUnitLabel);
  const [priceLabel, setPriceLabel] = useState(String(initialTableSettings?.priceLabel ?? defaultPriceLabel));
  const [adjustments, setAdjustments] = useState<Adjustment[]>(() => {
    const seeds: PreservedInvoiceAdjustmentSeed[] = initialAdjustments?.length ? initialAdjustments : [
      { type: "shipping_charges", amountType: "#", amount: 0, taxCategory: "S", vatRate: 15, taxExemptionReasonCode: "", taxExemptionReason: "" },
    ];
    return seeds.map((seed, index) => normalizeInitialAdjustment(seed, index, !phase2TaxMode));
  });

  useEffect(() => {
    onRowsChange?.(rows.map((row) => ({ description: row.description, quantity: row.quantity, unitPrice: row.unitPrice, discount: row.discount, discountType, vatRate: row.vatRate, taxCategory: row.taxCategory, taxExemptionReasonCode: row.taxExemptionReasonCode, taxExemptionReason: row.taxExemptionReason, unitType: unitLabel })));
  }, [discountType, onRowsChange, rows, unitLabel]);

  useEffect(() => {
    onTableSettingsChange?.({ quantityLabel: unitLabel, priceLabel });
  }, [onTableSettingsChange, priceLabel, unitLabel]);

  useEffect(() => {
    onAdjustmentsChange?.(adjustments.map((item) => omitProperties(item, ["id"])));
  }, [adjustments, onAdjustmentsChange]);

  const builderTableWrapRef = useRef<HTMLDivElement | null>(null);
  // Keep the user's preferred widths separate from the responsive fitted
  // widths. ResizeObserver may fire several times while the application shell
  // settles; always fitting from the stable preference prevents cumulative
  // shrinking on every callback and every page load.
  const hasUserResizedBuilderColumns = useRef(false);
  const [initialPreferredBuilderColumnWidths] = useState<BuilderColumnWidths>(() => (
    restoreColumnWidths ? loadBuilderColumnWidths(storageKey) : { ...DEFAULT_BUILDER_COLUMN_WIDTHS }
  ));
  const preferredBuilderColumnWidths = useRef<BuilderColumnWidths>(initialPreferredBuilderColumnWidths);
  const [builderColumnWidths, setBuilderColumnWidths] = useState<BuilderColumnWidths>(() => (
    restoreColumnWidths
      ? loadFittedBuilderColumnWidths(storageKey, initialPreferredBuilderColumnWidths)
      : { ...initialPreferredBuilderColumnWidths }
  ));
  const builderColumnStyle = useMemo(() => buildBuilderColumnStyle(builderColumnWidths, showDiscountColumn), [builderColumnWidths, showDiscountColumn]);

  const setUserBuilderColumnWidths = (updater: (current: BuilderColumnWidths) => BuilderColumnWidths) => {
    setBuilderColumnWidths((current) => {
      const next = updater(current);
      preferredBuilderColumnWidths.current = next;
      return next;
    });
  };

  const resizeHandle = (column: BuilderColumnKey, label: string) => (
    <button
      type="button"
      className="zatca-column-resize-handle"
      onPointerDown={(event) => {
        hasUserResizedBuilderColumns.current = true;
        startBuilderColumnResize(event, column, builderColumnWidths, setUserBuilderColumnWidths);
      }}
      onKeyDown={(event: ReactKeyboardEvent<HTMLButtonElement>) => {
        if (!["ArrowLeft", "ArrowRight", "Home"].includes(event.key)) return;
        event.preventDefault();
        hasUserResizedBuilderColumns.current = true;
        setUserBuilderColumnWidths((current) => ({
          ...current,
          [column]: event.key === "Home"
            ? DEFAULT_BUILDER_COLUMN_WIDTHS[column]
            : clampBuilderColumnWidth(column, current[column] + (event.key === "ArrowRight" ? 10 : -10)),
        }));
      }}
      aria-label={`Resize ${label} column`}
      aria-valuenow={Math.round(builderColumnWidths[column])}
      title={`Resize ${label} column · Arrow keys adjust · Home resets`}
    />
  );

  useEffect(() => {
    if (!restoreColumnWidths || !hasUserResizedBuilderColumns.current || typeof window === "undefined") return;
    window.localStorage.setItem(storageKey, JSON.stringify(builderColumnWidths));
  }, [builderColumnWidths, restoreColumnWidths, storageKey]);

  // Match the production builder's fitted first load, but observe the wrapper
  // until the user resizes so the default layout also follows shell collapse,
  // browser resizing, and late layout settlement without producing overflow.
  useLayoutEffect(() => {
    if (hasUserResizedBuilderColumns.current) return undefined;
    const wrapper = builderTableWrapRef.current;
    if (!wrapper) return undefined;

    const fitToAvailableWidth = () => {
      if (hasUserResizedBuilderColumns.current) return;
      const availableWidth = Math.max(0, wrapper.clientWidth - 2);
      if (!availableWidth) return;
      const next = fitBuilderColumnWidths(preferredBuilderColumnWidths.current, availableWidth, showDiscountColumn);
      setBuilderColumnWidths((current) => sameBuilderColumnWidths(current, next) ? current : next);
      if (restoreColumnWidths && typeof window !== "undefined") {
        window.localStorage.setItem(`${storageKey}${FITTED_COLUMN_STORAGE_SUFFIX}`, JSON.stringify(next));
      }
    };

    fitToAvailableWidth();
    if (typeof ResizeObserver === "undefined") return undefined;

    const observer = new ResizeObserver(fitToAvailableWidth);
    observer.observe(wrapper);
    return () => observer.disconnect();
  }, [restoreColumnWidths, showDiscountColumn, storageKey]);

  const computed = useMemo(() => rows.map((row) => {
    const gross = Math.max(0, row.quantity) * Math.max(0, row.unitPrice);
    const discountAmount = !showDiscountColumn ? 0 : discountType === "%"
      ? gross * Math.min(Math.max(row.discount, 0), 100) / 100
      : Math.min(Math.max(row.discount, 0), gross);
    const net = Math.max(0, gross - discountAmount);
    const effectiveRate = phase2TaxMode ? (row.taxCategory === "S" ? Math.max(0, row.vatRate) : 0) : Math.max(0, row.vatRate);
    const vat = net * effectiveRate / 100;
    return { net, vat, total: net + vat, rate: effectiveRate };
  }), [rows, discountType, phase2TaxMode, showDiscountColumn]);

  const subtotal = computed.reduce((sum, row) => sum + row.net, 0);
  const lineVat = computed.reduce((sum, row) => sum + row.vat, 0);
  const computedAdjustments = useMemo(() => adjustments.map((item) => {
    const raw = item.amountType === "%" ? subtotal * Math.max(0, item.amount) / 100 : Math.max(0, item.amount);
    const signed = adjustmentIsDeduction(item.type) ? -raw : raw;
    const rate = adjustmentAffectsTax(item.type) && item.taxCategory === "S" ? 15 : 0;
    return { signed, vat: signed * rate / 100, rate };
  }), [adjustments, subtotal]);
  const adjustmentTotal = computedAdjustments.reduce((sum, item) => sum + item.signed, 0);
  const adjustmentVat = computedAdjustments.reduce((sum, item) => sum + item.vat, 0);
  const vat = lineVat + adjustmentVat;
  const total = subtotal + adjustmentTotal + vat;

  const phase2TaxState = useMemo<Phase2InvoiceTaxState>(() => {
    const issues: string[] = [];
    const namedBuyerReasons = new Set<string>();
    const validateTreatment = (category: Phase2VatCategory, rate: number, reasonCode: string, reasonText: string, label: string) => {
      if (category === "S") {
        if (rate <= 0) issues.push(`${label}: Standard-rated VAT needs a positive rate.`);
        if (rate > 100) issues.push(`${label}: VAT rate cannot exceed 100%.`);
        return;
      }
      if (rate !== 0) issues.push(`${label}: ${category} VAT category must use a 0% rate.`);
      if (!reasonCode.trim()) issues.push(`${label}: Select the ZATCA tax exemption/reason code.`);
      if (category === "O" && !reasonText.trim()) issues.push(`${label}: Add the outside-scope reason text.`);
      if (["VATEX-SA-EDU", "VATEX-SA-HEA"].includes(reasonCode)) { namedBuyerReasons.add(reasonCode); }
    };

    const lineSnapshot: Phase2InvoiceLineSnapshot[] = rows.map((row, index) => {
      const result = computed[index];
      const rate = phase2TaxMode ? result.rate : row.vatRate;
      validateTreatment(row.taxCategory, rate, row.taxExemptionReasonCode, row.taxExemptionReason, `Line ${index + 1}`);
      return { description: row.description, quantity: row.quantity, unitPrice: row.unitPrice, discount: row.discount, taxable: result.net, vat: result.vat, category: row.taxCategory, rate, reasonCode: row.taxExemptionReasonCode || undefined, reasonText: row.taxExemptionReason || phase2ReasonLabel(row.taxCategory, row.taxExemptionReasonCode) || undefined };
    });
    const adjustmentSnapshot: Phase2DocumentAdjustmentSnapshot[] = adjustments.map<Phase2DocumentAdjustmentSnapshot>((item, index) => {
      const result = computedAdjustments[index];
      if (Math.abs(result.signed) > 0.000001) validateTreatment(item.taxCategory, result.rate, item.taxExemptionReasonCode, item.taxExemptionReason, `Adjustment ${index + 1}`);
      return { label: adjustmentLabels[item.type], kind: item.type === "discount" ? "Allowance" : "Charge", amount: result.signed, vat: result.vat, category: item.taxCategory, rate: result.rate, reasonCode: item.taxExemptionReasonCode || undefined, reasonText: item.taxExemptionReason || phase2ReasonLabel(item.taxCategory, item.taxExemptionReasonCode) || undefined };
    }).filter((item) => Math.abs(item.amount) > 0.000001);

    const activeCategories = new Set<Phase2VatCategory>();
    lineSnapshot.forEach((item) => activeCategories.add(item.category));
    adjustmentSnapshot.forEach((item) => activeCategories.add(item.category));
    if (activeCategories.has("O") && activeCategories.size > 1) issues.push("Not-subject-to-VAT (O) lines cannot be mixed with other VAT categories in the same Phase 2 draft.");

    const breakdownMap = new Map<string, Phase2TaxBreakdownSnapshot>();
    [...lineSnapshot, ...adjustmentSnapshot].forEach((item) => {
      const key = `${item.category}:${item.rate}:${item.reasonCode ?? ""}:${item.reasonText ?? ""}`;
      const current = breakdownMap.get(key) ?? { category: item.category, rate: item.rate, reasonCode: item.reasonCode, reasonText: item.reasonText, taxable: 0, vat: 0 };
      current.taxable += "taxable" in item ? item.taxable : item.amount;
      current.vat += item.vat;
      breakdownMap.set(key, current);
    });
    return { valid: issues.length === 0, issues, requiresNamedBuyer: namedBuyerReasons.size > 0, requiresNationalBuyerId: namedBuyerReasons.size > 0, lineSnapshot, adjustmentSnapshot, breakdown: [...breakdownMap.values()] };
  }, [adjustments, computed, computedAdjustments, phase2TaxMode, rows]);

  useEffect(() => { if (phase2TaxMode) onPhase2TaxStateChange?.(phase2TaxState); }, [onPhase2TaxStateChange, phase2TaxMode, phase2TaxState]);

  useEffect(() => {
    onTotalsChange?.({ subtotal, vat, adjustments: adjustmentTotal, total });
  }, [adjustmentTotal, onTotalsChange, subtotal, total, vat]);

  function updateRow(index: number, patch: Partial<InvoiceRow>) {
    setRows((current) => current.map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row));
  }

  function move(index: number, direction: -1 | 1) {
    setRows((current) => {
      const target = index + direction;
      if (target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  function addRow() {
    setRows((current) => [...current, { id: Date.now(), description: "", quantity: 1, unitPrice: 0, discount: 0, vatRate: 15, taxCategory: "S", taxExemptionReasonCode: "", taxExemptionReason: "", unitType: unitLabel }]);
  }

  function removeRow(index: number) {
    setRows((current) => current.length === 1 ? current : current.filter((_, rowIndex) => rowIndex !== index));
  }

  function updateAdjustment(index: number, patch: Partial<Adjustment>) {
    setAdjustments((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item));
  }

  function addAdjustment() {
    setAdjustments((current) => [...current, { id: Date.now(), type: "shipping_charges", amountType: "#", amount: 0, taxCategory: "S", vatRate: 15, taxExemptionReasonCode: "", taxExemptionReason: "" }]);
  }

  function removeAdjustment(index: number) {
    setAdjustments((current) => current.length === 1 ? current : current.filter((_, itemIndex) => itemIndex !== index));
  }

  return (
    <div className="saas-content--builder ui-v2-current-invoice-table-host">
      <div className="toolpage-items">
        <div className="vat-invoice-editor-head">
          <strong>{rows.length} row{rows.length === 1 ? "" : "s"}</strong>
          <button type="button" onClick={addRow} className="btn zatca-table-top-add" aria-label="Add invoice row">+</button>
        </div>

        <InvoiceTableFrame wrapRef={builderTableWrapRef} ariaLabel={ariaLabel} style={builderColumnStyle}>
            <colgroup>
              <col className="zatca-col-move" />
              <col className="zatca-col-description" />
              <col className="zatca-col-qty" />
              <col className="zatca-col-rate" />
              {showDiscountColumn ? <col className="zatca-col-discount" /> : null}
              <col className="zatca-col-vat" />
              <col className="zatca-col-amount" />
              <col className="zatca-col-action" />
            </colgroup>
            <thead>
              <tr>
                <th className="vat-invoice-structured-table__index" aria-label={`${rows.length} rows`}>
                  <span className="zatca-row-count-badge">{rows.length}</span>
                </th>
                <th className="vat-invoice-structured-table__description">
                  <span>{descriptionLabel}</span>
                  <small lang="ar" dir="rtl">الوصف</small>
                  {resizeHandle("description", descriptionLabel)}
                </th>
                <th>
                  <div className="vat-invoice-uom-control">
                    <select className="vat-invoice-head-select vat-invoice-uom-select" value={UOM_OPTION_VALUES.has(unitLabel) ? unitLabel : CUSTOM_UOM_SELECT_VALUE} onChange={(event) => setUnitLabel(event.target.value === CUSTOM_UOM_SELECT_VALUE ? "" : event.target.value)} aria-label="Choose unit of measurement">
                      {UOM_OPTION_GROUPS.map((group) => <optgroup key={group.label} label={group.label}>{group.options.map((option) => <option key={option} value={option}>{option}</option>)}</optgroup>)}
                      <option value={CUSTOM_UOM_SELECT_VALUE}>Custom...</option>
                    </select>
                    <input className="vat-invoice-head-select vat-invoice-head-input vat-invoice-uom-custom" value={UOM_OPTION_VALUES.has(unitLabel) ? "" : unitLabel} onChange={(event) => setUnitLabel(event.target.value.replace(/\s+/g, " ").slice(0, 30))} onBlur={() => { if (!unitLabel.trim()) setUnitLabel(DEFAULT_QUANTITY_LABEL); }} disabled={UOM_OPTION_VALUES.has(unitLabel)} aria-label="Custom unit of measurement" maxLength={30} placeholder="Custom" />
                  </div>
                  <small lang="ar" dir="rtl">الوحدة</small>
                  {resizeHandle("qty", "Unit of measurement")}
                </th>
                <th>
                  <select className="vat-invoice-head-select" value={priceLabel} onChange={(event) => setPriceLabel(event.target.value)} aria-label="Rate or price label">
                    <option value="Rate">Rate</option><option value="Price">Price</option><option value="Unit price">Unit price</option>
                  </select>
                  <small lang="ar" dir="rtl">السعر</small>
                  {resizeHandle("rate", "Rate")}
                </th>
                {showDiscountColumn ? (
                  <th>
                    <div className="vat-invoice-head-split">
                      <span>Discount</span>
                      <select className="vat-invoice-head-select vat-invoice-head-select--compact" value={discountType} onChange={(event) => setDiscountType(event.target.value as DiscountType)} aria-label="Discount type"><option value="#">#</option><option value="%">%</option></select>
                    </div>
                    <small lang="ar" dir="rtl">الخصم</small>
                    {resizeHandle("discount", "Discount")}
                  </th>
                ) : null}
                <th>
                  <span>VAT</span><small lang="ar" dir="rtl">نسبة الضريبة</small>
                  {resizeHandle("vat", "VAT")}
                </th>
                <th>
                  <span>Amount</span><small lang="ar" dir="rtl">الإجمالي</small>
                  {resizeHandle("amount", "Amount")}
                </th>
                <th className="docgen-builder-table-actions-head" aria-label="Row actions"><span>Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.id} className="zatca-line-items-table__entry-row">
                  <td className="vat-invoice-structured-table__center vat-invoice-editor-index-cell" data-label="Move">
                    <div className="zatca-line-items-table__move-actions" aria-label={`Move row ${index + 1}`}>
                      <button type="button" onClick={() => move(index, -1)} disabled={index === 0} aria-label={`Move row ${index + 1} up`} title="Move row up"><ArrowUp size={14} /></button>
                      {index === rows.length - 1
                        ? <button type="button" onClick={addRow} aria-label="Add row" title="Add row" className="zatca-row-add-button">+</button>
                        : <button type="button" onClick={() => move(index, 1)} aria-label={`Move row ${index + 1} down`} title="Move row down"><ArrowDown size={14} /></button>}
                    </div>
                  </td>
                  <td className="vat-invoice-structured-table__description" data-label={descriptionLabel}>
                    <div className="field"><textarea aria-label={`${descriptionLabel} row ${index + 1}`} className="input vat-invoice-editor-description" rows={2} value={row.description} onChange={(event) => updateRow(index, { description: event.target.value })} placeholder={descriptionPlaceholder} /></div>
                  </td>
                  <td data-label="Qty"><FieldInput type="number" min="0" step="0.01" value={row.quantity} onChange={(event) => updateRow(index, { quantity: Number(event.target.value) || 0 })} aria-label={`Quantity for row ${index + 1}`} /></td>
                  <td data-label={priceLabel}><FieldInput className="vat-invoice-editor-money-input" type="number" min="0" step="0.01" value={row.unitPrice} onChange={(event) => updateRow(index, { unitPrice: Number(event.target.value) || 0 })} aria-label={`${priceLabel} for row ${index + 1}`} /></td>
                  {showDiscountColumn ? <td data-label="Discount"><FieldInput className="vat-invoice-editor-money-input" type="number" min="0" max={discountType === "%" ? 100 : undefined} step="0.01" value={row.discount} onChange={(event) => updateRow(index, { discount: Number(event.target.value) || 0 })} aria-label={`Discount for row ${index + 1}`} /></td> : null}
                  <td data-label="VAT %"><FieldInput type="number" min="0" max="100" step="0.01" value={row.vatRate} onChange={(event) => { const vatRate = Math.min(100, Math.max(0, Number(event.target.value) || 0)); updateRow(index, phase2TaxMode ? { taxCategory: vatRate > 0 ? "S" : "Z", vatRate, taxExemptionReasonCode: "", taxExemptionReason: "" } : { vatRate }); }} aria-label={`VAT percentage for row ${index + 1}`} /></td>
                  <td className="vat-invoice-structured-table__number" data-label="Amount">{money(computed[index].net)}</td>
                  <td className="docgen-builder-table-actions-cell" data-label="Actions">
                    <div className="vat-invoice-editor-row-actions docgen-builder-row-actions" aria-label={`Actions for row ${index + 1}`}><button type="button" onClick={() => removeRow(index)} disabled={rows.length === 1} aria-label={`Remove row ${index + 1}`} title="Remove row"><Trash2 size={14} /></button></div>
                  </td>
                </tr>
              ))}

              <tr className="vat-invoice-structured-table__total zatca-line-items-table__summary-row">
                <td colSpan={showDiscountColumn ? 6 : 5} className="vat-invoice-structured-table__total-label"><span>{subtotalLabel}</span><small lang="ar" dir="rtl">الإجمالي</small></td>
                <td className="vat-invoice-structured-table__number">{money(subtotal)}</td>
                <td className="docgen-builder-table-actions-cell docgen-builder-table-actions-cell--summary" aria-hidden="true" />
              </tr>
              <tr className="vat-invoice-structured-table__tax zatca-line-items-table__summary-row">
                <td colSpan={showDiscountColumn ? 6 : 5} className="vat-invoice-structured-table__total-label"><span>VAT</span><small lang="ar" dir="rtl">الضريبة</small></td>
                <td className="vat-invoice-structured-table__number">{money(vat)}</td>
                <td className="docgen-builder-table-actions-cell docgen-builder-table-actions-cell--summary" aria-hidden="true" />
              </tr>

              {adjustments.map((adjustment, index) => {
                const raw = adjustment.amountType === "%" ? subtotal * Math.max(0, adjustment.amount) / 100 : Math.max(0, adjustment.amount);
                const signed = adjustmentIsDeduction(adjustment.type) ? -raw : raw;
                return (
                  <tr key={adjustment.id} className="vat-invoice-structured-table__shipping zatca-line-items-table__summary-row">
                    <td colSpan={phase2TaxMode ? (showDiscountColumn ? 3 : 2) : 4} className="vat-invoice-structured-table__total-label"><span>Additional charges / deductions</span></td>
                    <td colSpan={phase2TaxMode ? 2 : (showDiscountColumn ? 2 : 1)} className="vat-invoice-structured-table__adjustment-type">
                      <div className="vat-invoice-adjustment-editor">
                        <select className="vat-invoice-head-select vat-invoice-adjustment-select" value={adjustment.type} onChange={(event) => updateAdjustment(index, { type: event.target.value as AdjustmentType })} aria-label={`Adjustment type ${index + 1}`}>
                          {adjustmentOptions.map((value) => <option key={value} value={value}>{adjustmentLabels[value]}</option>)}
                        </select>
                        <div className="vat-invoice-adjustment-amount-control">
                          <FieldInput className="vat-invoice-editor-money-input" type="number" min="0" step="0.01" value={adjustment.amount} onChange={(event) => updateAdjustment(index, { amount: Number(event.target.value) || 0 })} aria-label={`Adjustment amount ${index + 1}`} />
                          <select className="vat-invoice-head-select vat-invoice-head-select--compact" value={adjustment.amountType} onChange={(event) => updateAdjustment(index, { amountType: event.target.value as AmountType })} aria-label={`Adjustment amount type ${index + 1}`}><option value="#">#</option><option value="%">%</option></select>
                        </div>
                      </div>
                    </td>
                    {phase2TaxMode ? (
                      <td className="vat-invoice-structured-table__adjustment-type vat-invoice-vat-cell" data-label="VAT %">
                        <FieldInput type="number" min="0" max="100" step="0.01" value={adjustment.vatRate} onChange={(event) => { const vatRate = Math.min(100, Math.max(0, Number(event.target.value) || 0)); updateAdjustment(index, { taxCategory: vatRate > 0 ? "S" : "Z", vatRate, taxExemptionReasonCode: "", taxExemptionReason: "" }); }} aria-label={`VAT percentage for adjustment ${index + 1}`} />
                      </td>
                    ) : null}
                    <td className="vat-invoice-structured-table__adjustment-amount">
                      <span className="vat-invoice-adjustment-signed-preview">{signed < 0 ? "-" : ""}{money(Math.abs(signed))}</span>
                    </td>
                    <td className="docgen-builder-table-actions-cell docgen-builder-table-actions-cell--summary">
                      <div className="vat-invoice-editor-row-actions docgen-builder-row-actions">
                        {index === adjustments.length - 1 ? <button type="button" onClick={addAdjustment} aria-label="Add adjustment" title="Add adjustment" className="zatca-row-add-button">+</button> : null}
                        {adjustments.length > 1 ? <button type="button" onClick={() => removeAdjustment(index)} aria-label={`Remove adjustment ${index + 1}`} title="Remove adjustment"><Trash2 size={14} /></button> : null}
                      </div>
                    </td>
                  </tr>
                );
              })}

              <tr className="vat-invoice-structured-table__net zatca-line-items-table__summary-row">
                <td colSpan={showDiscountColumn ? 6 : 5} className="vat-invoice-structured-table__total-label"><span>{netLabel}</span><small lang="ar" dir="rtl">المبلغ الصافي</small></td>
                <td className="vat-invoice-structured-table__net-value">{currency} {money(total)}</td>
                <td className="docgen-builder-table-actions-cell docgen-builder-table-actions-cell--summary" aria-hidden="true" />
              </tr>
            </tbody>
        </InvoiceTableFrame>
        {phase2TaxMode && (rows.some((row) => row.taxCategory !== "S") || adjustments.some((item) => item.amount > 0 && item.taxCategory !== "S")) ? (
          <div className="ui-v2-phase2-tax-reasons" aria-label="Phase 2 VAT reasons">
            <div className="ui-v2-phase2-tax-reasons__head"><strong>VAT treatment reasons</strong><span>Only non-standard VAT treatments need extra ZATCA reason information.</span></div>
            {rows.map((row, index) => row.taxCategory === "S" ? null : (
              <div className="ui-v2-phase2-tax-reason-row" key={`line-tax-${row.id}`}>
                <span><strong>Line {index + 1}</strong><small>{row.description.trim() || "Untitled line"}</small></span>
                <select className="ui-v2-input" value={row.taxExemptionReasonCode} onChange={(event) => updateRow(index, { taxExemptionReasonCode: event.target.value, taxExemptionReason: row.taxCategory === "O" ? row.taxExemptionReason : phase2ReasonLabel(row.taxCategory, event.target.value) })} aria-label={`Tax reason code for line ${index + 1}`}><option value="">Select reason</option>{phase2TaxReasonOptions[row.taxCategory].map((reason) => <option key={reason.value} value={reason.value}>{reason.value} · {reason.label}</option>)}</select>
                {row.taxCategory === "O" ? <input className="ui-v2-input" value={row.taxExemptionReason} onChange={(event) => updateRow(index, { taxExemptionReason: event.target.value })} placeholder="Outside-scope reason" aria-label={`Outside-scope reason for line ${index + 1}`} /> : <span className="ui-v2-phase2-tax-reason-row__resolved">{phase2ReasonLabel(row.taxCategory, row.taxExemptionReasonCode) || "Reason required"}</span>}
              </div>
            ))}
            {adjustments.map((item, index) => !(item.amount > 0) || item.taxCategory === "S" ? null : (
              <div className="ui-v2-phase2-tax-reason-row" key={`adjustment-tax-${item.id}`}>
                <span><strong>{adjustmentLabels[item.type]}</strong><small>Document-level {item.type === "discount" ? "allowance" : "charge"}</small></span>
                <select className="ui-v2-input" value={item.taxExemptionReasonCode} onChange={(event) => updateAdjustment(index, { taxExemptionReasonCode: event.target.value, taxExemptionReason: item.taxCategory === "O" ? item.taxExemptionReason : phase2ReasonLabel(item.taxCategory, event.target.value) })} aria-label={`Tax reason code for adjustment ${index + 1}`}><option value="">Select reason</option>{phase2TaxReasonOptions[item.taxCategory].map((reason) => <option key={reason.value} value={reason.value}>{reason.value} · {reason.label}</option>)}</select>
                {item.taxCategory === "O" ? <input className="ui-v2-input" value={item.taxExemptionReason} onChange={(event) => updateAdjustment(index, { taxExemptionReason: event.target.value })} placeholder="Outside-scope reason" aria-label={`Outside-scope reason for adjustment ${index + 1}`} /> : <span className="ui-v2-phase2-tax-reason-row__resolved">{phase2ReasonLabel(item.taxCategory, item.taxExemptionReasonCode) || "Reason required"}</span>}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}
