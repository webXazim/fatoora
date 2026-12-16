//! Structured commercial output. Tax evidence remains exclusive to tax documents.
use super::*;

fn scalar(map: &Map<String, Value>, key: &str) -> String {
    map.get(key).and_then(value_scalar_text).unwrap_or_default()
}

fn date(value: &str) -> String {
    NaiveDate::parse_from_str(value, "%Y-%m-%d").map(|value| value.format("%d-%b-%Y").to_string()).unwrap_or_else(|_| value.into())
}

pub(super) fn metadata_html(model: &PresentationModel, output:&OutputSpec, metrics:&TaxTextMetrics) -> String {
    let map = model.payload.as_object().cloned().unwrap_or_default();
    let (number, issue, extra) = match model.definition_code.as_str() {
        "quotation" => ("Quotation #", "Issue Date", Some(("Valid Until", scalar(&map,"valid_until")))),
        "purchase_order" => ("Purchase Order #", "Issue Date", Some(("Delivery Date", scalar(&map,"requested_delivery")))),
        "proforma_invoice" => ("Proforma #", "Issue Date", Some(("Payment Due", model.due_date.clone()))),
        "delivery_note" => ("Delivery Note #", "Delivery Date", None),
        "receipt_voucher" => ("Receipt #", "Receipt Date", None),
        "payment_voucher" => ("Payment #", "Payment Date", None),
        "service_agreement" => ("Agreement #", "Agreement Date", Some(("Commencement", scalar(&map,"commencement_date")))),
        _ => ("Document #", "Issue Date", None),
    };
    let mut fields = vec![(number, model.number.clone()), (issue, model.issue_date.clone())];
    if let Some((label,value)) = extra.filter(|(_,value)| !value.trim().is_empty()) { fields.push((label,date(&value))); }
    let value_width=tax_content_width_pt(output)*0.3228*0.49-printpdf::Pt::from(printpdf::Mm(0.75)).0;
    let rows = fields.iter().filter(|(_,value)| !value.is_empty()).map(|(label,value)| {
        let value=wrap_table_text(value,value_width,metrics,8.0,false).iter().map(|line|esc(line)).collect::<Vec<_>>().join("<br/>");
        format!("<tr><td>{}</td><td class=\"colon\">:</td><td class=\"value\">{value}</td></tr>",esc(label))
    }).collect::<String>();
    format!(r#"<html><head><style>body{{margin:0;font-family:'DocgenSans';font-size:8pt;line-height:4mm;color:#111}}table{{width:100%;border-collapse:collapse;table-layout:fixed}}td{{padding:0 0 3mm;vertical-align:top;white-space:nowrap}}.colon{{text-align:center}}.value{{text-align:right;white-space:nowrap}}</style></head><body><table><colgroup><col style="width:46%"/><col style="width:5%"/><col style="width:49%"/></colgroup>{rows}</table></body></html>"#)
}

fn section(title: &str, content: &str) -> String {
    if content.trim().is_empty() { return String::new(); }
    format!("<section><h3>{}</h3><div class=\"prose\">{}</div></section>",esc(title),note_html(&rich_text_plain(content)))
}

fn details_table(title: &str, values: &[(String,String)]) -> String {
    let rows = values.iter().filter(|(_,value)| !value.trim().is_empty()).map(|(label,value)| format!("<tr><td class=\"detail-label\">{}</td><td>{}</td></tr>",esc(label),note_html(&rich_text_plain(value)))).collect::<String>();
    if rows.is_empty() { return String::new(); }
    format!("<section><h3>{}</h3><table class=\"details\">{rows}</table></section>",esc(title))
}

// These schedules retain their domain columns: fulfilment is not a priced invoice,
// and a payment allocation is not a quantity/rate line.
fn schedule(title: &str, rows: &[Value], columns: &[(&str,&str)], widths: &[f32], output:&OutputSpec, metrics:&TaxTextMetrics, first_budget:Option<f32>) -> String {
    schedule_measured(title,rows,columns,widths,output,metrics,first_budget).0
}

fn schedule_measured(title: &str, rows: &[Value], columns: &[(&str,&str)], widths: &[f32], output:&OutputSpec, metrics:&TaxTextMetrics, first_budget:Option<f32>) -> (String,f32) {
    let populated = rows.iter().filter_map(Value::as_object).filter(|row| columns.iter().any(|(key,_)| {
        !matches!(*key,"owner"|"uom"|"condition"|"type"|"status"|"billing") && !matches!(scalar(row,key).as_str(),""|"0"|"0.00")
    })).collect::<Vec<_>>();
    if populated.is_empty() { return (String::new(),first_budget.unwrap_or(100.0)+18.0); }
    let weight_sum=widths.iter().sum::<f32>();
    let widths=widths.iter().map(|width|width*96.0/weight_sum).collect::<Vec<_>>();
    let header = format!("<th style=\"width:4%\">#</th>{}",columns.iter().zip(&widths).map(|((_,label),width)|format!("<th style=\"width:{width:.2}%\">{}</th>",esc(label))).collect::<String>());
    let content_width=tax_content_width_pt(output);
    let mut heights=Vec::new();
    let body = populated.iter().enumerate().map(|(index,row)| {
        let mut row_lines=1usize;
        let cells = columns.iter().zip(&widths).map(|((key,_),width)| {
            let value = if *key=="remaining" {
                let read = |key| decimal_value_any(row,&[key]).unwrap_or_default();
                if columns.iter().any(|(key,_)|*key=="delivered") {
                    if read("ordered").is_zero() { "—".into() } else { (read("ordered")-read("previous")-read("delivered")).max(rust_decimal::Decimal::ZERO).normalize().to_string() }
                } else { (read("outstanding")-read("amount")).max(rust_decimal::Decimal::ZERO).round_dp(2).to_string() }
            } else if *key=="fee_total" {
                (decimal_value_any(row,&["periods"]).unwrap_or_default()*decimal_value_any(row,&["unitFee","unit_fee"]).unwrap_or_default()).round_dp(2).to_string()
            } else if matches!(*key,"outstanding"|"remaining") && columns.iter().any(|(key,_)|*key=="type") && decimal_value_any(row,&["outstanding"]).unwrap_or_default().is_zero() && !matches!(scalar(row,"type").as_str(),""|"Supplier invoice"|"Settlement") { "—".into() }
            else if *key=="unitFee" { decimal_value_any(row,&["unitFee","unit_fee"]).unwrap_or_default().to_string() }
            else if *key=="uom" && scalar(row,key).is_empty() { "EA".into() }
            else { scalar(row,key) };
            let monetary=matches!(*key,"amount"|"outstanding"|"unitFee"|"fee_total"|"unit_price"|"total") || (*key=="remaining" && !columns.iter().any(|(key,_)|*key=="delivered"));
            let value=if monetary {value.parse::<rust_decimal::Decimal>().map(|v|format!("{:.2}",v.round_dp(2))).unwrap_or(value)} else if matches!(*key,"documentDate"|"due") {date(&value)} else {value};
            let alignment=if monetary||matches!(*key,"ordered"|"previous"|"delivered"|"remaining"|"periods") {"right"} else {""};
            let cell_width=content_width*width/100.0-printpdf::Pt::from(printpdf::Mm(2.0)).0;
            let mut values=vec![rich_text_plain(&value)];
            if *key=="reference" && columns.iter().any(|(key,_)|*key=="account") {
                for (label,key) in [("Project","project"),("Cost Center","costCenter")] {
                    let value=scalar(row,key);if !value.trim().is_empty(){values.push(format!("{label}: {}",rich_text_plain(&value)));}
                }
            }
            if *key=="description" && columns.iter().any(|(key,_)|*key=="delivered") {
                for (label,key) in [("Condition","condition"),("Batch / Serial","traceability"),("Remarks","remarks")] {
                    let value=scalar(row,key);
                    if !value.trim().is_empty(){values.push(format!("{label}: {}",rich_text_plain(&value)));}
                }
            }
            let lines=values.iter().flat_map(|value|value.lines().flat_map(|line|wrap_table_text(line,cell_width,metrics,7.0,false))).collect::<Vec<_>>();
            row_lines=row_lines.max(lines.len());
            format!("<td class=\"{alignment}\">{}</td>",lines.iter().map(|line|esc(line)).collect::<Vec<_>>().join("<br/>"))
        }).collect::<String>();
        // Explicit measured chunks avoid the native HTML table splitter, which
        // drops repeated headings and leaves open borders at page boundaries.
        heights.push(row_lines as f32*3.3+3.5);
        format!("<tr class=\"line-row\"><td class=\"center\">{}</td>{cells}</tr>",index+1)
    }).collect::<Vec<_>>();
    let voucher_reserve=if matches!(title,"Payment Allocations"|"Receipt Allocations"){30.0}else{0.0};
    let continuation_budget=(output.continuation_usable_height_mm()-75.0-voucher_reserve).max(30.0);
    let fresh_page=(first_budget.is_none() && heights.iter().sum::<f32>()>100.0) || first_budget.is_some_and(|budget|budget-voucher_reserve<heights[0]);
    let first_budget=first_budget.map(|budget|budget-voucher_reserve).unwrap_or(if fresh_page{continuation_budget}else{100.0});
    let first_budget=if fresh_page{continuation_budget}else{first_budget};
    let chunks=schedule_chunks(&heights,first_budget,continuation_budget);
    let html=chunks.iter().enumerate().map(|(index,(offset,count))|{
        let page_break=if index>0 || fresh_page {"<pagebreak/>"}else{""};
        let caption=if index==0{title.to_owned()}else{format!("{title} (continued)")};
        let total=if index+1==chunks.len() && matches!(title,"Payment Allocations"|"Receipt Allocations"|"Fee Schedule") {
            let sum:rust_decimal::Decimal=populated.iter().map(|row| if title=="Fee Schedule" { decimal_value_any(row,&["periods"]).unwrap_or_default()*decimal_value_any(row,&["unitFee","unit_fee"]).unwrap_or_default() } else { decimal_value_any(row,&["amount"]).unwrap_or_default() }).sum();
            format!("<tr class=\"summary-row net\"><td colspan=\"{}\" class=\"right\">Total</td><td class=\"right\">{:.2}</td></tr>",columns.len(),sum.round_dp(2))
        } else {String::new()};
        format!("{page_break}<section><h3>{}</h3><table class=\"schedule\"><tbody><tr>{header}</tr>{}{total}</tbody></table></section>",esc(&caption),body[*offset..*offset+*count].join(""))
    }).collect();
    let (offset,count)=chunks.last().copied().unwrap();
    let remaining=(if chunks.len()>1 || fresh_page{continuation_budget}else{first_budget})-heights[offset..offset+count].iter().sum::<f32>()-if matches!(title,"Payment Allocations"|"Receipt Allocations"|"Fee Schedule"){8.0}else{0.0};
    (html,remaining)
}

pub(super) fn schedule_chunks(heights:&[f32],first_budget:f32,continuation_budget:f32)->Vec<(usize,usize)> {
    let mut chunks=Vec::new();let mut offset=0;
    while offset<heights.len() {
        let budget=if offset==0{first_budget}else{continuation_budget};
        let mut used=0.0;let mut count=0;
        while offset+count<heights.len() {
            let height=heights[offset+count];
            if count>0 && used+height>budget {break;}
            used+=height;count+=1;
        }
        chunks.push((offset,count));offset+=count;
    }
    // A final page with one row is avoidable when the preceding continuation
    // page has spare capacity. Balance by physical height, without losing rows.
    if chunks.len()>2 {
        let last=chunks.len()-1;
        while chunks[last-1].1>1 {
            let (start,count)=chunks[last-1];let moved=start+count-1;
            let before:f32=heights[start..moved].iter().sum();
            let after:f32=heights[moved..].iter().sum();
            if after>continuation_budget || after>before+heights[moved] {break;}
            chunks[last-1].1-=1;chunks[last].0-=1;chunks[last].1+=1;
        }
    }
    chunks
}

fn rows<'a>(map: &'a Map<String,Value>, key: &str) -> &'a [Value] {
    map.get(key).and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default()
}

