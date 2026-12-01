from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree

from rest_framework.exceptions import ValidationError

from apps.zatca.services.phase2.credentials import resolve_secret_reference
from apps.zatca.services.shared.helpers import sha256_base64, sha256_hex


@dataclass(frozen=True, slots=True)
class LoadedSigningMaterial:
    private_key: Any | None
    certificate: x509.Certificate | None
    certificate_pem: str
    private_key_format: str


XMLDSIG_NS = 'http://www.w3.org/2000/09/xmldsig#'
XADES_NS = 'http://uri.etsi.org/01903/v1.3.2#'
XADES141_NS = 'http://uri.etsi.org/01903/v1.4.1#'
EXT_NS = 'urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2'
SIG_NS = 'urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2'
SAC_NS = 'urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2'
SBC_NS = 'urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2'
CBC_NS = 'urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2'
CAC_NS = 'urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2'


def _load_certificate(value: str) -> tuple[x509.Certificate | None, str]:
    raw = str(value or '').strip()
    if not raw:
        return None, ''
    try:
        cert = x509.load_pem_x509_certificate(raw.encode('utf-8'))
        return cert, raw
    except Exception:
        pass
    try:
        decoded = base64.b64decode(raw + '===')
        cert = x509.load_der_x509_certificate(decoded)
        return cert, cert.public_bytes(serialization.Encoding.PEM).decode('utf-8')
    except Exception:
        return None, ''


def _load_private_key(value: str, password: str | None) -> tuple[Any | None, str]:
    raw = str(value or '').strip()
    if not raw:
        return None, ''
    pw = password.encode('utf-8') if password else None
    try:
        key = serialization.load_pem_private_key(raw.encode('utf-8'), password=pw)
        return key, 'pem'
    except Exception:
        pass
    try:
        decoded = base64.b64decode(raw + '===')
        key = serialization.load_der_private_key(decoded, password=pw)
        return key, 'der'
    except Exception:
        pass
    try:
        decoded = base64.b64decode(raw + '===')
        key, _cert, _chain = pkcs12.load_key_and_certificates(decoded, pw)
        if key is not None:
            return key, 'pkcs12_with_cert'
    except Exception:
        pass
    return None, ''


def load_signing_material(profile) -> LoadedSigningMaterial:
    certificate_raw = resolve_secret_reference(
        getattr(profile, 'certificate_reference', ''),
        field_name='certificate_reference',
        required=False,
    )
    private_key_raw = resolve_secret_reference(
        getattr(profile, 'private_key_reference', ''),
        field_name='private_key_reference',
        required=False,
    )
    private_key_password = resolve_secret_reference(
        getattr(profile, 'private_key_password_reference', ''),
        field_name='private_key_password_reference',
        required=False,
    )

    certificate, certificate_pem = _load_certificate(certificate_raw)
    private_key, private_key_format = _load_private_key(private_key_raw, private_key_password or None)
    return LoadedSigningMaterial(
        private_key=private_key,
        certificate=certificate,
        certificate_pem=certificate_pem,
        private_key_format=private_key_format,
    )


def signing_material_matches(material: LoadedSigningMaterial) -> bool:
    if material.private_key is None or material.certificate is None:
        return False
    try:
        certificate_public_key = material.certificate.public_key()
        private_public_key = material.private_key.public_key()

        certificate_public_bytes = certificate_public_key.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        private_public_bytes = private_public_key.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return certificate_public_bytes == private_public_bytes
    except Exception:
        return False


def _parse_xml(xml_content: str) -> etree._Element:
    parser = etree.XMLParser(remove_blank_text=True)
    return etree.fromstring(xml_content.encode('utf-8'), parser)


def _extract_document_uuid(root: etree._Element) -> str:
    nodes = root.xpath("//*[local-name()='UUID']/text()")
    return str(nodes[0]).strip() if nodes else ''


