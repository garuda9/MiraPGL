# Multi-stage Dockerfile for MiraPGL (.mj) — published to ghcr.io/garuda9/mirapgl
FROM rust:1.83-slim AS rust-builder
WORKDIR /src
COPY spec ./spec
COPY native/mirapgl-rs ./native/mirapgl-rs
RUN cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml

FROM python:3.11-slim
LABEL org.opencontainers.image.source="https://github.com/garuda9/MiraPGL"
LABEL org.opencontainers.image.description="MiraPGL (.mj) — Safe execution language, verifier, bytecode VM, and native Rust runtime"
LABEL org.opencontainers.image.licenses="MIT"

WORKDIR /app
COPY pyproject.toml LICENSE README.md mirapgl.py ./
COPY mirapgl ./mirapgl
COPY server ./server
COPY spec ./spec
COPY examples ./examples
COPY --from=rust-builder /src/native/mirapgl-rs/target/release/mirapgl /usr/local/bin/mirapgl-native

RUN pip install --no-cache-dir .

ENTRYPOINT ["mirapgl"]
CMD ["--help"]