// Explicitly wrap and paginate clauses: the native HTML engine does not keep
// headings with paragraphs despite CSS break-after:avoid.
fn agreement_clauses(clauses:&[Value],mut budget:f32,continuation:f32,output:&OutputSpec,metrics:&TaxTextMetrics)->(String,f32) {
    let mut html=String::new();
    for (index,clause) in clauses.iter().filter_map(Value::as_object).filter(|r|r.get("included")!=Some(&Value::Bool(false))).enumerate() {
        let plain=rich_text_plain(&scalar(clause,"content"));
        let lines=plain.lines().flat_map(|line|wrap_table_text(line,tax_content_width_pt(output)-4.0,metrics,8.0,false)).collect::<Vec<_>>();
        if lines.is_empty(){continue;}
        let mut offset=0;
        while offset<lines.len() {
            let title=format!("{}. {}{}",index+1,scalar(clause,"title"),if offset>0{" (continued)"}else{""});
            let headings=wrap_table_text(&title,tax_content_width_pt(output)-4.0,metrics,8.0,true);
            let head_height=headings.len() as f32*3.8+5.0;
            if budget<head_height+7.6 {html.push_str("<pagebreak/>");budget=continuation;}
            let count=(((budget-head_height)/3.8).floor() as usize).max(1).min(lines.len()-offset);
            html.push_str(&format!("<section><h3>{}</h3><div class=\"prose\">{}</div></section>",headings.iter().map(|line|esc(line)).collect::<Vec<_>>().join("<br/>"),lines[offset..offset+count].iter().map(|line|esc(line)).collect::<Vec<_>>().join("<br/>")));
            budget-=head_height+count as f32*3.8;offset+=count;
        }
    }
    (html,budget)
}

// Reserve enough vertical space for real recipient contact details.
pub(super) fn identity_height(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics)->f32 {
    if is_tax_document_family(&model.definition_code) && !model.mode.starts_with("zatca_phase2_"){return 36.0;}
    let width=tax_content_width_pt(output)*0.4233-printpdf::Pt::from(printpdf::Mm(4.0)).0;
    let party=&model.buyer;
    let address=[party.address.as_str(),party.city.as_str(),party.postal_code.as_str(),party.country.as_str()].into_iter().filter(|v|!v.trim().is_empty()).collect::<Vec<_>>().join(", ");
    let mut height=7.0;
    for (value,bold) in [(party.name.clone(),true),(party.name_ar.clone(),false),(if party.vat.is_empty(){String::new()}else{format!("VAT: {}",party.vat)},false),(if party.cr.is_empty(){String::new()}else{format!("CR: {}",party.cr)},false),(address,false),(party.email.clone(),false),(party.phone.clone(),false)] {
        if !value.is_empty(){height+=wrap_table_text(&value,width,metrics,8.4,bold).len() as f32*4.0;}
    }
    (height+5.0).max(if model.mode.starts_with("zatca_phase2_"){super::phase2::metadata_height(model)}else{36.0})
}

fn recipient_html(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics)->String {
    let width=tax_content_width_pt(output)*0.4233-printpdf::Pt::from(printpdf::Mm(4.0)).0;
    let party=&model.buyer;
    let address=[party.address.as_str(),party.city.as_str(),party.postal_code.as_str(),party.country.as_str()].into_iter().filter(|v|!v.trim().is_empty()).collect::<Vec<_>>().join(", ");
    [(party.name.clone(),true),(party.name_ar.clone(),false),(if party.vat.is_empty(){String::new()}else{format!("VAT: {}",party.vat)},false),(if party.cr.is_empty(){String::new()}else{format!("CR: {}",party.cr)},false),(address,false),(party.email.clone(),false),(party.phone.clone(),false)].iter().filter(|(value,_)|!value.is_empty()).map(|(value,bold)|{
        let content=tax_cell_html(value,width,metrics,8.4,*bold);
        format!("<div>{}{content}{}</div>",if *bold{"<strong>"}else{""},if *bold{"</strong>"}else{""})
    }).collect()
}

