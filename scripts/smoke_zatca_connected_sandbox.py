#!/usr/bin/env python3
"""Exercise ZATCA's integration sandbox or FATOORA simulation portal.

Requires an environment-specific OTP. Never prints or persists CSIDs or secrets.
This is a gateway smoke test, not a substitute for tenant UI/worker testing.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid
import zipfile

from lxml import etree
import requests

from install_zatca_sdk import DESTINATION, JAR, SDK_NAME


BASE = "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal"
SAMPLE_VAT = "399999999900003"
SAMPLES = (
    ("standard invoice", "Standard/Invoice/Standard_Invoice.xml"),
    ("standard credit", "Standard/Credit/Standard_Credit_Note.xml"),
    ("standard debit", "Standard/Debit/Standard_Debit_Note.xml"),
    ("simplified invoice", "Simplified/Invoice/Simplified_Invoice.xml"),
    ("simplified credit", "Simplified/Credit/Simplified_Credit_Note.xml"),
    ("simplified debit", "Simplified/Debit/Simplified_Debit_Note.xml"),
)


def post(path: str, body: dict[str, str], *, base: str, auth: tuple[str, str] | None = None,
         otp: str = "", clearance_status: str = "") -> dict:
    headers = {"Accept": "application/json", "Accept-Version": "V2", "Content-Type": "application/json"}
    if otp:
        headers["OTP"] = otp
    if clearance_status:
        headers["Clearance-Status"] = clearance_status
    response = requests.post(base + path, json=body, headers=headers, auth=auth, timeout=(10, 40), allow_redirects=False)
    try:
        data = response.json()
    except ValueError:
        data = {"non_json_response": response.text[:500]}
    print(f"{path}: HTTP {response.status_code}, content-type={response.headers.get('Content-Type', '')}, server={response.headers.get('Server', '')}")
    if not 200 <= response.status_code < 300:
        safe = {key: data.get(key) for key in ("code", "message", "errors", "warnings", "status", "non_json_response") if key in data}
        raise RuntimeError(f"sandbox rejected request: {json.dumps(safe)[:1200]}")
    return data


def require_accepted(data: dict, *, action: str, status_field: str = "") -> None:
    validation = data.get("validationResults") or data.get("validation_results")
    if not isinstance(validation, dict):
        raise RuntimeError(f"{action}: ZATCA did not return validationResults")
    for key in ("errorMessages", "errors"):
        errors = validation.get(key)
        if errors is not None and (not isinstance(errors, list) or errors):
            raise RuntimeError(f"{action}: ZATCA returned invalid or nonempty {key}: {json.dumps(errors)[:1200]}")
    status = str(validation.get("status") or "").upper()
    if status not in {"PASS", "PASSED", "WARNING"}:
        raise RuntimeError(f"{action}: unexpected ZATCA validation status {status!r}")
    if status_field:
        disposition = str(data.get(status_field) or "").upper().replace(" ", "_")
        expected = {"clearanceStatus":"CLEARED", "reportingStatus":"REPORTED"}[status_field]
        if disposition != expected:
            raise RuntimeError(f"{action}: unexpected ZATCA disposition {disposition!r}")
    print(f"{action}: validation={status}" + (f", disposition={disposition}" if status_field else ""))


def signed_values(xml: bytes) -> tuple[str, str]:
    root = etree.fromstring(xml)
    uuid_values = root.xpath("//*[local-name()='Invoice']/*[local-name()='UUID']/text()")
    digest = root.xpath("//*[local-name()='Reference' and @Id='invoiceSignedData']/*[local-name()='DigestValue']/text()")
    if not uuid_values or not digest:
        raise RuntimeError("SDK signed invoice lacks UUID or invoiceSignedData digest")
    return uuid_values[0], digest[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("sandbox", "simulation"), default="sandbox")
    parser.add_argument("--sdk-only", action="store_true", help="Generate the environment-specific CSR locally without contacting ZATCA")
    args = parser.parse_args()
    simulation = args.environment == "simulation"
    otp_name = "ZATCA_SIMULATION_TEST_OTP" if simulation else "ZATCA_SANDBOX_TEST_OTP"
    otp = os.getenv(otp_name, "").strip()
    if not otp and not args.sdk_only:
        raise SystemExit(f"Set {otp_name} to a current {args.environment} portal OTP")
    vat = os.getenv("ZATCA_SIMULATION_VAT", "").strip() if simulation else SAMPLE_VAT
    if simulation and (len(vat) != 15 or not vat.isdigit() or not vat.startswith("3") or not vat.endswith("3")):
        raise SystemExit("Set ZATCA_SIMULATION_VAT to the taxpayer's 15-digit Saudi VAT number")
    organization = os.getenv("ZATCA_SIMULATION_ORGANIZATION", "").strip() if simulation else "Sandbox Test Organization"
    if not organization:
        raise SystemExit("Set ZATCA_SIMULATION_ORGANIZATION to the taxpayer's legal name")
    base = "https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation" if simulation else BASE
    archive = Path(os.getenv("ZATCA_SDK_ARCHIVE", "temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip"))
    java = os.getenv("ZATCA_SDK_JAVA", "java")
    sdk = DESTINATION.resolve()
    version = json.loads((sdk / "Apps/global.json").read_text(encoding="utf-8"))["version"]

    with tempfile.TemporaryDirectory(prefix="zatca-connected-sandbox-") as folder:
        work = Path(folder)
        config = json.loads((sdk / "Configuration/config.json").read_text(encoding="utf-8"))
        config.update({
            "xsdPath": str(sdk / "Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd"),
            "enSchematron": str(sdk / "Data/Rules/Schematrons/CEN-EN16931-UBL.xsl"),
            "zatcaSchematron": str(sdk / "Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl"),
            "certPath": str(work / "cert.txt"), "privateKeyPath": str(work / "key.txt"),
            "pihPath": str(work / "pih.txt"), "inputPath": str(work), "usagePathFile": str(work / "usage.txt"),
        })
        (work / "usage.txt").write_text("0", encoding="utf-8")
        (work / "pih.txt").write_text("", encoding="utf-8")
        config_path = work / "config.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        env = dict(os.environ, FATOORA_HOME=str(sdk / "Apps"), SDK_CONFIG=str(config_path))

        def sdk_run(label: str, *flags: str) -> None:
            cmd = [java, "-Dfile.encoding=UTF-8", "-jar", str(sdk / JAR), "--globalVersion", version, *flags]
            result = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=120)
            output = (result.stdout + "\n" + result.stderr).upper()
            validating = "-validate" in flags
            failed = result.returncode != 0 or "EXCEPTION" in output or (
                ("GLOBAL VALIDATION RESULT = PASSED" not in output) if validating else "[ERROR]" in output
            )
            print(f"SDK {label}: {'passed' if not failed else 'failed'}")
            if failed:
                raise RuntimeError(f"SDK {label} failed; inspect local SDK inputs and validation logs")

        props = work / "csr.properties"
        props.write_text("\n".join((
            f"csr.common.name={'SIM' if simulation else 'TST'}-{vat[:10]}-{vat}",
            f"csr.serial.number=1-Crescentsphere|2-{args.environment}|3-{uuid.uuid4()}",
            f"csr.organization.identifier={vat}", "csr.organization.unit.name=Test Branch",
            f"csr.organization.name={organization}", "csr.country.name=SA",
            "csr.invoice.type=1100", "csr.location.address=Riyadh",
            "csr.industry.business.category=Technology", "",
        )), encoding="utf-8")
        key = work / "generated-key.pem"
        csr = work / "generated.csr"
        sdk_run("CSR", "-csr", "-csrConfig", str(props), "-privateKey", str(key),
                "-generatedCsr", str(csr), "-pem", "-sim" if simulation else "-nonprod")
        csr_body = "".join(line.strip() for line in csr.read_text().splitlines() if "-----" not in line)
        if args.sdk_only:
            print(f"{args.environment.title()} SDK CSR passed; no OTP or gateway request was used")
            return 0
        credential = post("/compliance", {"csr": csr_body}, base=base, otp=otp)
        token, secret = credential.get("binarySecurityToken"), credential.get("secret")
        if not token or not secret:
            raise RuntimeError("sandbox onboarding response has no Compliance CSID and secret")
        (work / "cert.txt").write_text(token, encoding="utf-8")
        (work / "key.txt").write_text("".join(line.strip() for line in key.read_text().splitlines() if "-----" not in line), encoding="utf-8")
        print(f"{args.environment.title()} Compliance CSID received")

        lifecycle_samples: dict[str, dict[str, str]] = {}
        with zipfile.ZipFile(archive) as bundle:
            for label, relative in SAMPLES:
                sample = bundle.read(f"{SDK_NAME}/Data/Samples/{relative}").decode("utf-8")
                if simulation:
                    sample = sample.replace(SAMPLE_VAT, vat)
                # Use a fresh test identity and timestamp; all sample names and
                # VAT data remain the official SDK demonstration values.
                now = datetime.now(timezone.utc)
                sample = re.sub(r"<cbc:IssueDate>[^<]+</cbc:IssueDate>",
                                f"<cbc:IssueDate>{now.date()}</cbc:IssueDate>", sample, count=1)
                sample = re.sub(r"<cbc:IssueTime>[^<]+</cbc:IssueTime>",
                                f"<cbc:IssueTime>{now:%H:%M:%S}Z</cbc:IssueTime>", sample, count=1)
                sample = re.sub(r"<cbc:UUID>[^<]+</cbc:UUID>",
                                f"<cbc:UUID>{uuid.uuid4()}</cbc:UUID>", sample, count=1)
                input_xml = work / "input.xml"
                signed_xml = work / "signed.xml"
                input_xml.write_text(sample, encoding="utf-8")
                sdk_run(label + " signing", "-invoice", str(input_xml), "-signedInvoice", str(signed_xml), "-sign")
                sdk_run(label + " validation", "-invoice", str(signed_xml), "-validate")
                signed = signed_xml.read_bytes()
                invoice_uuid, digest = signed_values(signed)
                request = {
                    "invoiceHash": digest, "uuid": invoice_uuid,
                    "invoice": base64.b64encode(signed).decode("ascii"),
                }
                result = post("/compliance/invoices", request, base=base, auth=(token, secret))
                require_accepted(result, action=f"compliance {label}")
                lifecycle_samples[label] = request
                print(f"{args.environment.title()} compliance accepted: {label}")

        request_id = credential.get("requestID") or credential.get("requestId")
        if not request_id:
            raise RuntimeError("sandbox onboarding response has no compliance request ID")
        production = post("/production/csids", {"compliance_request_id": request_id}, base=base, auth=(token, secret))
        production_token, production_secret = production.get("binarySecurityToken"), production.get("secret")
        if not production_token or not production_secret:
            raise RuntimeError("sandbox Production CSID response is incomplete")
        production_auth = (production_token, production_secret)
        cleared = post("/invoices/clearance/single", lifecycle_samples["standard invoice"], base=base,
                       auth=production_auth)
        require_accepted(cleared, action="standard invoice clearance", status_field="clearanceStatus")
        if not cleared.get("clearedInvoice"):
            raise RuntimeError("standard invoice clearance did not return clearedInvoice")
        reported = post("/invoices/reporting/single", lifecycle_samples["simplified invoice"], base=base,
                        auth=production_auth, clearance_status="0")
        require_accepted(reported, action="simplified invoice reporting", status_field="reportingStatus")
        print(f"{args.environment.title()} test Production CSID received; all disposable credentials will be removed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (requests.RequestException, RuntimeError, OSError) as error:
        print(f"Connected ZATCA test failed: {error}", file=sys.stderr)
        raise SystemExit(1)
