import "./InvoiceTableFrame.helpers";
import type { CSSProperties, ReactNode, Ref } from "react";

// One DOM/style contract for the invoice and operational document tables.
// Callers own their columns, row values and totals; this module owns the frame.


export type LineTableFrameProps = {
  wrapRef: Ref<HTMLDivElement>;
  style: CSSProperties;
  ariaLabel: string;
  rowCount?: number;
  semantic?: boolean;
  children: ReactNode;
};

export default function InvoiceTableFrame({ wrapRef, style, ariaLabel, rowCount, semantic = false, children }: LineTableFrameProps) {
  return (
    <div ref={wrapRef} className={`vat-invoice-structured-wrap vat-invoice-structured-wrap--editor${semantic ? " business-document-line-table-wrap" : ""}`} role="region" tabIndex={0} aria-label={ariaLabel}>
      <table className={`vat-invoice-structured-table zatca-line-items-table zatca-line-items-table--invoice${semantic ? " business-document-line-table" : ""}`} style={style} aria-rowcount={rowCount}>
        {children}
      </table>
    </div>
  );
}
