use serde_json::Value;

/// A network response is evidence of acceptance only when the gateway's
/// validation result and the disposition for the requested action agree.
#[derive(Debug, PartialEq, Eq)]
pub enum GatewayOutcome {
    Accepted,
    Rejected,
    Unconfirmed,
}

pub fn gateway_outcome(payload: &Value, action: &str) -> GatewayOutcome {
    let Some(validation) = payload.get("validationResults").and_then(Value::as_object) else {
        return GatewayOutcome::Unconfirmed;
    };
    for key in ["errorMessages", "errors"] {
        match validation.get(key) {
            Some(Value::Array(errors)) if !errors.is_empty() => return GatewayOutcome::Rejected,
            Some(Value::Array(_)) | Some(Value::Null) | None => {},
            _ => return GatewayOutcome::Unconfirmed,
        }
    }
    let validation_status = validation.get("status").and_then(Value::as_str).unwrap_or("");
    match validation_status.to_ascii_uppercase().as_str() {
        "ERROR" | "FAIL" | "FAILED" => return GatewayOutcome::Rejected,
        "PASS" | "PASSED" | "WARNING" => {},
        _ => return GatewayOutcome::Unconfirmed,
    }
    let (field, expected) = match action {
        "clearance" => ("clearanceStatus", "CLEARED"),
        "reporting" => ("reportingStatus", "REPORTED"),
        // Compliance checks return validation evidence, not a production
        // clearance/reporting acknowledgement.
        "compliance" => return GatewayOutcome::Accepted,
        _ => return GatewayOutcome::Unconfirmed,
    };
    match payload.get(field).and_then(Value::as_str).unwrap_or("").to_ascii_uppercase().as_str() {
        value if value == expected => GatewayOutcome::Accepted,
        "NOT_CLEARED" | "NOT_REPORTED" | "REJECTED" | "FAILED" | "ERROR" => GatewayOutcome::Rejected,
        _ => GatewayOutcome::Unconfirmed,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn acceptance_requires_validation_and_matching_action() {
        for (action, field, disposition) in [("clearance", "clearanceStatus", "CLEARED"), ("reporting", "reportingStatus", "REPORTED")] {
            let mut body = json!({"validationResults":{"status":"PASS", "errorMessages":[]}, field:disposition});
            assert_eq!(gateway_outcome(&body, action), GatewayOutcome::Accepted);
            body["validationResults"]["status"] = json!("WARNING");
            assert_eq!(gateway_outcome(&body, action), GatewayOutcome::Accepted);
            body["validationResults"]["errorMessages"] = json!([{"severity":"INFO", "code":"BR-KSA-1"}]);
            assert_eq!(gateway_outcome(&body, action), GatewayOutcome::Rejected);
        }
        for body in [json!({}), json!({"raw_text":"<html>OK</html>"}), json!({"reportingStatus":"REPORTED"}),
            json!({"validationResults":{"status":"PASS"}, "reportingStatus":"PENDING"}),
            json!({"validationResults":{"status":"PASS"}, "clearanceStatus":"CLEARED"}),
            json!({"validationResults":{"status":"UNKNOWN"}, "reportingStatus":"REPORTED"}),
            json!({"validationResults":{"status":"PASS", "errorMessages":{}}, "reportingStatus":"REPORTED"})] {
            assert_eq!(gateway_outcome(&body, "reporting"), GatewayOutcome::Unconfirmed, "{body}");
        }
        assert_eq!(gateway_outcome(&json!({"validationResults":{"status":"ERROR"}}), "compliance"), GatewayOutcome::Rejected);
        assert_eq!(gateway_outcome(&json!({}), "compliance"), GatewayOutcome::Unconfirmed);
    }
}