def _remove_nodes_for_invoice_hash(root: etree._Element):
    for expr in (
        "//*[local-name()='UBLExtensions']",
        "//*[local-name()='AdditionalDocumentReference'][*[local-name()='ID' and normalize-space(text())='QR']]",
        "//*[local-name()='Signature']",
    ):
        for node in root.xpath(expr):
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)


def canonicalize_for_invoice_hash(xml_content: str) -> bytes:
    root = _parse_xml(xml_content)
    _remove_nodes_for_invoice_hash(root)
    return etree.tostring(root, method='c14n', exclusive=False, with_comments=False)


def canonicalize_xml(xml_content: str) -> bytes:
    root = _parse_xml(xml_content)
    return etree.tostring(root, method='c14n', exclusive=False, with_comments=False)


def _sha256_digest_b64(payload: bytes) -> str:
    return base64.b64encode(hashlib.sha256(payload).digest()).decode('ascii')


def _sign_bytes(private_key, payload: bytes) -> bytes:
    if isinstance(private_key, rsa.RSAPrivateKey):
        return private_key.sign(payload, padding.PKCS1v15(), hashes.SHA256())
    if isinstance(private_key, ec.EllipticCurvePrivateKey):
        der_signature = private_key.sign(payload, ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(der_signature)
        key_size_bytes = (private_key.curve.key_size + 7) // 8
        return r.to_bytes(key_size_bytes, 'big') + s.to_bytes(key_size_bytes, 'big')
    raise TypeError('Unsupported signing key type.')


def _signature_algorithm_uri(private_key) -> str:
    if isinstance(private_key, rsa.RSAPrivateKey):
        return 'http://www.w3.org/2001/04/xmldsig-more#rsa-sha256'
    if isinstance(private_key, ec.EllipticCurvePrivateKey):
        return 'http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256'
    return 'http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256'


def signing_key_profile(material: LoadedSigningMaterial) -> dict[str, str | bool]:
    """Return a small non-secret profile for the loaded signing material.

    ZATCA Phase 2 cryptographic stamps are ECC based. We keep RSA loading for
    legacy/local smoke tests, but readiness/cutover checks can use this helper
    to block production profiles that are not EC based.
    """
    private_key = material.private_key
    certificate = material.certificate
    curve_name = ''
    key_type = 'missing'
    if isinstance(private_key, ec.EllipticCurvePrivateKey):
        key_type = 'ec'
        curve_name = getattr(private_key.curve, 'name', '')
    elif isinstance(private_key, rsa.RSAPrivateKey):
        key_type = 'rsa'
    public_key_type = 'missing'
    public_curve_name = ''
    if certificate is not None:
        public_key = certificate.public_key()
        if isinstance(public_key, ec.EllipticCurvePublicKey):
            public_key_type = 'ec'
            public_curve_name = getattr(public_key.curve, 'name', '')
        elif isinstance(public_key, rsa.RSAPublicKey):
            public_key_type = 'rsa'
    return {
        'private_key_type': key_type,
        'private_key_curve': curve_name,
        'certificate_public_key_type': public_key_type,
        'certificate_public_key_curve': public_curve_name,
        'is_ec': key_type == 'ec' and public_key_type == 'ec',
        'is_recommended_curve': curve_name in {'secp256k1', 'prime256v1', 'secp256r1'} and public_curve_name in {'secp256k1', 'prime256v1', 'secp256r1'},
    }


def _ensure_ubl_signature_scaffold(root: etree._Element) -> etree._Element:
    ext_root = root.find(f'{{{EXT_NS}}}UBLExtensions')
    if ext_root is None:
        ext_root = etree.Element(etree.QName(EXT_NS, 'UBLExtensions'))
        root.insert(0, ext_root)
    ext = etree.SubElement(ext_root, etree.QName(EXT_NS, 'UBLExtension'))
    extension_uri = etree.SubElement(ext, etree.QName(EXT_NS, 'ExtensionURI'))
    extension_uri.text = 'urn:oasis:names:specification:ubl:dsig:enveloped:xades'
    ext_content = etree.SubElement(ext, etree.QName(EXT_NS, 'ExtensionContent'))

    # UBL signature pointers
    sig = etree.Element(etree.QName(CAC_NS, 'Signature'))
    supplier_nodes = root.xpath("./*[local-name()='AccountingSupplierParty']")
    if supplier_nodes:
        root.insert(root.index(supplier_nodes[0]), sig)
    else:
        root.append(sig)
    cbc_id = etree.SubElement(sig, etree.QName(CBC_NS, 'ID'))
    cbc_id.text = 'urn:oasis:names:specification:ubl:signature:Invoice'
    cbc_method = etree.SubElement(sig, etree.QName(CBC_NS, 'SignatureMethod'))
    cbc_method.text = 'urn:oasis:names:specification:ubl:dsig:enveloped:xades'

    dsig_sig_info = etree.SubElement(ext_content, etree.QName(SIG_NS, 'UBLDocumentSignatures'))
    sig_info = etree.SubElement(dsig_sig_info, etree.QName(SAC_NS, 'SignatureInformation'))
    ref_id = etree.SubElement(sig_info, etree.QName(CBC_NS, 'ID'))
    ref_id.text = 'urn:oasis:names:specification:ubl:signature:1'
    referenced_sig_id = etree.SubElement(sig_info, etree.QName(SBC_NS, 'ReferencedSignatureID'))
    referenced_sig_id.text = 'urn:oasis:names:specification:ubl:signature:Invoice'
    return etree.SubElement(sig_info, etree.QName(XMLDSIG_NS, 'Signature'), nsmap={'ds': XMLDSIG_NS, 'xades': XADES_NS, 'xades141': XADES141_NS})


def _canonicalize_element(node: etree._Element) -> bytes:
    return etree.tostring(node, method='c14n', exclusive=False, with_comments=False)


def _build_key_info_element(certificate: x509.Certificate) -> etree._Element:
    cert_der = certificate.public_bytes(serialization.Encoding.DER)
    key_info = etree.Element(etree.QName(XMLDSIG_NS, 'KeyInfo'), nsmap={'ds': XMLDSIG_NS})
    key_info.set('Id', 'xadesKeyInfo')
    x509_data = etree.SubElement(key_info, etree.QName(XMLDSIG_NS, 'X509Data'))
    etree.SubElement(x509_data, etree.QName(XMLDSIG_NS, 'X509Certificate')).text = base64.b64encode(cert_der).decode('ascii')
    return key_info


def _append_xades_signature_block(*, xml_content: str, material: LoadedSigningMaterial, invoice_hash_b64: str) -> str:
    root = _parse_xml(xml_content)
    ds_signature = _ensure_ubl_signature_scaffold(root)

    signature_id = 'signature'
    signed_props_id = 'xadesSignedProperties'
    cert_der = material.certificate.public_bytes(serialization.Encoding.DER)

    signed_info = etree.SubElement(ds_signature, etree.QName(XMLDSIG_NS, 'SignedInfo'))
    signed_info.set('Id', 'signedInfo')
    etree.SubElement(
        signed_info,
        etree.QName(XMLDSIG_NS, 'CanonicalizationMethod'),
        Algorithm='http://www.w3.org/2006/12/xml-c14n11',
    )
    etree.SubElement(
        signed_info,
        etree.QName(XMLDSIG_NS, 'SignatureMethod'),
        Algorithm=_signature_algorithm_uri(material.private_key),
    )

    # Reference to the invoice payload. UBLExtensions, the UBL cac:Signature
    # pointer, and the QR document reference are explicitly excluded from the
    # invoice hash/signature reference, matching ZATCA's signing transform shape.
    doc_ref = etree.SubElement(
        signed_info,
        etree.QName(XMLDSIG_NS, 'Reference'),
        Id='invoiceSignedData',
        URI='',
    )
    transforms = etree.SubElement(doc_ref, etree.QName(XMLDSIG_NS, 'Transforms'))
    for xpath in (
        'not(//ancestor-or-self::ext:UBLExtensions)',
        'not(//ancestor-or-self::cac:Signature)',
        "not(//ancestor-or-self::cac:AdditionalDocumentReference[cbc:ID='QR'])",
    ):
        transform = etree.SubElement(
            transforms,
            etree.QName(XMLDSIG_NS, 'Transform'),
            Algorithm='http://www.w3.org/TR/1999/REC-xpath-19991116',
        )
        xpath_node = etree.SubElement(
            transform,
            etree.QName(XMLDSIG_NS, 'XPath'),
            nsmap={'ext': EXT_NS, 'cac': CAC_NS, 'cbc': CBC_NS},
        )
        xpath_node.text = xpath
    etree.SubElement(
        transforms,
        etree.QName(XMLDSIG_NS, 'Transform'),
        Algorithm='http://www.w3.org/2006/12/xml-c14n11',
    )
    etree.SubElement(doc_ref, etree.QName(XMLDSIG_NS, 'DigestMethod'), Algorithm='http://www.w3.org/2001/04/xmlenc#sha256')
    etree.SubElement(doc_ref, etree.QName(XMLDSIG_NS, 'DigestValue')).text = invoice_hash_b64

    # XAdES qualifying properties. Build them before SignedInfo is canonicalized
    # so the SignedProperties reference digest is deterministic and locally
    # verifiable before invoking the SDK.
    ds_object = etree.Element(etree.QName(XMLDSIG_NS, 'Object'), nsmap={'ds': XMLDSIG_NS, 'xades': XADES_NS, 'xades141': XADES141_NS})
    qualifying = etree.SubElement(
        ds_object,
        etree.QName(XADES_NS, 'QualifyingProperties'),
        Target=f'#{signature_id}',
    )
    signed_properties = etree.SubElement(
        qualifying,
        etree.QName(XADES_NS, 'SignedProperties'),
        Id=signed_props_id,
    )
    signed_sig_props = etree.SubElement(signed_properties, etree.QName(XADES_NS, 'SignedSignatureProperties'))
    etree.SubElement(signed_sig_props, etree.QName(XADES_NS, 'SigningTime')).text = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')

    cert_digest = _sha256_digest_b64(cert_der)
    signing_cert = etree.SubElement(signed_sig_props, etree.QName(XADES_NS, 'SigningCertificate'))
    cert_node = etree.SubElement(signing_cert, etree.QName(XADES_NS, 'Cert'))
    cert_digest_node = etree.SubElement(cert_node, etree.QName(XADES_NS, 'CertDigest'))
    etree.SubElement(cert_digest_node, etree.QName(XMLDSIG_NS, 'DigestMethod'), Algorithm='http://www.w3.org/2001/04/xmlenc#sha256')
    etree.SubElement(cert_digest_node, etree.QName(XMLDSIG_NS, 'DigestValue')).text = cert_digest
    issuer_serial = etree.SubElement(cert_node, etree.QName(XADES_NS, 'IssuerSerial'))
    etree.SubElement(issuer_serial, etree.QName(XMLDSIG_NS, 'X509IssuerName')).text = material.certificate.issuer.rfc4514_string()
    etree.SubElement(issuer_serial, etree.QName(XMLDSIG_NS, 'X509SerialNumber')).text = str(material.certificate.serial_number)

    signed_data_props = etree.SubElement(signed_properties, etree.QName(XADES_NS, 'SignedDataObjectProperties'))
    data_object_format = etree.SubElement(signed_data_props, etree.QName(XADES_NS, 'DataObjectFormat'), ObjectReference='#invoiceSignedData')
    etree.SubElement(data_object_format, etree.QName(XADES_NS, 'MimeType')).text = 'text/xml'

    # Attach before digesting so canonicalization sees the final namespace context.
    ds_signature.append(ds_object)

    props_ref = etree.SubElement(
        signed_info,
        etree.QName(XMLDSIG_NS, 'Reference'),
        Type='http://uri.etsi.org/01903#SignedProperties',
        URI=f'#{signed_props_id}',
    )
    etree.SubElement(props_ref, etree.QName(XMLDSIG_NS, 'DigestMethod'), Algorithm='http://www.w3.org/2001/04/xmlenc#sha256')
    etree.SubElement(props_ref, etree.QName(XMLDSIG_NS, 'DigestValue')).text = _sha256_digest_b64(_canonicalize_element(signed_properties))

    # The previous implementation incorrectly digested the raw certificate for
    # the xadesKeyInfo reference. The ds:Reference URI='#xadesKeyInfo' must digest
    # the canonicalized KeyInfo element itself. Attach it before digesting so the
    # canonicalized namespace context is the same one that will be submitted.
    key_info = _build_key_info_element(material.certificate)
    ds_signature.append(key_info)
    key_info_ref = etree.SubElement(
        signed_info,
        etree.QName(XMLDSIG_NS, 'Reference'),
        URI='#xadesKeyInfo',
    )
    etree.SubElement(key_info_ref, etree.QName(XMLDSIG_NS, 'DigestMethod'), Algorithm='http://www.w3.org/2001/04/xmlenc#sha256')
    etree.SubElement(key_info_ref, etree.QName(XMLDSIG_NS, 'DigestValue')).text = _sha256_digest_b64(_canonicalize_element(key_info))

    signed_info_c14n = _canonicalize_element(signed_info)
    signature_value = _sign_bytes(material.private_key, signed_info_c14n)

    ds_signature.set('Id', signature_id)
    signature_value_node = etree.Element(etree.QName(XMLDSIG_NS, 'SignatureValue'))
    signature_value_node.text = base64.b64encode(signature_value).decode('ascii')
    ds_signature.insert(1, signature_value_node)
    ds_signature.append(ds_object)

    return etree.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True).decode('utf-8')