fn domain_content(model: &PresentationModel, output:&OutputSpec, metrics:&TaxTextMetrics) -> String {
    let map=model.payload.as_object().cloned().unwrap_or_default();
    match model.definition_code.as_str() {
        "delivery_note" => {
            let items = if rows(&map,"line_items").is_empty() { rows(&map,"items") } else { rows(&map,"line_items") };
            let order=items.iter().filter_map(Value::as_object).any(|row|decimal_value_any(row,&["ordered"]).is_some_and(|v|v>rust_decimal::Decimal::ZERO));
            let previous=items.iter().filter_map(Value::as_object).any(|row|decimal_value_any(row,&["previous"]).is_some_and(|v|v>rust_decimal::Decimal::ZERO));
            let mut columns=vec![("description","Description")];let mut widths=vec![if order{48.}else{72.}];
            if order {columns.push(("ordered","Ordered"));widths.push(if previous{10.}else{14.});}
            if previous {columns.push(("previous","Previous"));widths.push(10.);}
            columns.extend([("delivered","Delivered"),("uom","Unit")]);widths.extend([if order{14.}else{18.},10.]);
            if order {columns.push(("remaining","Remaining"));widths.push(if previous{8.}else{14.});}
            let mut html=String::new();
            if let Some(details)=map.get("delivery_details").and_then(Value::as_object) {
                html.push_str(&details_table("Delivery Details",&[("Order / PO","order_reference"),("Dispatch Reference","dispatch_reference"),("From","from"),("Delivery Site","to"),("Receiver Contact","receiver_contact"),("Carrier","carrier"),("Driver","driver"),("Vehicle","vehicle"),("Packages","package_count"),("Gross Weight","gross_weight")].iter().map(|(label,key)|(label.to_string(),scalar(details,key))).collect::<Vec<_>>()));
                html.push_str(&section("Dispatch Notes",&scalar(details,"dispatch_notes")));
            }
            html.push_str(&schedule("Delivered Items",items,&columns,&widths,output,metrics,Some(output.first_usable_height_mm()-175.0-(document_header_height(model,output,metrics)-35.75)-(identity_height(model,output,metrics)-36.0))));
            if let Some(proof)=map.get("receiving_proof").and_then(Value::as_object) {
                html.push_str(&details_table("Receiving Evidence",&[("Received By","received_by"),("Designation","designation"),("Received Date","received_date"),("Received Time","received_time")].iter().map(|(label,key)|(label.to_string(),if *key=="received_date"{date(&scalar(proof,key))}else{scalar(proof,key)})).collect::<Vec<_>>()));
            }
            if let Some(details)=map.get("delivery_details").and_then(Value::as_object) {html.push_str(&section("Receiving / Discrepancy Notes",&scalar(details,"receiving_notes")));}
            html
        },
        "receipt_voucher"|"payment_voucher" => {
            let payment=model.definition_code=="payment_voucher";
            let mut html=if !payment && scalar(&map,"allocation_mode")=="on-account" {
                let mut treatment=section("Receipt Treatment","Received on account / as an advance; no document allocation recorded.");
                if let Some(account)=map.get("on_account").and_then(Value::as_object) {treatment.push_str(&details_table("On-account Receipt",&[("Control Account".into(),scalar(account,"control_account")),("Customer Reference".into(),scalar(account,"reference"))]));}
                treatment
            } else if payment {
                let balances=rows(&map,"allocations").iter().filter_map(Value::as_object).any(|row|decimal_value_any(row,&["outstanding"]).is_some_and(|v|v>rust_decimal::Decimal::ZERO));
                let columns=if balances {vec![("reference","Reference / Purpose"),("type","Purpose"),("account","Account"),("outstanding","Balance"),("amount","Paid")]} else {vec![("reference","Reference / Purpose"),("type","Purpose"),("account","Account"),("amount","Paid")]};
                let widths=if balances {vec![28.,22.,20.,15.,15.]}else{vec![34.,24.,24.,18.]};
                schedule("Payment Allocations",rows(&map,"allocations"),&columns,&widths,output,metrics,Some(output.first_usable_height_mm()-160.0-(document_header_height(model,output,metrics)-35.75)-(identity_height(model,output,metrics)-36.0)))
            } else {
                let rows=rows(&map,"allocations");
                let has_value=|key|rows.iter().filter_map(Value::as_object).any(|r| !scalar(r,key).trim().is_empty());
                let mut columns=vec![("reference","Reference")];let mut widths=vec![68.];
                if has_value("documentDate") {columns.push(("documentDate","Date"));widths.push(18.);widths[0]-=18.;}
                if has_value("description") {columns.push(("description","Description"));widths.push(30.);widths[0]-=30.;}
                columns.extend([("outstanding","Outstanding"),("amount","Applied")]);widths.extend([16.,16.]);
                schedule("Receipt Allocations",rows,&columns,&widths,output,metrics,Some(output.first_usable_height_mm()-160.0-(document_header_height(model,output,metrics)-35.75)-(identity_height(model,output,metrics)-36.0)))
            };
            if let Some(instrument)=map.get("payment_instrument").and_then(Value::as_object) {
                let keys: &[(&str,&str)]=match scalar(instrument,"method").as_str() {
                    "cash"=>&[("cashAccount","Cash Account"),("cashDesk","Cash Desk")],
                    "cheque"=>&[("chequeNumber","Cheque #"),("chequeDate","Cheque Date"),("issuingBank","Issuing Bank"),("depositAccount","Deposit Account")],
                    "card"=>&[("terminalReference","Terminal Reference"),("authorizationCode","Authorization Code"),("settlementAccount","Settlement Account")],
                    _=>&[("bankAccount","Bank Account"),("transactionReference","Transaction Reference"),("valueDate","Value Date"),("transferNote","Transfer Note")],
                };
                let mut details=vec![("Method".into(),if scalar(instrument,"method")=="bank" {"Bank Transfer".into()}else{labelize(&scalar(instrument,"method"))})];
                details.extend(keys.iter().map(|(key,label)|(label.to_string(),if key.ends_with("Date"){date(&scalar(instrument,key))}else{scalar(instrument,key)})));
                html.push_str(&details_table("Payment Details",&details));
            }
            html.push_str(&section("Narration",&scalar(&map,"narration")));
            html
        },
        "service_agreement" => {
            let mut html=section("Agreement",&scalar(&map,"agreement_title"));
            let details=[("Contract Value","contract_value"),("Pricing Model","pricing_model"),("Billing Cycle","billing_cycle"),("Payment Terms","payment_terms"),("Tax Basis","tax_basis"),("Expiry Date","expiry_date"),("Service Location","service_location"),("Governing Law","governing_law"),("Dispute Forum","dispute_forum"),("Renewal","renewal_model"),("Notice Period (days)","notice_period"),("Advance (%)","advance_percent"),("Retention (%)","retention_percent"),("Renewal Period (months)","renewal_period"),("Expenses","expenses_treatment")].iter().map(|(label,key)|{
                let value=scalar(&map,key);
                let value=if *key=="renewal_period" && scalar(&map,"renewal_model")=="Fixed term — no renewal" {String::new()}else{value};
                let value=if *key=="contract_value" {value.parse::<rust_decimal::Decimal>().map(|v|money(v,&model.currency)).unwrap_or(value)} else if key.ends_with("date") {date(&value)} else {value};
                (if *key=="contract_value" && scalar(&map,"pricing_model")=="Time & materials" {"Estimated Value".into()}else{label.to_string()},value)
            }).collect::<Vec<_>>();
            html.push_str(&details_table("Agreement Details",&details));
            let detail_width=tax_content_width_pt(output)*0.66;
            let details_height=details.iter().filter(|(_,value)|!value.trim().is_empty()).map(|(_,value)|wrap_table_text(value,detail_width,metrics,8.0,false).len().max(1) as f32*3.7+1.2).sum::<f32>()+20.0;
            // Closing blocks have their own reservation below. Reserving them
            // here as well needlessly moves a short agreement to another page.
            let clause_budget=output.first_usable_height_mm()-document_header_height(model,output,metrics)-identity_height(model,output,metrics)-details_height;
            let (clauses,mut remaining)=agreement_clauses(rows(&map,"clauses"),clause_budget,output.continuation_usable_height_mm()-25.0,output,metrics);html.push_str(&clauses);
            for (title,key,columns,widths) in [
                ("Deliverables","deliverables",vec![("description","Deliverable"),("due","Due"),("owner","Owner"),("narration","Acceptance / Evidence")],vec![40.,18.,16.,26.]),
                ("Service Levels","service_levels",vec![("description","Service"),("target","Target"),("measurement","Measurement"),("narration","Response / Remedy")],vec![36.,20.,24.,20.]),
                ("Fee Schedule","fee_schedule",vec![("milestone","Milestone"),("billing","Billing"),("periods","Units"),("unitFee","Unit Fee"),("fee_total","Total")],vec![32.,26.,10.,16.,16.]),
                ("Schedules & Annexures","annexures",vec![("reference","Reference"),("title","Title"),("version","Version / Date"),("status","Status")],vec![20.,42.,20.,18.]),
            ] {
                // Keep the final commercial schedules with the closing blocks,
                // so signatures do not occupy a page on their own.
                let closing_reserve=if matches!(key,"fee_schedule"|"annexures"){48.0}else{0.0};
                let (table,budget)=schedule_measured(title,rows(&map,key),&columns,&widths,output,metrics,Some(remaining-18.0-closing_reserve));html.push_str(&table);remaining=budget+closing_reserve;
            }
            // Keep closing amount words and signature blocks with content rather
            // than letting the native engine move individual rows or headings.
            if remaining<48.0 {html.push_str("<pagebreak/>");}
            html
        },
        _=> {
            let items=model.lines.iter().map(|line|json!({"description":line.description,"quantity":line.quantity,"unit_price":line.unit_price,"total":line.total})).collect::<Vec<_>>();
            schedule(&model.lines_label,&items,&[("description","Description"),("quantity","Qty"),("unit_price","Rate"),("total","Amount")],&[55.,12.,15.,18.],output,metrics,Some(output.first_usable_height_mm()-160.0-(document_header_height(model,output,metrics)-35.75)-(identity_height(model,output,metrics)-36.0)))
        },
    }
}

