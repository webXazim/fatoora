from __future__ import annotations

from pathlib import Path
import zipfile

import pytest

from scripts.install_zatca_sdk import REQUIRED, SDK_NAME, install_archive


OFFICIAL_RUNTIME_PATHS = (
    "Apps/zatca-einvoicing-sdk-238-R3.4.8.jar",
    "Apps/global.json",
    "Configuration/config.json",
    "Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd",
    "Data/Rules/Schematrons/CEN-EN16931-UBL.xsl",
    "Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl",
    "LICENSE.txt",
)


def write_sdk_zip(path: Path, *, malicious: str | None = None) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for relative in OFFICIAL_RUNTIME_PATHS:
            archive.writestr(f"{SDK_NAME}/{relative}", b"test runtime file")
        archive.writestr(f"{SDK_NAME}/Data/Certificates/ec-secp256k1-priv-key.pem", b"sample key")
        if malicious:
            archive.writestr(malicious, b"unexpected")


def test_sdk_installer_keeps_runtime_and_excludes_sample_key(tmp_path: Path):
    archive = tmp_path / "sdk.zip"
    target = tmp_path / "installed"
    write_sdk_zip(archive)

    manifest = install_archive(archive, target)

    assert (target / OFFICIAL_RUNTIME_PATHS[0]).read_bytes() == b"test runtime file"
    assert not (target / "Data/Certificates/ec-secp256k1-priv-key.pem").exists()
    assert len(manifest["runtime_sha256"]) == len(REQUIRED)
    assert set(REQUIRED) == set(OFFICIAL_RUNTIME_PATHS)


def test_sdk_installer_rejects_archive_path_traversal(tmp_path: Path):
    archive = tmp_path / "sdk.zip"
    target = tmp_path / "installed"
    write_sdk_zip(archive, malicious="../outside.txt")

    with pytest.raises(ValueError, match="unsafe SDK archive member"):
        install_archive(archive, target)

    assert not target.exists()
