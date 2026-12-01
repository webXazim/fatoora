// PKCS#11 adapter for the pinned official SDK. No private-key bytes leave the token.
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.math.BigInteger;
import java.time.Instant;
import java.util.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.bouncycastle.asn1.*;
import org.bouncycastle.asn1.x500.*;
import org.bouncycastle.asn1.x500.style.BCStyle;
import org.bouncycastle.asn1.x500.style.RFC4519Style;
import org.bouncycastle.asn1.x509.*;
import org.bouncycastle.asn1.pkcs.PKCSObjectIdentifiers;
import org.bouncycastle.cert.jcajce.*;
import org.bouncycastle.operator.jcajce.JcaContentSignerBuilder;
import org.bouncycastle.pkcs.jcajce.JcaPKCS10CertificationRequestBuilder;
import org.bouncycastle.openssl.jcajce.JcaPEMWriter;
import com.gazt.einvoicing.signing.service.impl.SigningServiceImpl;
import sun.security.pkcs11.wrapper.*;
import static sun.security.pkcs11.wrapper.PKCS11Constants.*;

public final class CsZatcaPkcs11 {
    static final ObjectMapper JSON=new ObjectMapper();
    static String text(Map<String,Object> data,String key) {
        Object value=data.get(key);
        if (!(value instanceof String) || ((String)value).isEmpty() || ((String)value).length()>4096 || ((String)value).indexOf('\n')>=0 || ((String)value).indexOf('\r')>=0) throw new IllegalArgumentException("invalid field");
        return (String)value;
    }
    static String env(String name) { return text(Collections.singletonMap(name,System.getenv(name)),name); }
    static char[] pin(String name) throws Exception {
        Path pin=Paths.get(env(name));
        if(!pin.isAbsolute() || Files.isSymbolicLink(pin) || !Files.isRegularFile(pin) || Files.size(pin)>1024) throw new IllegalArgumentException("invalid activation file");
        if(pin.getFileSystem().supportedFileAttributeViews().contains("posix")) {
            for(var permission:Files.getPosixFilePermissions(pin)) if(permission.name().startsWith("GROUP_") || permission.name().startsWith("OTHERS_")) throw new IllegalArgumentException("activation file is not private");
        }
        byte[] bytes=Files.readAllBytes(pin);
        try {
            int start=0,end=bytes.length;
            while(start<end && bytes[start]<=32) start++;while(end>start && bytes[end-1]<=32) end--;
            if(end-start<8 || end-start>255) throw new IllegalArgumentException("invalid activation length");
            char[] value=new char[end-start];
            for(int i=start;i<end;i++) {if(bytes[i]<33 || bytes[i]>126) {Arrays.fill(value,'\0');throw new IllegalArgumentException("activation must use printable ASCII");}value[i-start]=(char)bytes[i];}
            return value;
        } finally {Arrays.fill(bytes,(byte)0);}
    }
    static String alias(String reference) {
        String[] bits=reference.split(":",-1);
        if(bits.length!=6 || !bits[0].equals("pkcs11") || !bits[1].equals("v1") || !Arrays.asList("sandbox","simulation","production").contains(bits[2])) throw new IllegalArgumentException("invalid key reference");
        for(int i=3;i<6;i++) if(!UUID.fromString(bits[i]).toString().equals(bits[i])) throw new IllegalArgumentException("invalid key identity");
        return "csz-"+bits[2]+"-"+bits[5];
    }
    static String pem(Object value) throws Exception {
        java.io.StringWriter out=new java.io.StringWriter();
        try(JcaPEMWriter writer=new JcaPEMWriter(out)) {writer.writeObject(value);}
        return out.toString();
    }
    static final class Module implements AutoCloseable {
        final PKCS11 nativeModule;final long slot;final Provider provider;final KeyStore store;final String moduleHash;
        Module(Path work) throws Exception {
            String library=env("RUST_ZATCA_PKCS11_LIBRARY");
            if(!Paths.get(library).isAbsolute() || library.contains("\"") || library.contains("{")) throw new IllegalArgumentException("invalid module path");
            Path adapter=Paths.get(CsZatcaPkcs11.class.getProtectionDomain().getCodeSource().getLocation().toURI());
            String configured=System.getenv("RUST_ZATCA_PKCS11_MODULE_SHA256_FILE");
            Path fingerprint=configured==null?adapter.resolve("module.sha256"):Paths.get(configured);
            if(!fingerprint.isAbsolute()) throw new IllegalArgumentException("module fingerprint path must be absolute");
            String expected=Files.readString(fingerprint).strip();if(!expected.matches("[a-f0-9]{64}")) throw new IllegalArgumentException("invalid module fingerprint");
            MessageDigest digest=MessageDigest.getInstance("SHA-256");byte[] buffer=new byte[8192];
            try(var stream=Files.newInputStream(Paths.get(library))) {int read;while((read=stream.read(buffer))!=-1) digest.update(buffer,0,read);}
            StringBuilder hex=new StringBuilder();for(byte value:digest.digest()) hex.append(String.format("%02x",value&255));moduleHash=hex.toString();
            if(!moduleHash.equals(expected)) throw new IllegalStateException("unapproved module");
            nativeModule=PKCS11.getInstance(library,"C_GetFunctionList",null,false);
            long found=-1;
            for(long id:nativeModule.C_GetSlotList(true)) if(new String(nativeModule.C_GetTokenInfo(id).label).trim().equals(env("RUST_ZATCA_PKCS11_TOKEN_LABEL"))) {
                if(found!=-1) throw new IllegalStateException("ambiguous token");found=id;
            }
            if(found<0) throw new IllegalStateException("token unavailable");slot=found;
            Path config=work.resolve("provider-"+UUID.randomUUID()+".cfg");
            String policy="name=CsZatca\nlibrary="+library+"\nslot="+slot+"\n"+
                "attributes(generate,CKO_PRIVATE_KEY,CKK_EC)={\nCKA_TOKEN=true\nCKA_PRIVATE=true\nCKA_SIGN=true\nCKA_DERIVE=false\nCKA_SENSITIVE=true\nCKA_EXTRACTABLE=false\n}\n"+
                "attributes(generate,CKO_PUBLIC_KEY,CKK_EC)={\nCKA_VERIFY=true\n}\n";
            Files.writeString(config,policy,StandardOpenOption.CREATE_NEW);
            provider=Security.getProvider("SunPKCS11").configure(config.toString());Security.addProvider(provider);
            char[] password=pin("RUST_ZATCA_PKCS11_PIN_FILE");
            try {store=KeyStore.getInstance("PKCS11",provider);store.load(null,password);}
            finally {Arrays.fill(password,'\0');}
        }
        Map<String,Object> prove(String alias,PrivateKey key) throws Exception {
            long session=nativeModule.C_OpenSession(slot,CKF_SERIAL_SESSION,null,null);
            try {
                nativeModule.C_FindObjectsInit(session,new CK_ATTRIBUTE[]{new CK_ATTRIBUTE(CKA_CLASS,CKO_PRIVATE_KEY),new CK_ATTRIBUTE(CKA_ID,alias.getBytes(StandardCharsets.UTF_8))});
                long[] objects;
                try { objects=nativeModule.C_FindObjects(session,2); } finally {nativeModule.C_FindObjectsFinal(session);}
                if(objects.length!=1) throw new IllegalStateException("missing or ambiguous key");
                CK_ATTRIBUTE[] attrs={new CK_ATTRIBUTE(CKA_SENSITIVE),new CK_ATTRIBUTE(CKA_EXTRACTABLE),new CK_ATTRIBUTE(CKA_ALWAYS_SENSITIVE),new CK_ATTRIBUTE(CKA_NEVER_EXTRACTABLE),new CK_ATTRIBUTE(CKA_LOCAL),new CK_ATTRIBUTE(CKA_TOKEN),new CK_ATTRIBUTE(CKA_SIGN),new CK_ATTRIBUTE(CKA_EC_PARAMS)};
                nativeModule.C_GetAttributeValue(session,objects[0],attrs);
                if(!Boolean.TRUE.equals(attrs[0].pValue) || !Boolean.FALSE.equals(attrs[1].pValue)) throw new IllegalStateException("key protection rejected");
                for(int i=2;i<7;i++) if(!Boolean.TRUE.equals(attrs[i].pValue)) throw new IllegalStateException("key generation protection rejected");
                if(!Arrays.equals((byte[])attrs[7].pValue,new ASN1ObjectIdentifier("1.3.132.0.10").getEncoded())) throw new IllegalStateException("wrong signing curve");
                byte[] encoded=key.getEncoded();
                if(encoded!=null) {Arrays.fill(encoded,(byte)0);throw new IllegalStateException("exportable key object");}
                if(key.getFormat()!=null) throw new IllegalStateException("exportable key format");
                // Verify that the module really refuses private scalar export.
                CK_ATTRIBUTE value=new CK_ATTRIBUTE(CKA_VALUE);
                try {nativeModule.C_GetAttributeValue(session,objects[0],new CK_ATTRIBUTE[]{value});if(value.pValue instanceof byte[]) Arrays.fill((byte[])value.pValue,(byte)0);throw new IllegalStateException("private export unexpectedly succeeded");}
                catch(PKCS11Exception rejected) {if(rejected.getErrorCode()!=CKR_ATTRIBUTE_SENSITIVE) throw rejected;}
                return Map.of("backend","pkcs11","module_sha256",moduleHash,"sensitive",true,"extractable",false,"always_sensitive",true,"never_extractable",true,"generated_in_module",true,"private_export_rejected",true);
            } finally {nativeModule.C_CloseSession(session);}
        }
        PrivateKey key(String reference) throws Exception {
            String alias=alias(reference);X509Certificate binding=(X509Certificate)store.getCertificate(alias);
            if(binding==null || !new X500Name(binding.getSubjectX500Principal().getName()).getRDNs(BCStyle.CN)[0].getFirst().getValue().toString().equals(reference)) throw new IllegalStateException("key unit binding rejected");
            PrivateKey key=(PrivateKey)store.getKey(alias,null);prove(alias,key);return key;
        }
        public void close() {Security.removeProvider(provider.getName());}
    }
    static Map<String,Object> generate(Module module,Map<String,Object> input) throws Exception {
        String environment=text(input,"environment");
        String reference="pkcs11:v1:"+environment+":"+text(input,"business_id")+":"+text(input,"profile_id")+":"+UUID.randomUUID();String alias=alias(reference);
        KeyPairGenerator generator=KeyPairGenerator.getInstance("EC",module.provider);generator.initialize(new ECGenParameterSpec("secp256k1"));KeyPair pair=generator.generateKeyPair();
        X500Name bindingName=new X500NameBuilder(BCStyle.INSTANCE).addRDN(BCStyle.CN,reference).build();
        Instant now=Instant.now();
        X509Certificate binding=new JcaX509CertificateConverter().getCertificate(new JcaX509v3CertificateBuilder(bindingName,new BigInteger(128,new SecureRandom()),Date.from(now.minusSeconds(60)),Date.from(now.plusSeconds(315360000)),bindingName,pair.getPublic())
            .build(new JcaContentSignerBuilder("SHA256withECDSA").setProvider(module.provider).build(pair.getPrivate())));
        module.store.setKeyEntry(alias,pair.getPrivate(),null,new java.security.cert.Certificate[]{binding});
        PrivateKey key=module.key(reference);Map<String,Object> protection=module.prove(alias,key);
        X500Name subject=new X500NameBuilder(BCStyle.INSTANCE).addRDN(BCStyle.C,text(input,"country_name")).addRDN(BCStyle.OU,text(input,"organization_unit_name")).addRDN(BCStyle.O,text(input,"organization_name")).addRDN(BCStyle.CN,text(input,"common_name")).build();
        // Match the official SDK's SAN sn OID (surname 2.5.4.4), not
        // BCStyle.SERIALNUMBER (2.5.4.5), and preserve its ASN.1 string types.
        X500Name alternative=new X500NameBuilder(BCStyle.INSTANCE).addRDN(RFC4519Style.sn,text(input,"serial_number")).addRDN(BCStyle.UID,text(input,"organization_identifier")).addRDN(RFC4519Style.title,text(input,"invoice_type")).addRDN(RFC4519Style.registeredAddress,text(input,"location_address")).addRDN(RFC4519Style.businessCategory,text(input,"industry_business_category")).build();
        ExtensionsGenerator extensions=new ExtensionsGenerator();
        String template=environment.equals("sandbox")?"TSTZATCA-Code-Signing":environment.equals("simulation")?"PREZATCA-Code-Signing":"ZATCA-Code-Signing";
        extensions.addExtension(new ASN1ObjectIdentifier("1.3.6.1.4.1.311.20.2"),false,new DisplayText(DisplayText.CONTENT_TYPE_UTF8STRING,template));
        extensions.addExtension(Extension.subjectAlternativeName,false,new GeneralNames(new GeneralName(GeneralName.directoryName,alternative)));
        var builder=new JcaPKCS10CertificationRequestBuilder(subject,pair.getPublic());builder.addAttribute(PKCSObjectIdentifiers.pkcs_9_at_extensionRequest,extensions.generate());
        var request=builder.build(new JcaContentSignerBuilder("SHA256withECDSA").setProvider(module.provider).build(key));
        if(!request.isSignatureValid(new org.bouncycastle.operator.jcajce.JcaContentVerifierProviderBuilder().setProvider(new org.bouncycastle.jce.provider.BouncyCastleProvider()).build(pair.getPublic()))) throw new IllegalStateException("CSR proof of possession failed");
        String csr=pem(request);
        return Map.of("private_key_pem",reference,"csr_pem",csr,"sdk_output","PKCS#11 key and PKCS#10 CSR generated; private export rejected","key_protection",protection);
    }
    public static void main(String[] args) {
        try {
            if(args.length!=3) throw new IllegalArgumentException("invalid operation");
            Path request=Paths.get(args[1]),output=Paths.get(args[2]);
            @SuppressWarnings("unchecked") Map<String,Object> input=JSON.readValue(request.toFile(),Map.class);
            try(Module module=new Module(request.getParent())) {
                Map<String,Object> result;
                if(args[0].equals("health")) result=Map.of("backend","pkcs11","token_available",true);
                else if(args[0].equals("generate")) result=generate(module,input);
                else {
                    String reference=text(input,"key_reference");PrivateKey key=module.key(reference);String alias=alias(reference);
                    if(args[0].equals("public")) result=Map.of("public_key_der",Base64.getEncoder().encodeToString(module.store.getCertificate(alias).getPublicKey().getEncoded()),"key_protection",module.prove(alias,key));
                    else if(args[0].equals("sign")) {
                        String xml=Files.readString(Paths.get(text(input,"invoice_path")));
                        Object supplied=input.get("certificate");if(!(supplied instanceof String) || ((String)supplied).length()>65536) throw new IllegalArgumentException("invalid certificate");
                        String certificate=((String)supplied).replace("-----BEGIN CERTIFICATE-----","").replace("-----END CERTIFICATE-----","").replaceAll("\\s","");
                        X509Certificate cert=(X509Certificate)java.security.cert.CertificateFactory.getInstance("X.509").generateCertificate(new java.io.ByteArrayInputStream(Base64.getDecoder().decode(certificate)));
                        if(!MessageDigest.isEqual(cert.getPublicKey().getEncoded(),module.store.getCertificate(alias).getPublicKey().getEncoded())) throw new IllegalStateException("certificate key mismatch");
                        var signed=new SigningServiceImpl().signDocument(xml,key,certificate,"");
                        if(signed==null || signed.getSingedXML()==null || signed.getSingedXML().isEmpty()) throw new IllegalStateException("SDK signing failed");
                        verifyStamp(signed.getSingedXML(),cert);
                        Files.writeString(Paths.get(text(input,"signed_path")),signed.getSingedXML(),StandardOpenOption.CREATE_NEW);
                        result=Map.of("key_protection",module.prove(alias,key),"sdk_signed",true);
                    } else throw new IllegalArgumentException("unknown operation");
                }
                JSON.writeValue(output.toFile(),result);
            }
        } catch(Throwable error) {System.err.println("PKCS11 operation failed: "+error.getClass().getSimpleName());System.exit(2);}
    }
    static void verifyStamp(String xml,X509Certificate certificate) throws Exception {
        var factory=javax.xml.parsers.DocumentBuilderFactory.newInstance();factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl",true);
        factory.setFeature("http://xml.org/sax/features/external-general-entities",false);
        factory.setFeature("http://xml.org/sax/features/external-parameter-entities",false);
        factory.setAttribute(javax.xml.XMLConstants.ACCESS_EXTERNAL_DTD,"");factory.setAttribute(javax.xml.XMLConstants.ACCESS_EXTERNAL_SCHEMA,"");
        var document=factory.newDocumentBuilder().parse(new java.io.ByteArrayInputStream(xml.getBytes(StandardCharsets.UTF_8)));
        String ns="http://www.w3.org/2000/09/xmldsig#";var references=document.getElementsByTagNameNS(ns,"Reference");String digest=null;
        for(int i=0;i<references.getLength();i++) {
            var reference=(org.w3c.dom.Element)references.item(i);
            if(reference.getAttribute("Id").equals("invoiceSignedData")) {if(digest!=null) throw new IllegalStateException("ambiguous digest");digest=reference.getElementsByTagNameNS(ns,"DigestValue").item(0).getTextContent();}
        }
        var signatures=document.getElementsByTagNameNS(ns,"SignatureValue");
        if(digest==null || signatures.getLength()!=1) throw new IllegalStateException("missing stamp");
        Signature verifier=Signature.getInstance("SHA256withECDSA",new org.bouncycastle.jce.provider.BouncyCastleProvider());
        verifier.initVerify(certificate.getPublicKey());verifier.update(Base64.getMimeDecoder().decode(digest));
        if(!verifier.verify(Base64.getMimeDecoder().decode(signatures.item(0).getTextContent()))) throw new IllegalStateException("SDK stamp verification failed");
    }
}
