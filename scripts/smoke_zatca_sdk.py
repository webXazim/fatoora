#!/usr/bin/env python3
"""Offline smoke test for the pinned official Java SDK with disposable sample material.

The test credentials and signed output live only in a temporary directory.  This
does not contact ZATCA and does not establish taxpayer production readiness.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from lxml import etree

from install_zatca_sdk import DESTINATION, SDK_NAME, JAR


SAMPLE = "Data/Samples/Simplified/Invoice/Simplified_Invoice.xml"
MORE_SAMPLES = (
    "Data/Samples/Standard/Invoice/Standard_Invoice.xml",
    "Data/Samples/Standard/Credit/Standard_Credit_Note.xml",
    "Data/Samples/Standard/Debit/Standard_Debit_Note.xml",
    "Data/Samples/Simplified/Credit/Simplified_Credit_Note.xml",
    "Data/Samples/Simplified/Debit/Simplified_Debit_Note.xml",
)
CERT = "Data/Certificates/cert.pem"
KEY = "Data/Certificates/ec-secp256k1-priv-key.pem"
PIH = "Data/PIH/pih.txt"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="The pinned official SDK ZIP")
    parser.add_argument("--java", default="java", help="Java 11 executable")
    args = parser.parse_args()
    sdk = DESTINATION.resolve()
    version = json.loads((sdk / "Apps/global.json").read_text(encoding="utf-8"))["version"]
    with tempfile.TemporaryDirectory(prefix="zatca-sdk-smoke-") as folder:
        work = Path(folder)
        with zipfile.ZipFile(args.archive) as bundle:
            for relative in (SAMPLE, CERT, KEY, PIH):
                target = work / Path(relative).name
                target.write_bytes(bundle.read(f"{SDK_NAME}/{relative}"))
        config = json.loads((sdk / "Configuration/config.json").read_text(encoding="utf-8"))
        config.update({
            "xsdPath": str(sdk / "Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd"),
            "enSchematron": str(sdk / "Data/Rules/Schematrons/CEN-EN16931-UBL.xsl"),
            "zatcaSchematron": str(sdk / "Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl"),
            "certPath": str(work / "cert.pem"),
            "privateKeyPath": str(work / "ec-secp256k1-priv-key.pem"),
            "pihPath": str(work / "pih.txt"),
            "inputPath": str(work),
            "usagePathFile": str(work / "usage.txt"),
        })
        (work / "usage.txt").write_text("0", encoding="utf-8")
        config_path = work / "config.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        env = dict(os.environ, FATOORA_HOME=str(sdk / "Apps"), SDK_CONFIG=str(config_path))

        def run(label: str, *flags: str) -> None:
            command = [args.java, "-Dfile.encoding=UTF-8", "-jar", str(sdk / JAR), "--globalVersion", version, *flags]
            result = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=120)
            output = result.stdout + "\n" + result.stderr
            upper = output.upper()
            if "-validate" in flags:
                failed = "GLOBAL VALIDATION RESULT = PASSED" not in upper or "GLOBAL VALIDATION RESULT = FAILED" in upper
            else:
                failed = "[ERROR]" in upper or "EXCEPTION" in upper
            print(f"{label}: exit={result.returncode}, flagged_error={failed}")
            if result.returncode or failed:
                raise RuntimeError(f"{label} failed:\n{output[:5000]}")

        props = work / "csr.properties"
        props.write_text("\n".join((
            "csr.common.name=offline-smoke", "csr.serial.number=1-TST|2-TST|3-00000000-0000-4000-8000-000000000001",
            "csr.organization.identifier=300000000000003", "csr.organization.unit.name=Test Branch",
            "csr.organization.name=Test Organization", "csr.country.name=SA", "csr.invoice.type=1100",
            "csr.location.address=Riyadh", "csr.industry.business.category=Technology", "",
        )), encoding="utf-8")
        run("sandbox CSR", "-csr", "-csrConfig", str(props), "-privateKey", str(work / "generated-key.pem"),
            "-generatedCsr", str(work / "generated.csr"), "-pem", "-nonprod")
        if not (work / "generated.csr").is_file() or not (work / "generated-key.pem").is_file():
            raise RuntimeError("SDK did not create the sandbox CSR and key")
        run("sample validation", "-invoice", str(work / "Simplified_Invoice.xml"), "-validate")
        run("sample signing", "-invoice", str(work / "Simplified_Invoice.xml"),
            "-signedInvoice", str(work / "signed.xml"), "-sign")
        if not (work / "signed.xml").is_file():
            raise RuntimeError("SDK did not write signed invoice")
        signed_root = etree.fromstring((work / "signed.xml").read_bytes())
        if not signed_root.xpath("//*[local-name()='Reference' and @Id='invoiceSignedData']/*[local-name()='DigestValue']/text()"):
            raise RuntimeError("SDK signed invoice has no invoiceSignedData digest")
        if not signed_root.xpath("//*[local-name()='AdditionalDocumentReference'][*[local-name()='ID' and text()='QR']]//*[local-name()='EmbeddedDocumentBinaryObject']/text()"):
            raise RuntimeError("SDK signed invoice has no Phase 2 QR")
        run("signed validation", "-invoice", str(work / "signed.xml"), "-validate")
        sample = (work / "Simplified_Invoice.xml").read_text(encoding="utf-8")
        if "<cbc:IssueTime>17:41:08</cbc:IssueTime>" not in sample:
            raise RuntimeError("official sample IssueTime unexpectedly changed")
        (work / "utc-time.xml").write_text(
            sample.replace("<cbc:IssueTime>17:41:08</cbc:IssueTime>",
                           "<cbc:IssueTime>17:41:08Z</cbc:IssueTime>", 1), encoding="utf-8")
        run("UTC time signing", "-invoice", str(work / "utc-time.xml"),
            "-signedInvoice", str(work / "utc-signed.xml"), "-sign")
        with zipfile.ZipFile(args.archive) as bundle:
            for index, relative in enumerate(MORE_SAMPLES, start=1):
                unsigned = work / f"sample-{index}.xml"
                signed = work / f"sample-{index}-signed.xml"
                unsigned.write_bytes(bundle.read(f"{SDK_NAME}/{relative}"))
                run(relative.split("/")[-1] + " signing", "-invoice", str(unsigned),
                    "-signedInvoice", str(signed), "-sign")
                run(relative.split("/")[-1] + " validation", "-invoice", str(signed), "-validate")
    print("ZATCA SDK offline smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
