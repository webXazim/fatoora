#!/usr/bin/env python3
"""Exercise the actual Rust/OpenSSL signing gate with disposable synthetic PKI."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from rust_test_gate import run_required_rust_test


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--test-name', default='trust::tests::synthetic_pki_boundaries',
        help='Ignored native qualification test to run with the disposable PKI')
    parser.add_argument('--pkcs11', action='store_true', help='Qualify the token adapter using a disposable externally provisioned test token')
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    def key(): return ec.generate_private_key(ec.SECP256K1())
    def name(cn): return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    root_key,issuer_key,leaf_key=key(),key(),key()
    def certificate(subject, issuer, public, signer, serial, ca=False, start=None, end=None, vat="300000000000003", san=None, digital_signature=True):
        builder=x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public).serial_number(serial).not_valid_before(start or now-timedelta(days=1)).not_valid_after(end or now+timedelta(days=30))
        builder=builder.add_extension(x509.BasicConstraints(ca=ca,path_length=1 if ca else None),critical=True)
        builder=builder.add_extension(x509.KeyUsage(digital_signature=digital_signature,content_commitment=not ca,key_encipherment=False,data_encipherment=False,key_agreement=False,key_cert_sign=ca,crl_sign=ca,encipher_only=None,decipher_only=None),critical=True)
        if not ca and (vat is not None or san is not None):
            identities=san if san is not None else [x509.DirectoryName(x509.Name([x509.NameAttribute(NameOID.USER_ID,vat)]))]
            builder=builder.add_extension(x509.SubjectAlternativeName(identities),critical=False)
        return builder.sign(signer,hashes.SHA256())
    root_name,issuer_name=name('Synthetic root'),name('Synthetic issuing CA')
    leaf_name=name('Synthetic EGS')
    root=certificate(root_name,root_name,root_key.public_key(),root_key,1,True)
    issuer=certificate(issuer_name,root_name,issuer_key.public_key(),root_key,2,True)
    leaf=certificate(leaf_name,issuer_name,leaf_key.public_key(),issuer_key,3)
    def crl(subject, signer, start=None, end=None, revoked=None):
        builder=x509.CertificateRevocationListBuilder().issuer_name(subject).last_update(start or now-timedelta(hours=1)).next_update(end or now+timedelta(days=2))
        if revoked:
            builder=builder.add_revoked_certificate(x509.RevokedCertificateBuilder().serial_number(revoked).revocation_date(now-timedelta(minutes=30)).build())
        return builder.sign(signer,hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    with tempfile.TemporaryDirectory(dir='/dev/shm' if sys.platform.startswith('linux') else None, prefix='docs-zatca-synthetic-pki-') as folder:
        target=Path(folder);trust=target/'trust'/'simulation';trust.mkdir(parents=True)
        root_bytes=root.public_bytes(serialization.Encoding.PEM)
        (trust/'roots.pem').write_bytes(root_bytes);(trust/'issuers.pem').write_bytes(issuer.public_bytes(serialization.Encoding.PEM))
        (target/'leaf.pem').write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        (target/'key.pem').write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        if args.pkcs11:
            (target/'test-issuer-key.pem').write_bytes(issuer_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            (target/'test-issuer-key.pem').chmod(0o600)
        (target/'wrong-key.pem').write_bytes(key().private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        for label,start,end in [('expired',now-timedelta(days=10),now-timedelta(days=1)),('not-yet-valid',now+timedelta(days=1),now+timedelta(days=30))]:
            (target/f'{label}.pem').write_bytes(certificate(leaf_name,issuer_name,leaf_key.public_key(),issuer_key,3,start=start,end=end).public_bytes(serialization.Encoding.PEM))
        spoofed_name=name('EGS 300000000000003')
        variants={
            'cn-spoof':certificate(spoofed_name,issuer_name,leaf_key.public_key(),issuer_key,3,vat='311111111111113'),
            'missing-uid':certificate(spoofed_name,issuer_name,leaf_key.public_key(),issuer_key,3,vat=None),
            'uri-spoof':certificate(leaf_name,issuer_name,leaf_key.public_key(),issuer_key,3,san=[x509.UniformResourceIdentifier('urn:vat:300000000000003')]),
            'duplicate-uid':certificate(leaf_name,issuer_name,leaf_key.public_key(),issuer_key,3,san=[x509.DirectoryName(x509.Name([x509.NameAttribute(NameOID.USER_ID,'300000000000003'),x509.NameAttribute(NameOID.USER_ID,'311111111111113')]))]),
            'not-signing-key':certificate(leaf_name,issuer_name,leaf_key.public_key(),issuer_key,3,digital_signature=False),
        }
        for label,cert in variants.items(): (target/f'{label}.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        root_crl=crl(root_name,root_key)
        good=root_crl+crl(issuer_name,issuer_key)
        cases=[{'name':'valid','allowed':True}, {'name':'revoked-leaf','allowed':False}, {'name':'revoked-issuer','allowed':False},
            {'name':'stale','allowed':False},{'name':'expired-crl','allowed':False},{'name':'future-crl','allowed':False},
            {'name':'forged-crl','allowed':False},{'name':'missing-issuer-crl','allowed':False},{'name':'missing-crls','allowed':False},
            {'name':'wrong-key','allowed':False,'key':'wrong-key.pem'},{'name':'expired','allowed':False,'cert':'expired.pem'},
            {'name':'not-yet-valid','allowed':False,'cert':'not-yet-valid.pem'},{'name':'wrong-taxpayer','allowed':False,'vat':'311111111111113'},
            {'name':'cross-environment','allowed':False,'environment':'production'}, *[{'name':name,'allowed':False,'cert':f'{name}.pem'} for name in variants]]
        bundles={'revoked-leaf':root_crl+crl(issuer_name,issuer_key,revoked=3),'revoked-issuer':crl(root_name,root_key,revoked=2)+crl(issuer_name,issuer_key),
            'stale':root_crl+crl(issuer_name,issuer_key,start=now-timedelta(days=8),end=now+timedelta(days=1)),
            'expired-crl':root_crl+crl(issuer_name,issuer_key,start=now-timedelta(days=2),end=now-timedelta(days=1)),
            'future-crl':root_crl+crl(issuer_name,issuer_key,start=now+timedelta(hours=1),end=now+timedelta(days=1)),
            'forged-crl':root_crl+crl(issuer_name,key()),'missing-issuer-crl':root_crl}
        for case in cases:
            cache=target/case['name']/'_trust'/'simulation';cache.mkdir(parents=True)
            if case['name']!='missing-crls': (cache/'crls.pem').write_bytes(bundles.get(case['name'],good))
        env={**os.environ,'RUST_ZATCA_SIGNER_BACKEND':'pkcs11' if args.pkcs11 else 'local-pem','RUST_ZATCA_PRIVATE_WORK_ROOT':str(target/'private-work'),'RUST_ZATCA_TRUST_ROOT':str(target/'trust'),'RUST_ZATCA_SIMULATION_TRUST_SHA256':hashlib.sha256(root_bytes).hexdigest(),
            'ZATCA_PHASE2_ARTIFACT_ROOT':str(target/'valid'), 'ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY':'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
            'RUST_ZATCA_PRODUCTION_TRUST_SHA256':hashlib.sha256(root_bytes).hexdigest(),
            'ZATCA_TRUST_FIXTURE':json.dumps({'root':str(target),'cases':cases})}
        run_required_rust_test([str(args.binary.resolve())], args.test_name, env=env)


if __name__=='__main__': main()
