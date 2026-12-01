import type { PartyOption } from "./BuilderShared";

export const sellerOptions: PartyOption[] = [
  { value: "active-business", name: "Active business", meta: "Business profile" },
];

export const customerOptions: PartyOption[] = [
  { value: "", name: "Select customer", meta: "Search or create a party" },
];

export const supplierOptions: PartyOption[] = [
  { value: "", name: "Select supplier", meta: "Search or create a party" },
];
