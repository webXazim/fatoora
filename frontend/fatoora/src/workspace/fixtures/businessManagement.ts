export type PrototypeBusiness = {
  id: string;
  legalName: string;
  displayName: string;
  vatNumber: string;
  crNumber: string;
  country: string;
  currency: string;
  status: "Active" | "Ready";
  current?: boolean;
};

export const prototypeBusinesses: PrototypeBusiness[] = [
  { id: "a2tdev", legalName: "A2T Development Company", displayName: "A2TDEV", vatNumber: "310122393500003", crNumber: "1010928104", country: "Saudi Arabia", currency: "SAR", status: "Active", current: true },
  { id: "northstar", legalName: "Northstar Contracting Establishment", displayName: "Northstar Contracting", vatNumber: "311902755100003", crNumber: "1011472208", country: "Saudi Arabia", currency: "SAR", status: "Ready" },
];

export type PrototypeReportRow = {
  document: string;
  type: string;
  party: string;
  date: string;
  taxable: string;
  vat: string;
  total: string;
  payment: "Paid" | "Partial" | "Outstanding";
};

export const prototypeReportRows: PrototypeReportRow[] = [
  { document: "INV-2026-00281", type: "VAT Invoice", party: "Almarai Trading Co.", date: "13 Aug 2026", taxable: "SAR 15,869.57", vat: "SAR 2,380.43", total: "SAR 18,250.00", payment: "Paid" },
  { document: "INV-2026-00280", type: "VAT Invoice", party: "Saudi Build Group", date: "12 Aug 2026", taxable: "SAR 23,860.87", vat: "SAR 3,579.13", total: "SAR 27,440.00", payment: "Partial" },
  { document: "RV-2026-00054", type: "Receipt Voucher", party: "Northline Contracting", date: "11 Aug 2026", taxable: "—", vat: "—", total: "SAR 9,750.00", payment: "Paid" },
  { document: "INV-2026-00279", type: "VAT Invoice", party: "Eastern Industrial Co.", date: "10 Aug 2026", taxable: "SAR 5,500.00", vat: "SAR 825.00", total: "SAR 6,325.00", payment: "Outstanding" },
  { document: "PI-2026-00042", type: "Proforma Invoice", party: "Jubail Mechanical", date: "9 Aug 2026", taxable: "SAR 63,800.00", vat: "—", total: "SAR 63,800.00", payment: "Outstanding" },
  { document: "SA-2026-00009", type: "Service Agreement", party: "Horizon Facilities", date: "8 Aug 2026", taxable: "SAR 120,000.00", vat: "—", total: "SAR 120,000.00", payment: "Partial" },
];
