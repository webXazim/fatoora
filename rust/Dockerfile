# syntax=docker/dockerfile:1.7
FROM rust:1.97.1-slim-bookworm AS builder

WORKDIR /src
ARG DOCGEN_RUST_BUILD_SHA=unknown
ENV DOCGEN_RUST_BUILD_SHA=${DOCGEN_RUST_BUILD_SHA}
ENV CARGO_BUILD_JOBS=2 CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_DEBUG=0
COPY rust/ ./

# The production image is never emitted unless the whole Rust workspace type-checks
# and all Rust tests compile against the committed dependency lockfile.
RUN cargo test --workspace --locked --no-run && cargo build --release --workspace --locked

FROM debian:bookworm-slim AS runtime-base

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates fontconfig fonts-dejavu-core fonts-noto-core \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10002 rustapp \
    && useradd --system --uid 10002 --gid rustapp --home-dir /nonexistent --shell /usr/sbin/nologin rustapp \
    && test -s /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
    && fc-match "Noto Sans" >/dev/null \
    && fc-match "Noto Naskh Arabic" >/dev/null

COPY --from=builder /src/target/release/docgen-runtime-api /usr/local/bin/docgen-runtime-api
COPY --from=builder /src/target/release/docgen-runtime-dispatcher /usr/local/bin/docgen-runtime-dispatcher
COPY --from=builder /src/target/release/docgen-runtime-worker /usr/local/bin/docgen-runtime-worker
COPY --from=builder /src/target/release/docgen-zatca-restore-audit /usr/local/bin/docgen-zatca-restore-audit

USER 10002:10002
EXPOSE 8081
CMD ["/usr/local/bin/docgen-runtime-api"]

# Normal Axum/API/dispatcher/general workers stay tiny and contain no Java SDK.
FROM runtime-base AS runtime

# Only the isolated ZATCA orchestration worker gets Java and the official SDK.
# This keeps Java out of the public Axum process while allowing Rust to own the
# full ZATCA payload/sign/validate lifecycle.
FROM eclipse-temurin:11-jre AS java11
FROM eclipse-temurin:11-jdk AS pkcs11-builder
WORKDIR /adapter
COPY vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8/Apps/zatca-einvoicing-sdk-238-R3.4.8.jar /adapter/sdk.jar
COPY rust/zatca-pkcs11/CsZatcaPkcs11.java /adapter/CsZatcaPkcs11.java
RUN javac --add-modules jdk.crypto.cryptoki \
    --add-exports jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED \
    -cp /adapter/sdk.jar -d /adapter/classes /adapter/CsZatcaPkcs11.java
FROM runtime-base AS zatca-runtime
USER root
RUN apt-get update && apt-get install -y --no-install-recommends openssl softhsm2 \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 1000 -g 1000 -m 0700 /var/lib/zatca-token
COPY --from=builder /src/target/release/docgen-zatca-trust /usr/local/bin/docgen-zatca-trust
COPY --from=java11 /opt/java/openjdk /opt/java/openjdk
COPY --from=pkcs11-builder /adapter/classes /app/zatca-pkcs11
COPY rust/zatca-pkcs11/softhsm2.conf /app/zatca-pkcs11/softhsm2.conf
COPY --chmod=755 scripts/initialize-zatca-software-token.sh /usr/local/bin/docs-zatca-init-token
RUN sha256sum /usr/lib/softhsm/libsofthsm2.so | cut -d ' ' -f 1 > /app/zatca-pkcs11/module.sha256
COPY vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8 /app/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8
RUN test -x /opt/java/openjdk/bin/java \
    && test -s /app/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8/Apps/zatca-einvoicing-sdk-238-R3.4.8.jar
USER 10002:10002
CMD ["/usr/local/bin/docgen-runtime-worker"]
