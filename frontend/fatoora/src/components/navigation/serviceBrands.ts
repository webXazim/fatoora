import mailLogo from "../../assets/logos/cs-mail.svg";
import mailerLogo from "../../assets/logos/cs-mailer.svg";
import docsLogo from "../../assets/logos/cs-fatoora.svg";
import connectLogo from "../../assets/logos/cs-connect.svg";
import notesLogo from "../../assets/logos/cs-notes.svg";
import keylangLogo from "../../assets/logos/cs-keylang.svg";

export const CONNECT_BRAND_LOGO = connectLogo;
export const brandLogos = { mail: mailLogo, mailer: mailerLogo, docs: docsLogo, connect: connectLogo, notes: notesLogo, keylang: keylangLogo };

export const SERVICE_BRANDS = [
  { key: "mail", label: "CS Mail", description: "Business email", href: "https://mail.crescentsphere.com" },
  { key: "mailer", label: "CS Mailer", description: "Transactional email", href: "https://mailer.crescentsphere.com" },
  { key: "docs", label: "CS Fatoora", description: "Operations", href: "https://docs.crescentsphere.com" },
  { key: "connect", label: "CS Connect", description: "Communication", href: "https://connect.crescentsphere.com" },
  { key: "notes", label: "CS Notes", description: "Secure notes", href: "https://notes.crescentsphere.com" },
  { key: "keylang", label: "CS KeyLang", description: "Typing & language", href: "https://keylang.crescentsphere.com" },
] as const;

export type ServiceKey = keyof typeof brandLogos;