def build_xml_security_metadata(xml_content: str, *, profile=None, previous_invoice_hash: str = '', invoice_counter_value: int = 0) -> dict:
    root = _parse_xml(xml_content)
    document_uuid = _extract_document_uuid(root)
    canonical_invoice = canonicalize_for_invoice_hash(xml_content)
    invoice_hash_raw = hashlib.sha256(canonical_invoice).digest()
    metadata = {
        'document_uuid': document_uuid,
        'invoice_hash_sha256_hex': invoice_hash_raw.hex(),
        'invoice_hash_sha256_base64': base64.b64encode(invoice_hash_raw).decode('ascii'),
        'xml_hash_sha256_hex': invoice_hash_raw.hex(),
        'xml_hash_sha256_base64': base64.b64encode(invoice_hash_raw).decode('ascii'),
        'signed_xml_base64': base64.b64encode(xml_content.encode('utf-8')).decode('ascii'),
        'signed_xml_content': xml_content,
        'is_signed': False,
        'signature_reference': '',
        'signature_method': '',
        'certificate_fingerprint_sha256': '',
        'certificate_subject': '',
        'previous_invoice_hash_sha256_hex': str(previous_invoice_hash or '').strip(),
        'invoice_counter_value': int(invoice_counter_value or 0),
    }
    if profile is None:
        return metadata

    try:
        material = load_signing_material(profile)
    except ValidationError:
        return metadata

    if material.private_key is None or material.certificate is None:
        return metadata
    if not signing_material_matches(material):
        return metadata

    cert_der = material.certificate.public_bytes(serialization.Encoding.DER)
    signed_xml = _append_xades_signature_block(
        xml_content=xml_content,
        material=material,
        invoice_hash_b64=metadata['invoice_hash_sha256_base64'],
    )
    signed_root = _parse_xml(signed_xml)
    signature_nodes = signed_root.xpath("//*[local-name()='SignatureValue']/text()")
    public_key_der = material.certificate.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    metadata.update({
        'signed_xml_content': signed_xml,
        'signed_xml_base64': base64.b64encode(signed_xml.encode('utf-8')).decode('ascii'),
        'is_signed': True,
        'signature_reference': f'cert:{material.certificate.serial_number}',
        'signature_method': _signature_algorithm_uri(material.private_key),
        'signature_value_base64': str(signature_nodes[0]).strip() if signature_nodes else '',
        'public_key_base64': base64.b64encode(public_key_der).decode('ascii'),
        'certificate_signature_base64': base64.b64encode(material.certificate.signature).decode('ascii'),
        'certificate_fingerprint_sha256': hashlib.sha256(cert_der).hexdigest(),
        'certificate_subject': material.certificate.subject.rfc4514_string(),
        'signed_xml_hash_sha256_hex': sha256_hex(canonicalize_xml(signed_xml)),
        'signed_xml_hash_sha256_base64': sha256_base64(canonicalize_xml(signed_xml)),
    })
    return metadata


