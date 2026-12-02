#!/bin/sh
# Verify the existing signing token or initialize it interactively on first use.
set -eu
library=${RUST_ZATCA_PKCS11_LIBRARY:?Configure the software PKCS11 library}
label=${RUST_ZATCA_PKCS11_TOKEN_LABEL:?Configure a token label}
pin_file=${RUST_ZATCA_PKCS11_PIN_FILE:?Mount the private activation file}
case "$library" in /*/libsofthsm2.so) ;; *) echo "This initializer supports only the software module." >&2; exit 2 ;; esac
bridge=${RUST_ZATCA_PKCS11_BRIDGE_ROOT:-/app/zatca-pkcs11}
module_pin=${RUST_ZATCA_PKCS11_MODULE_SHA256_FILE:-$bridge/module.sha256}
case "$module_pin" in /*) ;; *) echo "Module fingerprint file must be absolute." >&2; exit 2 ;; esac
approved=$(tr -d '\r\n' < "$module_pin")
actual=$(sha256sum "$library" | cut -d ' ' -f 1)
if [ "$approved" != "$actual" ]; then
    echo "The software module does not match the approved image fingerprint." >&2; exit 2
fi
test -r "$pin_file"
base=${RUST_ZATCA_PRIVATE_WORK_ROOT:?Configure private work storage}
case "$base" in /*) ;; *) echo "Private work root must be absolute." >&2; exit 2 ;; esac
work=$(mktemp -d "$base/initialize.XXXXXXXX")
cleanup() {
    case "$work" in "$base"/initialize.*)
        rm -f "$work"/provider-*.cfg "$work/request.json" "$work/result.json"
        rmdir "$work"
    esac
}
trap cleanup EXIT HUP INT TERM
printf '{}\n' > "$work/request.json"
java=${ZATCA_PHASE2_SDK_JAVA_BIN:-/opt/java/openjdk/bin/java}
sdk=${ZATCA_PHASE2_SDK_ROOT:?Configure the pinned SDK}

slots=$(softhsm2-util --module "$library" --show-slots)
if printf '%s\n' "$slots" | sed -n 's/^[[:space:]]*Label:[[:space:]]*//p' | sed 's/[[:space:]]*$//' | grep -Fxq -- "$label"; then
    echo "Checking the existing signing token."
elif printf '%s\n' "$slots" | grep -Eq '^[[:space:]]*Initialized:[[:space:]]*yes[[:space:]]*$'; then
    echo "The signing volume already contains a token under a different label. Check RUST_ZATCA_PKCS11_TOKEN_LABEL." >&2
    exit 2
else
    if [ ! -t 0 ] || [ ! -t 1 ]; then
        echo "Run sh manage deploy in an interactive terminal to initialize the signing token for the first time." >&2
        exit 2
    fi
    echo "Use the PIN stored in the mounted activation file as the new user PIN. Keep the separate security-officer PIN in secure custody."
    softhsm2-util --module "$library" --init-token --free --label "$label"
fi

"$java" --add-modules jdk.crypto.cryptoki \
    --add-exports jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED \
    -cp "$bridge:$sdk/Apps/zatca-einvoicing-sdk-238-R3.4.8.jar" CsZatcaPkcs11 health "$work/request.json" "$work/result.json"
echo "Token activation verified. No ZATCA request or invoice was created."
