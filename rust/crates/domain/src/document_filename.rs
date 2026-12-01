/// User-facing output names identify the document type and number, including
/// older artifacts whose storage key contains only a number.
pub fn document_filename(code: &str, name: &str, number: &str, fallback_id: &str, format: &str, stationery: &str) -> String {
    let label = if code.trim().is_empty() {
        name.trim().to_owned()
    } else {
        code.trim().split('_').map(|word| {
            if word.eq_ignore_ascii_case("vat") { return "VAT".to_owned(); }
            let mut chars = word.chars();
            match chars.next() {
                Some(first) => format!("{}{}", first.to_uppercase(), chars.as_str().to_lowercase()),
                None => String::new(),
            }
        }).collect::<Vec<_>>().join(" ")
    };
    let label = safe_component(&label, "Document");
    let identity = safe_component(number, fallback_id);
    let suffix = if format == "pdf" {
        match stationery { "blank" => "-blank-letterhead", "letterhead" => "-letterhead", _ => "" }
    } else { "" };
    let extension = match format { "pdf" => "pdf", "docx" => "docx", _ => "bin" };
    format!("{label}_{identity}{suffix}.{extension}")
}

fn safe_component(value: &str, fallback: &str) -> String {
    let mut result = String::new();
    for ch in value.trim().chars() {
        if ch.is_ascii_alphanumeric() || matches!(ch, '-' | '_') { result.push(ch); }
        else if !result.ends_with('_') { result.push('_'); }
    }
    let result = result.trim_matches(|ch| ch == '_' || ch == '-').chars().take(80).collect::<String>();
    if result.is_empty() { fallback.to_owned() } else { result }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_include_the_type_and_identity_in_each_supported_format() {
        assert_eq!(document_filename("vat_invoice", "", "113", "draft-id", "pdf", ""), "VAT_Invoice_113.pdf");
        assert_eq!(document_filename("credit_note", "", "CN-113", "draft-id", "pdf", "blank"), "Credit_Note_CN-113-blank-letterhead.pdf");
        assert_eq!(document_filename("purchase_order", "", "PO-42", "draft-id", "docx", "letterhead"), "Purchase_Order_PO-42.docx");
        assert_eq!(document_filename("quotation", "", "", "draft-id", "pdf", "letterhead"), "Quotation_draft-id-letterhead.pdf");
    }

    #[test]
    fn unsafe_or_empty_numbers_cannot_create_paths_or_number_only_names() {
        assert_eq!(document_filename("vat_invoice", "", "../INV / 001\r\n", "draft-id", "pdf", ""), "VAT_Invoice_INV_001.pdf");
        assert_eq!(document_filename("", "", "..", "draft-id", "pdf", ""), "Document_draft-id.pdf");
    }
}