fn optional_content(model:&PresentationModel)->String {
    let mut html=String::new();
    let mut details=Vec::new();
    if let Some(fields)=model.builder_fields.as_object() {
        for (key,value) in fields {
            let Some(value)=value.as_str().filter(|v|!v.trim().is_empty()) else {continue};
            if key.starts_with("__flexible_content:") {
                if let Ok(content)=serde_json::from_str::<Value>(value) {
                    if let Some(fields)=content.get("fields").and_then(Value::as_array) { for field in fields.iter().filter_map(Value::as_object) {details.push((scalar(field,"label"),scalar(field,"value")));} }
                    if let Some(sections)=content.get("sections").and_then(Value::as_array) {for item in sections.iter().filter_map(Value::as_object) {html.push_str(&section(&scalar(item,"title"),&scalar(item,"content")));}}
                }
            } else if !key.starts_with("__") {
                if let Some((_,label))=key.split_once("::") {details.push((labelize(&label.replace('-',"_")),value.to_owned()));}
            }
        }
    }
    format!("{}{html}",details_table("Additional Details",&details))
}

pub(super) fn render(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics)->String {
    let commerce=matches!(model.definition_code.as_str(),"quotation"|"proforma_invoice"|"purchase_order");
    let discount=if let Some(value)=model.payload.get("document_discount_amount").and_then(value_scalar_text) {
        value.parse::<rust_decimal::Decimal>().ok().filter(|v|!v.is_zero()).map(|v|money(v,&model.currency)).unwrap_or_default()
    } else if model.adjustments.iter().any(|adjustment|adjustment.label.eq_ignore_ascii_case("discount")) {String::new()} else {total_value(model,"Discount")};
    let items=if commerce {tax_item_tables(model,output,metrics,&total_value(model,"Subtotal"),&total_value(model,"VAT / Tax"),&total_value(model,"Gross Total"),&discount,&total_value(model,"Total"))} else {domain_content(model,output,metrics)};
    let totals=if commerce||matches!(model.definition_code.as_str(),"delivery_note"|"service_agreement") {String::new()} else {details_table(&format!("Amount ({})",model.currency),&[("Total".into(),total_value(model,"Total"))])};
    let subject=section("Subject",&scalar(&model.payload.as_object().cloned().unwrap_or_default(),"subject"));
    let extras=if model.definition_code=="service_agreement" {String::new()} else {details_table("Document Details",&model.extra_fields.iter().filter(|(key,_)| !(*key=="Valid Until" && model.definition_code=="quotation") && *key!="Requested Delivery" && *key!="Subject").cloned().collect::<Vec<_>>())};
    let terms=if model.definition_code=="service_agreement" {section("Terms & Conditions",&scalar(&model.payload.as_object().cloned().unwrap_or_default(),"terms"))}else{section("Terms & Conditions",&model.terms.join("\n"))};
    let notes=section("Additional Notes",&model.notes.join("\n"));
    let words=if model.definition_code=="delivery_note" {String::new()} else {section("Amount In Words",&model.amount_in_words)};
    let acceptance=if model.include_acceptance {format!("<td style=\"width:50%\">{}<br/><span class=\"signature-line\">________________________</span></td>",esc(&model.signature_right))} else {String::new()};
    let signatures=if model.definition_code=="service_agreement" {
        let map=model.payload.as_object().cloned().unwrap_or_default();
        let reps=map.get("representatives").and_then(Value::as_object).cloned().unwrap_or_default();
        let cells=[("Provider",&model.seller.name,"provider"),("Client",&model.buyer.name,"client")].iter().map(|(label,party,prefix)|{
            let lines=[party.to_string(),scalar(&reps,&format!("{prefix}_name")),scalar(&reps,&format!("{prefix}_title")),scalar(&reps,&format!("{prefix}_email"))].into_iter().filter(|value|!value.is_empty()).flat_map(|value|wrap_table_text(&value,tax_content_width_pt(output)*0.48-12.0,metrics,8.0,false)).map(|line|esc(&line)).collect::<Vec<_>>().join("<br/>");
            let signed=date(&scalar(&map,&format!("{prefix}_signature_date")));
            format!("<td style=\"width:50%\"><h3>{label}</h3><div class=\"prose\">{lines}<br/>Date: {}<br/>Signature / Stamp: ____________________</div></td>",if signed.is_empty(){"________________".into()}else{esc(&signed)})
        }).collect::<String>();
        format!("<section class=\"signatures\"><table><colgroup><col style=\"width:50%\"/><col style=\"width:50%\"/></colgroup><tr>{cells}</tr></table></section>")
    } else if matches!(model.definition_code.as_str(),"payment_voucher"|"receipt_voucher") {
        let signatories=model.payload.get("signatories").and_then(Value::as_object).cloned().unwrap_or_default();
        let cells=if model.definition_code=="payment_voucher" {[("Prepared By","prepared_by"),("Approved By","approved_by"),("Received By","received_by")]}else{[("Received By","received_by"),("Prepared By","prepared_by"),("Approved By","approved_by")]}.iter().map(|(label,key)|{
            let name=scalar(&signatories,key);
            let lines=wrap_table_text(&name,tax_content_width_pt(output)*0.30,metrics,8.0,false).iter().map(|line|esc(line)).collect::<Vec<_>>().join("<br/>");
            let heading=label.replace(' ',"&nbsp;");
            format!("<td style=\"width:32%\"><h3>{heading}</h3><div class=\"prose\">{lines}{}Signature: ____________________</div></td>",if lines.is_empty(){""}else{"<br/>"})
        }).collect::<String>();
        format!("<section class=\"signatures\"><table><colgroup><col style=\"width:32%\"/><col style=\"width:32%\"/><col style=\"width:32%\"/></colgroup><tr>{cells}</tr></table></section>")
    } else {format!("<section class=\"signatures\"><table><tr><td style=\"width:50%\">{}<br/><span class=\"signature-line\">________________________</span></td>{acceptance}</tr></table></section>",esc(&model.signature_left))};
    let content_width=output.page_dimensions_mm().0-output.layout_margins().left-output.layout_margins().right;
    let seller_width=content_width*0.66;
    let top=output.first_page_extra_top_mm();
    let header_height=document_header_height(model,output,metrics);
    let identity_height=identity_height(model,output,metrics);
    let notice=section("",&model.notice);
    format!(r#"<!DOCTYPE html><html><head><style>
{page_rule}
body{{font-family:'DocgenSans','DocgenArabic';font-size:8pt;line-height:1.25;margin:0;color:#111}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}td{{vertical-align:top}}h3{{font-family:'DocgenSansBold';font-size:8pt;margin:0 0 1.5mm;page-break-after:avoid;break-after:avoid-page}}
.top{{height:{header_height:.2}mm;margin-top:{top:.2}mm}}.top td{{padding:0}}.issuer{{width:58%}}.doc-title{{width:42%;text-align:right}}.seller-name{{width:{seller_width:.2}mm;white-space:nowrap;letter-spacing:-.8pt;font-family:'DocgenSansBold';font-size:13pt;margin-bottom:1mm;line-height:1.15}}.seller-ar{{width:{seller_width:.2}mm;white-space:nowrap;text-align:left;font-family:'DocgenArabicBold';font-size:11pt;margin-bottom:1mm}}.seller-line{{width:{seller_width:.2}mm;line-height:4mm;overflow-wrap:anywhere}}
.doc-title h1{{position:relative;left:45mm;text-align:right;font-family:'DocgenSansBold';font-size:13pt;margin:0;line-height:1.1;white-space:nowrap}}.ar-title{{position:relative;left:45mm;font-family:'DocgenArabicBold';font-size:11pt;margin-top:1mm}}
.identity{{height:{identity_height:.2}mm}}.identity td{{padding:0}}.party{{padding-right:4mm!important}}.party strong{{font-family:'DocgenSansBold'}}.party div{{line-height:4mm;white-space:nowrap}}
section{{margin-top:3mm;page-break-inside:auto}}.prose{{line-height:3.8mm;overflow-wrap:anywhere}}.details td{{text-align:left;padding:.6mm 1.5mm;border-bottom:.2px solid #ddd;line-height:3.7mm;overflow-wrap:anywhere}}.detail-label{{width:32%;color:#555}}
.schedule th,.tax-table th{{background:#e5e7eb;font-family:'DocgenSansBold';font-size:7pt;text-align:center;padding:1.5mm 1mm;border:.2px solid #333;line-height:3.3mm}}.schedule td,.tax-table td{{padding:1.5mm 1mm;border:.2px solid #333;font-size:7pt;line-height:3.3mm;overflow-wrap:anywhere}}.schedule th:nth-child(2),.tax-table th:nth-child(2){{text-align:left}}.schedule tr,.tax-table tr{{page-break-inside:avoid}}.schedule .summary-row td{{background:#f7f7f7;font-family:'DocgenSansBold'}}thead{{display:table-header-group}}
.tax-table{{margin-top:1.5mm}}.tax-table .line-row td{{height:8.5mm}}.tax-table .line-row.row-even td{{background:#f4f6f8}}.tax-table .summary-row td{{background:#f7f7f7;height:6mm}}.summary-label{{text-align:right}}.right{{text-align:right}}.center{{text-align:center}}.line-desc{{overflow-wrap:anywhere}}.small,.tax-detail{{font-size:5.75pt;line-height:2.85mm;color:#444}}.summary-ar,.ar-label{{font-family:'DocgenArabicBold';font-size:6pt}}.net td{{font-family:'DocgenSansBold'}}
.signatures{{page-break-inside:avoid;margin-top:6mm}}.signatures td{{padding-right:6mm;font-family:'DocgenSansBold'}}.signatures .prose{{white-space:nowrap;font-family:'DocgenSans'}}.signature-line{{font-family:'DocgenSans';line-height:10mm;color:#555;font-size:7pt}}
</style></head><body><table class="top"><tr><td class="issuer">{issuer}</td><td class="doc-title"><h1>{title}</h1><div class="ar-title" dir="rtl">{title_ar}</div></td></tr></table><table class="identity"><colgroup><col style="width:42.33%"/><col style="width:25.39%"/><col style="width:32.28%"/></colgroup><tr><td class="party"><h3>{recipient}</h3>{buyer}</td><td></td><td></td></tr></table>{subject}{extras}{items}{totals}{words}{terms}{notes}{optional}{notice}{signatures}</body></html>"#,
        page_rule=output.css_page_rule(),issuer=tax_seller_html(&model.seller,output,metrics),title=esc(&model.title),title_ar=ar_html(&model.title_ar),recipient=esc(&model.buyer_label),buyer=recipient_html(model,output,metrics),optional=optional_content(model))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn source(kind:&str)->RenderSource {
        let mut source=fixture_invoice_113_source();
        source.definition_code=kind.into();source.document_number=format!("{}-42",kind.to_uppercase());
        source.total_amount="12880".parse().unwrap();
        source.input_payload=json!({"items":[{"description":"Supply and installation of industrial timber panels","quantity":400,"unit_price":"28.00","vat_rate":15,"taxable_amount":"11200.00","tax_amount":"1680.00","net_amount":"12880.00"}],"subject":"Industrial supply package","reference":"PROJECT-42","original_invoice":"INV-42","reason_code":"pricing-adjustment","valid_until":"2026-10-29","requested_delivery":"2026-10-29","terms":"Payment within 30 days. Delivery subject to written acceptance.","notes":"Bank: Example Bank\nIBAN: SA0000000000000000000000"});
        if matches!(kind,"purchase_order"|"payment_voucher") {
            source.buyer_name=None;source.buyer_name_ar=None;source.buyer_vat=None;source.buyer_cr=None;source.buyer_address=None;source.buyer_city=None;source.buyer_postal_code=None;source.buyer_country=None;source.buyer_email=None;source.buyer_phone=None;
            source.seller_name=Some("Industrial Supply Company".into());source.seller_legal_name=Some("Industrial Supply Company".into());source.seller_vat=Some("300000000000003".into());source.seller_address=Some("Supplier Road".into());source.seller_email=Some("supplier@example.com".into());
            source.business_metadata=json!({"party_address":"Tabuk street between street 15 and 16","party_city":"Al Khobar","party_postal_code":"34624","country":"Saudi Arabia","business_email":"issuer@example.com","phone":"0570000000"});
        }
        match kind {
            "delivery_note"=>source.input_payload=json!({"line_items":[{"description":"Industrial timber panels","ordered":400,"previous":100,"delivered":200,"uom":"EA","condition":"Good","traceability":"BATCH-42","remarks":"Delivered to site store"}],"receiving_proof":{"received_by":"Site Manager","designation":"Supervisor","received_date":"2026-10-11","received_time":"14:00"}}),
            "receipt_voucher"|"payment_voucher"=>source.input_payload=json!({"amount":12880,"allocations":[{"reference":"INV-42","documentDate":"2026-10-11","description":"Timber supply invoice","type":"Supplier invoice","account":"Materials","outstanding":12880,"amount":12880}],"payment_instrument":{"method":"bank","bankAccount":"Operating account","transactionReference":"TRX-42","valueDate":"2026-10-11"},"narration":"Settlement of the referenced invoice"}),
            "service_agreement"=>source.input_payload=json!({"agreement_title":"Annual Facilities Maintenance","contract_value":12000,"commencement_date":"2026-10-15","expiry_date":"2027-10-14","pricing_model":"Retainer","billing_cycle":"Monthly","tax_basis":"Exclusive of VAT","service_location":"Al Khobar","clauses":[{"title":"Scope of Services","content":"Maintain the equipment described in the approved schedule.\nProvide monthly inspection reports.","included":true},{"title":"Excluded clause","content":"HIDDEN CONTENT","included":false}],"deliverables":[{"description":"Equipment inspection report","due":"2026-11-15","owner":"Provider","narration":"Monthly"}],"service_levels":[{"description":"Urgent support","target":"4 hours","measurement":"Ticket timestamps"}],"fee_schedule":[{"milestone":"Monthly maintenance","billing":"Monthly","periods":12,"unitFee":1000}],"representatives":{"provider_name":"Ahmed Ali","provider_title":"Operations Manager","client_name":"Omar Hassan","client_title":"Site Manager"}}),
            _=>{},
        }
        if kind=="service_agreement" {source.total_amount="12000".parse().unwrap();}
        source
    }

    #[test] fn purchase_and_payment_keep_issuer_separate_from_supplier() {
        for kind in ["purchase_order","payment_voucher"] {
            let model=build_model(&source(kind),"https://docs.example",&OutputSpec::standard());
            assert_eq!(model.seller.name,"BEAUTY GENERAL CONTRACTING EST");assert_eq!(model.seller.email,"issuer@example.com");assert_eq!(model.seller.address,"Tabuk street between street 15 and 16");
            assert_eq!(model.buyer.name,"Industrial Supply Company");assert_eq!(model.buyer.email,"supplier@example.com");assert_eq!(model.buyer.address,"Supplier Road");
        }
    }
    #[test] fn purchase_order_uses_selected_buyer_without_swapping_supplier() {
        let mut source=source("purchase_order");source.buyer_name=Some("Selected Purchasing Company".into());source.buyer_vat=Some("300123456700003".into());source.buyer_address=Some("Buyer headquarters".into());source.buyer_email=Some("buyer@example.com".into());
        let model=build_model(&source,"https://docs.example",&OutputSpec::standard());
        assert_eq!(model.seller.name,"Selected Purchasing Company");assert_eq!(model.seller.address,"Buyer headquarters");assert_eq!(model.seller.email,"buyer@example.com");assert_eq!(model.seller.vat,"300123456700003");assert_eq!(model.buyer.name,"Industrial Supply Company");
        source.definition_code="payment_voucher".into();let model=build_model(&source,"https://docs.example",&OutputSpec::standard());assert_eq!(model.seller.name,"Selected Purchasing Company");assert_eq!(model.buyer.name,"Industrial Supply Company");
    }
    #[test] fn business_pdf_subject_has_its_own_block_and_no_automatic_notice() {
        for kind in ["quotation","purchase_order","proforma_invoice"] {
            let spec=OutputSpec::standard();let model=build_model(&source(kind),"https://docs.example",&spec);let html=render(&model,&spec,&TaxTextMetrics::fallback());
            assert_eq!(html.matches("Industrial supply package").count(),1);assert!(html.contains("<h3>Subject</h3><div class=\"prose\">Industrial supply package"));assert!(model.notice.is_empty());assert!(!html.contains("becomes binding"));assert!(html.contains("Payment within 30 days"));assert!(html.contains(&model.signature_left));
        }
    }
    #[test] fn long_business_document_numbers_wrap_inside_metadata_values() {
        let mut model=build_model(&source("purchase_order"),"https://docs.example",&OutputSpec::standard());
        model.number="PURCHASE-ORDER-2026-00123456789".into();
        let html=metadata_html(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback());
        assert!(html.contains("class=\"value\""));assert!(html.contains("<br/>"));
        assert!(html.replace("<br/>","").contains(&model.number));
    }
    #[test] fn non_tax_documents_do_not_get_tax_or_verification_qr() {
        for kind in ["quotation","proforma_invoice","purchase_order","delivery_note","receipt_voucher","payment_voucher","service_agreement"] {
            let model=build_model(&source(kind),"https://docs.example",&OutputSpec::standard());
            assert!(tax_qr_payload(&model).is_none());assert!(tax_footer_evidence_html(&model).is_empty());
            let html=render(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback());
            assert!(!html.contains("verification.png"));assert!(!html.contains("zatca.png"));assert!(!html.contains("Document verification"));
        }
    }
    #[test] fn every_family_preserves_domain_details_without_fake_prices() {
        for (kind,required) in [("quotation","12880.00"),("purchase_order","Industrial Supply Company"),("receipt_voucher","TRX-42"),("payment_voucher","INV-42"),("delivery_note","BATCH-42"),("service_agreement","Equipment inspection report")] {
            let model=build_model(&source(kind),"https://docs.example",&OutputSpec::standard());
            let html=render(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback());assert!(html.contains(required),"{kind}: {required}");
            if kind=="delivery_note" {assert!(html.contains("100"));assert!(html.contains("200"));assert!(!html.contains("Amount In Words"));assert!(!html.contains("Net Amount"));}
            if kind=="service_agreement" {assert!(html.contains("Scope of Services"));assert!(html.contains("Monthly maintenance"));assert!(html.contains("Urgent support"));assert!(!html.contains("HIDDEN CONTENT"));}
        }
    }
    #[test] fn metadata_uses_family_dates_and_omits_empty_values() {
        let mut model=build_model(&source("quotation"),"https://docs.example",&OutputSpec::standard());
        let html=metadata_html(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback());assert!(html.contains("Quotation #"));assert!(html.contains("Valid Until"));assert!(html.contains("29-Oct-2026"));assert!(!html.contains("Due Date"));
        model.payload=json!({});assert!(!metadata_html(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback()).contains("Valid Until"));
    }
    #[test] fn business_schedules_choose_columns_and_preserve_contract_terms() {
        let output=OutputSpec::standard();let metrics=TaxTextMetrics::fallback();
        let mut s=source("delivery_note");s.input_payload["line_items"]=json!([{"description":"Site materials","delivered":2,"uom":"M²"}]);s.input_payload["delivery_details"]=json!({"to":"Riyadh project site","order_reference":"PO-88"});
        let html=render(&build_model(&s,"https://docs.example",&output),&output,&metrics);assert!(html.contains("Riyadh project site"));assert!(html.contains("PO-88"));assert!(!html.contains(">Ordered</th>"));assert!(!html.contains("Net Amount"));
        let mut s=source("payment_voucher");s.input_payload["allocations"]=json!([{"type":"Expense","reference":"Vehicle fuel","account":"Transport","amount":100,"outstanding":0}]);
        let html=render(&build_model(&s,"https://docs.example",&output),&output,&metrics);assert!(html.contains("Vehicle fuel"));assert!(!html.contains(">Balance</th>"));assert!(html.contains("Received&nbsp;By"));assert!(html.contains("summary-row net"));
        let mut s=source("service_agreement");s.input_payload["payment_terms"]=json!("Payment within 30 days of invoice");s.input_payload["annexures"]=json!([{"reference":"A-1","title":"Equipment register","version":"1","status":"Attached"}]);
        let html=render(&build_model(&s,"https://docs.example",&output),&output,&metrics);assert!(html.contains("Payment within 30 days of invoice"));assert!(html.contains("Equipment register"));assert!(html.contains("Signature / Stamp"));assert!(!html.contains("Authorized Representatives"));
    }
    #[test] fn agreement_clauses_keep_headings_and_all_text_on_measured_pages() {
        let clauses=json!([{"title":"Scope","content":(0..1600).map(|i|format!("Term{i:04}")).collect::<Vec<_>>().join(" ")}]);
        let (html,_)=agreement_clauses(clauses.as_array().unwrap(),8.0,200.0,&OutputSpec::standard(),&TaxTextMetrics::fallback());
        assert!(html.starts_with("<pagebreak/>"));assert!(html.contains("Scope (continued)"));
        for i in 0..1600 {assert_eq!(html.matches(&format!("Term{i:04}")).count(),1);}
        assert!(!html.contains("</h3></section>"));
    }
    #[test] fn optional_and_custom_content_is_escaped_and_retained() {
        let mut model=build_model(&source("quotation"),"https://docs.example",&OutputSpec::standard());
        model.builder_fields=json!({"quotation-details::project-job-reference":"SITE-42","__optional_details":"[\"project\"]","__flexible_content:test":json!({"fields":[{"label":"Contact","value":"A&B"}],"sections":[{"title":"Instructions","content":"<p>Safe delivery</p><script>unsafe</script>"}]}).to_string()});
        let html=optional_content(&model);assert!(html.contains("SITE-42"));assert!(html.contains("A&amp;B"));assert!(html.contains("Safe delivery"));assert!(!html.contains("<script>"));assert!(!html.contains("optional_details"));
    }
    #[test] fn measured_schedules_repeat_headers_and_keep_every_row_once() {
        let mut source=source("delivery_note");let seed=source.input_payload["line_items"][0].clone();
        source.input_payload["line_items"]=Value::Array((0..48).map(|index|{let mut row=seed.clone();row["description"]=json!(format!("Unique item {index:02}"));row}).collect());
        let output=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&output);
        let html=render(&model,&output,&TaxTextMetrics::fallback());
        assert!(html.contains("<pagebreak/>"));assert!(html.contains("Delivered Items (continued)"));
        assert_eq!(html.matches("BATCH-42").count(),48);
        for index in 0..48 {assert_eq!(html.matches(&format!("Unique item {index:02}")).count(),1);}
        let heights=vec![13.0;48];let chunks=schedule_chunks(&heights,100.0,190.0);
        assert_eq!(chunks.iter().map(|(_,count)|count).sum::<usize>(),48);
        for (index,(offset,count)) in chunks.iter().enumerate() {assert!(heights[*offset..*offset+*count].iter().sum::<f32>()<=if index==0{100.0}else{190.0});}
    }
    #[test] fn disabled_optional_fields_and_acceptance_stay_out_of_output() {
        let mut source=source("quotation");
        source.ui_state=json!({"includeAcceptance":false,"builder_fields":{"quotation-details::project":"Visible project","quotation-details::dispatch-notes":"Hidden historical notes"},"builder_output_fields":["quotation-details::project"]});
        let output=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&output);
        let html=render(&model,&output,&TaxTextMetrics::fallback());
        assert!(html.contains("Visible project"));assert!(!html.contains("Hidden historical notes"));assert!(!html.contains(&model.signature_right));
    }
    #[test] fn long_recipient_details_reserve_space_before_tables() {
        let spec=OutputSpec::standard();let metrics=TaxTextMetrics::fallback();let mut model=build_model(&source("quotation"),"https://docs.example",&spec);
        let baseline=identity_height(&model,&spec,&metrics);model.buyer.address="Warehouse and receiving entrance industrial area ".repeat(12);
        assert!(identity_height(&model,&spec,&metrics)>baseline);let html=render(&model,&spec,&metrics);assert!(html.contains("receiving entrance"));
    }
    #[test] fn populated_select_labels_are_printed_without_losing_editor_codes() {
        let mut source=source("quotation");source.ui_state=json!({"builder_fields":{"terms-notes::payment-terms":"net-30"},"builder_output_labels":{"terms-notes::payment-terms":"Net 30 days"}});
        let model=build_model(&source,"https://docs.example",&OutputSpec::standard());let html=optional_content(&model);assert!(html.contains("Net 30 days"));assert!(!html.contains("net-30"));
    }
    #[test] fn vouchers_retain_project_accounting_and_omit_on_account_allocations() {
        let mut source=source("payment_voucher");source.input_payload["allocations"][0]["project"]=json!("Project-77");source.input_payload["allocations"][0]["costCenter"]=json!("Warehouse");
        let spec=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&spec);let html=render(&model,&spec,&TaxTextMetrics::fallback());assert!(html.contains("Project-77"));assert!(html.contains("Warehouse"));
        source.definition_code="receipt_voucher".into();source.input_payload["allocation_mode"]=json!("on-account");let model=build_model(&source,"https://docs.example",&spec);let html=render(&model,&spec,&TaxTextMetrics::fallback());assert!(html.contains("Received on account"));assert!(!html.contains("Receipt Allocations"));
    }
    #[test]
    #[ignore = "manual visual voucher identity PDF fixtures"]
    fn render_voucher_identity_fixtures() {
        let directory=std::env::var("DOCGEN_STRUCTURED_FIXTURE_DIR").unwrap();
        let asset_path=std::env::var("DOCGEN_LETTERHEAD_FIXTURE").unwrap();
        let font=std::fs::read(std::env::var("RUST_RENDERER_FONT_REGULAR").unwrap()).unwrap();
        let bold=std::fs::read(std::env::var("RUST_RENDERER_FONT_BOLD").unwrap()).unwrap();
        let asset_spec=letterhead::LetterheadAssetSpec {profile_id:Uuid::nil(),version_id:Uuid::nil(),render_file:asset_path.clone(),source_mime_type:"application/pdf".into(),checksum:String::new(),page_mode:"first_continuation".into(),page_count:2,first_page_index:1,continuation_page_index:Some(2),calibration_revision:1};
        let asset=LoadedLetterhead {spec:asset_spec.clone(),bytes:std::fs::read(asset_path).unwrap()};
        for kind in ["receipt_voucher","payment_voucher"] {
            let mut s=source(kind);s.business_name="User X Workspace".into();s.business_legal_name.clear();
            if kind=="receipt_voucher" {s.seller_name=Some("Cedar Facilities Company".into());s.seller_legal_name=Some("Cedar Facilities Company".into());s.seller_address=Some("King Fahd Road".into());s.seller_city=Some("Riyadh".into());s.seller_phone=Some("0112345678".into());}
            else {s.buyer_name=Some("Cedar Facilities Company".into());s.buyer_address=Some("King Fahd Road".into());s.buyer_city=Some("Riyadh".into());s.buyer_phone=Some("0112345678".into());}
            s.total_amount=rust_decimal::Decimal::from(1111);
            s.input_payload["amount"]=json!(1111);
            s.input_payload["allocations"]=json!([{"reference":"INV-2026-113","type":"Supplier invoice","outstanding":1111,"amount":9999}]);
            s.input_payload["allocations"][0][if kind=="receipt_voucher" {"allocated"} else {"payment"}]=json!(1111);
            s.input_payload["signatories"]=json!({"received_by":"Ahmed Ali","prepared_by":"Omar Hassan","approved_by":"Khalid Saleh"});
            s.normalized_payload=json!({"amount":9999,"allocations":[{"reference":"STALE-REFERENCE","amount":9999}]});
            readiness::validate(&s, false).unwrap();
            for paper in ["standard","blank","uploaded"] {
                let mut spec=OutputSpec::standard();if paper!="standard" {spec.use_blank_letterhead();}
                if paper=="uploaded" {spec.letterhead_selection="explicit".into();spec.letterhead=Some(asset_spec.clone());}
                let model=build_model(&s,"https://docs.example",&spec);
                let pdf=render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,if paper=="uploaded"{Some(&asset)}else{None}).unwrap();
                std::fs::write(format!("{directory}/{kind}-{paper}-identity.pdf"),pdf).unwrap();
            }
        }
    }
    #[test]
    fn current_voucher_identity_allocations_and_signatories_reach_output() {
        let spec=OutputSpec::standard();
        for kind in ["receipt_voucher","payment_voucher"] {
            let mut s=source(kind);
            s.input_payload["allocations"]=json!([{"reference":"CURRENT-42","amount":9999,"outstanding":12880}]);
            s.input_payload["allocations"][0][if kind=="receipt_voucher" {"allocated"} else {"payment"}]=json!(12880);
            s.input_payload["signatories"]=json!({"received_by":"Ahmed <Ali>","prepared_by":"Omar Hassan"});
            s.normalized_payload=json!({"amount":9999,"allocations":[{"reference":"STALE-42","amount":9999}]});
            let html=render(&build_model(&s,"https://docs.example",&spec),&spec,&TaxTextMetrics::fallback());
            assert!(html.contains("CURRENT-42"));assert!(!html.contains("STALE-42"));assert!(!html.contains("9999.00"));
            assert!(html.contains("Ahmed &lt;Ali&gt;"));assert!(html.contains("Omar Hassan"));assert!(!html.contains(">Date</th>"));assert!(!html.contains(">Description</th>"));
        }
        let mut s=source("receipt_voucher");s.seller_name=Some("Selected Receiver".into());s.seller_legal_name=None;s.seller_vat=None;s.seller_cr=None;
        let model=build_model(&s,"https://docs.example",&spec);assert_eq!(model.seller.name,"Selected Receiver");assert!(model.seller.vat.is_empty());assert!(model.seller.cr.is_empty());
    }
    #[test]
    #[ignore = "manual visual operational letterhead PDF fixtures"]
    fn render_operational_letterhead_fixtures() {
        let directory=std::env::var("DOCGEN_STRUCTURED_FIXTURE_DIR").expect("DOCGEN_STRUCTURED_FIXTURE_DIR");
        let asset_path=std::env::var("DOCGEN_LETTERHEAD_FIXTURE").expect("DOCGEN_LETTERHEAD_FIXTURE");
        let font=std::fs::read(std::env::var("RUST_RENDERER_FONT_REGULAR").unwrap()).unwrap();
        let bold=std::fs::read(std::env::var("RUST_RENDERER_FONT_BOLD").unwrap()).unwrap();
        let asset_spec=letterhead::LetterheadAssetSpec {
            profile_id:Uuid::nil(),version_id:Uuid::nil(),render_file:asset_path.clone(),
            source_mime_type:"application/pdf".into(),checksum:String::new(),
            page_mode:"first_continuation".into(),page_count:2,first_page_index:1,
            continuation_page_index:Some(2),calibration_revision:1,
        };
        let asset=LoadedLetterhead {spec:asset_spec.clone(),bytes:std::fs::read(asset_path).unwrap()};
        for (kind,key,label) in [("delivery_note","line_items","description"),("payment_voucher","allocations","reference"),("receipt_voucher","allocations","reference"),("service_agreement","deliverables","description")] {
            for long in [false,true] {
                let mut source=source(kind);
                if long {
                    source.public_attachment_count=1;
                    let seed=source.input_payload[key][0].clone();
                    source.input_payload[key]=Value::Array((0..36).map(|index|{
                        let mut row=seed.clone();row[label]=json!(format!("Record {:02} - {}",index+1,if kind.ends_with("voucher"){"INV-REFERENCE"}else{"Industrial materials and services"}));row
                    }).collect());
                    if kind.ends_with("voucher") {source.total_amount="463680".parse().unwrap();source.input_payload["amount"]=json!(463680);}
                }
                for paper in ["standard","blank","uploaded"] {
                    let mut spec=OutputSpec::standard();
                    if paper!="standard" {spec.use_blank_letterhead();}
                    if paper=="uploaded" {spec.letterhead_selection="explicit".into();spec.letterhead=Some(asset_spec.clone());}
                    spec.validate_for_document(kind).unwrap();
                    let model=build_model(&source,"https://docs.example",&spec);
                    let pdf=render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,if paper=="uploaded"{Some(&asset)}else{None}).unwrap();
                    let document=lopdf::Document::load_mem(&pdf).unwrap();
                    if long {assert!(document.get_pages().len()>1,"{kind}/{paper} lost continuation content");}
                    std::fs::write(format!("{directory}/{kind}-{paper}-{}.pdf",if long{"long"}else{"short"}),pdf).unwrap();
                }
            }
        }
    }
    #[test]
    #[ignore = "manual visual structured PDF fixtures"]
    fn render_structured_document_fixtures() {
        let directory=std::env::var("DOCGEN_STRUCTURED_FIXTURE_DIR").expect("DOCGEN_STRUCTURED_FIXTURE_DIR");
        let font=std::fs::read(std::env::var("RUST_RENDERER_FONT_REGULAR").unwrap()).unwrap();
        let bold=std::fs::read(std::env::var("RUST_RENDERER_FONT_BOLD").unwrap()).unwrap();
        if std::env::var("DOCGEN_STRUCTURED_STRESS").as_deref()==Ok("1") {
            for (kind,key,label) in [("delivery_note","line_items","description"),("receipt_voucher","allocations","reference"),("service_agreement","clauses","title")] {
                let mut source=source(kind);let seed=source.input_payload[key][0].clone();
                source.input_payload[key]=Value::Array((0..48).map(|index|{
                    let mut row=seed.clone();row[label]=json!(format!("Record {:02} - {}",index+1,if kind=="receipt_voucher" {"INV-REFERENCE"} else {"Detailed description of the work and material requirements for the customer"}));row
                }).collect());
                if kind=="receipt_voucher" {source.total_amount="618240".parse().unwrap();source.input_payload["amount"]=json!(618240);}
                let spec=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&spec);
                std::fs::write(format!("{directory}/{kind}-long.pdf"),render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,None).unwrap()).unwrap();
            }
            return;
        }
        for kind in ["vat_invoice","quotation","proforma_invoice","purchase_order","delivery_note","receipt_voucher","payment_voucher","service_agreement","credit_note","debit_note"] {
            let mut source=source(kind);
            if kind=="purchase_order" {
                source.buyer_name=Some("Selected Purchasing Company".to_owned());
                source.buyer_vat=Some("300000000000003".to_owned());
                source.buyer_address=Some("Purchasing office, Industrial Road".to_owned());
                source.buyer_city=Some("Riyadh".to_owned());
                source.buyer_country=Some("Saudi Arabia".to_owned());
                source.buyer_email=Some("purchasing@example.test".to_owned());
            }
            let spec=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&spec);
            let pdf=render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,None).unwrap();
            std::fs::write(format!("{directory}/{kind}.pdf"),pdf).unwrap();
        }
        for (name,kind) in [("delivery-note-adhoc","delivery_note"),("receipt-on-account","receipt_voucher"),("payment-expense","payment_voucher"),("agreement-commercial","service_agreement")] {
            let mut s=source(kind);
            match kind {
                "delivery_note"=>{s.input_payload["line_items"]=json!([{"description":"Replacement materials for site maintenance","delivered":1.25,"uom":"M²"}]);s.input_payload["delivery_details"]=json!({"to":"Riyadh Industrial Estate, Warehouse 4","from":"Al Khobar warehouse","dispatch_reference":"DIS-42","carrier":"Company vehicle","driver":"Ahmed Ali","vehicle":"ABC 1234","package_count":"2","dispatch_notes":"Deliver to the site store between 08:00 and 12:00.","receiving_notes":"One panel requires inspection before installation."});s.input_payload["receiving_proof"]=json!({});},
                "receipt_voucher"=>{s.input_payload["allocation_mode"]=json!("on-account");s.input_payload["on_account"]=json!({"control_account":"Customer advances","reference":"PROJECT-42"});s.input_payload["payment_instrument"]=json!({"method":"cash","cashAccount":"Office cash","cashDesk":"Main office"});s.input_payload["narration"]=json!("Advance received against the maintenance project.");},
                "payment_voucher"=>{s.input_payload["allocations"]=json!([{"type":"Expense","reference":"Vehicle fuel and maintenance","account":"Transport expenses","project":"PROJECT-42","costCenter":"Operations","amount":12880,"outstanding":0}]);s.input_payload["payment_instrument"]=json!({"method":"cheque","chequeNumber":"CHQ-42","chequeDate":"2026-10-11","issuingBank":"Example Bank","depositAccount":"Operating account"});s.input_payload["narration"]=json!("Approved transport expenses for the project.");},
                _=>{s.input_payload["payment_terms"]=json!("Net 30 days from a valid invoice");s.input_payload["advance_percent"]=json!(20);s.input_payload["retention_percent"]=json!(5);s.input_payload["expenses_treatment"]=json!("Pre-approved expenses at cost");s.input_payload["renewal_model"]=json!("Fixed term — no renewal");s.input_payload["notice_period"]=json!(30);s.input_payload["governing_law"]=json!("Kingdom of Saudi Arabia");s.input_payload["dispute_forum"]=json!("Competent courts in Riyadh");s.input_payload["representatives"]=json!({"provider_name":"Ahmed Ali","provider_title":"General Manager","provider_email":"provider@example.test","client_name":"Omar Hassan","client_title":"Operations Director","client_email":"client@example.test"});s.input_payload["clauses"]=json!([{"title":"Scope of Services","content":"Maintain the equipment listed in Schedule A-1. Provide monthly inspections and written reports within five working days of each inspection."},{"title":"Fees & Billing","content":"The annual service fee is SAR 12,000 exclusive of VAT, invoiced monthly at SAR 1,000. The Client pays each valid invoice within 30 days."},{"title":"Term & Termination","content":"Services commence on 15 October 2026 and expire on 14 October 2027. Either party may terminate for a material breach remaining unremedied 30 days after written notice."}]);s.input_payload["annexures"]=json!([{"reference":"A-1","title":"Equipment register and service scope","version":"1","status":"To be supplied"}]);},
            }
            let spec=OutputSpec::standard();let model=build_model(&s,"https://docs.example",&spec);
            std::fs::write(format!("{directory}/{name}.pdf"),render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,None).unwrap()).unwrap();
        }
        for (name,long_description,long_header) in [("quotation-wrapped",true,false),("quotation-tall-seller",false,true),("quotation-extreme-description",true,true)] {
            let mut source=source("quotation");
            if long_description { source.input_payload["items"][0]["description"]=json!((0..if long_header{1800}else{180}).map(|index|format!("Detail{index:04}")).collect::<Vec<_>>().join(" ")); }
            if long_header {source.seller_address=Some("Office and warehouse entrance industrial area and service road ".repeat(8));}
            let spec=OutputSpec::standard();let model=build_model(&source,"https://docs.example",&spec);
            std::fs::write(format!("{directory}/{name}.pdf"),render_pdf(&model,font.clone(),bold.clone(),font.clone(),bold.clone(),&spec,None).unwrap()).unwrap();
        }
        let mut source=source("quotation");let seed=source.input_payload["items"][0].clone();
        source.input_payload["items"]=Value::Array((0..36).map(|index|{let mut row=seed.clone();row["description"]=json!(format!("Timber supply package line {}",index+1));row}).collect());
        let mut spec=OutputSpec::standard();spec.use_blank_letterhead();
        let model=build_model(&source,"https://docs.example",&spec);
        std::fs::write(format!("{directory}/quotation-long-blank.pdf"),render_pdf(&model,font.clone(),bold.clone(),font,bold,&spec,None).unwrap()).unwrap();
    }
}