def _first_text(root: etree._Element, xpath: str) -> str:
    values = root.xpath(xpath, namespaces={
        'ds': XMLDSIG_NS,
        'xades': XADES_NS,
        'ext': EXT_NS,
        'cac': CAC_NS,
        'cbc': CBC_NS,
        'sig': SIG_NS,
        'sac': SAC_NS,
        'sbc': SBC_NS,
    })
    if not values:
        return ''
    value = values[0]
    if isinstance(value, str):
        return value.strip()
    return ''.join(value.itertext()).strip()


def _xpath_nodes(root: etree._Element, xpath: str):
    return root.xpath(xpath, namespaces={
        'ds': XMLDSIG_NS,
        'xades': XADES_NS,
        'ext': EXT_NS,
        'cac': CAC_NS,
        'cbc': CBC_NS,
        'sig': SIG_NS,
        'sac': SAC_NS,
        'sbc': SBC_NS,
    })


def validate_signed_xml_security_structure(
    xml_content: str,
    *,
    expected_invoice_hash_base64: str = '',
    require_qr: bool = True,
) -> dict[str, Any]:
    """Local pre-SDK guardrail for the signed ZATCA XML security envelope.

    This check verifies deterministic things that the application can know before
    handing the XML to the official SDK: signature scaffold presence, invoice
    digest consistency, XAdES SignedProperties digest consistency, KeyInfo digest
    consistency, embedded certificate digest, signature value presence, and QR
    attachment presence. It does not replace SDK/XSD/business-rule validation.
    """
    errors: list[str] = []
    warnings: list[str] = []
    try:
        root = _parse_xml(xml_content)
    except Exception as exc:
        return {
            'ok': False,
            'status': 'failed',
            'errors': [f'Signed XML cannot be parsed: {exc}'],
            'warnings': [],
        }

    if not _xpath_nodes(root, '/descendant::ext:UBLExtensions'):
        errors.append('Signed XML is missing ext:UBLExtensions signature container.')
    if not _xpath_nodes(root, '/descendant::sig:UBLDocumentSignatures'):
        errors.append('Signed XML is missing UBLDocumentSignatures extension content.')
    if not _xpath_nodes(root, "/descendant::cac:Signature[cbc:ID='urn:oasis:names:specification:ubl:signature:Invoice']"):
        errors.append('Signed XML is missing the UBL cac:Signature pointer.')
    if not _xpath_nodes(root, '/descendant::ds:Signature'):
        errors.append('Signed XML is missing ds:Signature.')
    if not _first_text(root, '/descendant::ds:Signature/ds:SignatureValue'):
        errors.append('Signed XML is missing ds:SignatureValue.')
    if not _first_text(root, "/descendant::ds:Signature/ds:KeyInfo[@Id='xadesKeyInfo']/ds:X509Data/ds:X509Certificate"):
        errors.append('Signed XML is missing ds:KeyInfo/xadesKeyInfo certificate data.')
    if not _xpath_nodes(root, "/descendant::xades:SignedProperties[@Id='xadesSignedProperties']"):
        errors.append('Signed XML is missing xades:SignedProperties.')

    signature_algorithm = _first_text(root, '/descendant::ds:Signature/ds:SignedInfo/ds:SignatureMethod/@Algorithm')
    if signature_algorithm != 'http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256':
        warnings.append('SignatureMethod is not ecdsa-sha256; ZATCA Phase 2 cryptographic stamps should use EC signing material.')

    calculated_invoice_hash = _sha256_digest_b64(canonicalize_for_invoice_hash(xml_content))
    invoice_ref_digest = _first_text(root, "/descendant::ds:Reference[@Id='invoiceSignedData']/ds:DigestValue")
    expected_hash = str(expected_invoice_hash_base64 or '').strip()
    if expected_hash and calculated_invoice_hash != expected_hash:
        errors.append('Calculated invoice hash does not match the expected pre-signing invoice hash.')
    if invoice_ref_digest and invoice_ref_digest != calculated_invoice_hash:
        errors.append('SignedInfo invoiceSignedData digest does not match the canonicalized invoice hash.')
    elif not invoice_ref_digest:
        errors.append('SignedInfo is missing the invoiceSignedData digest reference.')

    signed_properties_nodes = _xpath_nodes(root, "/descendant::xades:SignedProperties[@Id='xadesSignedProperties']")
    props_digest = _first_text(root, "/descendant::ds:Reference[@URI='#xadesSignedProperties']/ds:DigestValue")
    if signed_properties_nodes and props_digest:
        calculated_props_digest = _sha256_digest_b64(_canonicalize_element(signed_properties_nodes[0]))
        if props_digest != calculated_props_digest:
            errors.append('SignedProperties digest reference does not match canonicalized xades:SignedProperties.')
    elif not props_digest:
        errors.append('SignedInfo is missing the xades:SignedProperties digest reference.')

    key_info_nodes = _xpath_nodes(root, "/descendant::ds:Signature/ds:KeyInfo[@Id='xadesKeyInfo']")
    key_info_digest = _first_text(root, "/descendant::ds:Reference[@URI='#xadesKeyInfo']/ds:DigestValue")
    if key_info_nodes and key_info_digest:
        calculated_key_info_digest = _sha256_digest_b64(_canonicalize_element(key_info_nodes[0]))
        if key_info_digest != calculated_key_info_digest:
            errors.append('xadesKeyInfo digest reference does not match canonicalized ds:KeyInfo.')
    elif not key_info_digest:
        errors.append('SignedInfo is missing the xadesKeyInfo digest reference.')

    cert_b64 = _first_text(root, "/descendant::ds:Signature/ds:KeyInfo[@Id='xadesKeyInfo']/ds:X509Data/ds:X509Certificate")
    cert_digest = _first_text(root, '/descendant::xades:SigningCertificate/xades:Cert/xades:CertDigest/ds:DigestValue')
    if cert_b64 and cert_digest:
        try:
            cert_der = base64.b64decode(cert_b64, validate=True)
            calculated_cert_digest = _sha256_digest_b64(cert_der)
            if cert_digest != calculated_cert_digest:
                errors.append('XAdES signing certificate digest does not match the embedded certificate.')
        except Exception:
            errors.append('Embedded X509Certificate is not valid base64 DER.')
    elif not cert_digest:
        errors.append('Signed XML is missing the XAdES signing certificate digest.')

    if require_qr:
        qr_value = _first_text(root, "/descendant::cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject")
        if not qr_value:
            errors.append('Signed XML is missing the QR AdditionalDocumentReference.')
        else:
            try:
                base64.b64decode(qr_value, validate=True)
            except Exception:
                errors.append('QR AdditionalDocumentReference is not valid base64.')

    return {
        'ok': not errors,
        'status': 'passed' if not errors else 'failed',
        'errors': errors,
        'warnings': warnings,
        'calculated_invoice_hash_base64': calculated_invoice_hash,
        'signature_algorithm': signature_algorithm,
        'has_qr': bool(_first_text(root, "/descendant::cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject")),
    }
