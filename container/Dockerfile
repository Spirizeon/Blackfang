# Pinned toolchain image. The Rattle bootstrap is long (4-6h, 32 GiB) and is
# cached in its own layer; pin RATTLE_REF to a commit SHA for reproducibility.
FROM ubuntu:24.04

LABEL org.opencontainers.image.title="Blackfang" \
      org.opencontainers.image.description="Blackfang — a contract-gated payload factory for x86-64 Linux"

ARG RATTLE_REF=main
ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONPATH=/opt/factory

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git python3 gcc libc6-dev binutils strace make \
    && rm -rf /var/lib/apt/lists/*

# Bazelisk as `bazel`
RUN curl -fsSL https://github.com/bazelbuild/bazelisk/releases/latest/download/bazelisk-linux-amd64 \
      -o /usr/local/bin/bazel && chmod +x /usr/local/bin/bazel

# Rust toolchain for building AnTT, then the Rattle toolchain itself.
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
      | sh -s -- -y --profile minimal --default-toolchain stable
ENV PATH=/root/.cargo/bin:$PATH
RUN git clone https://github.com/anthropics/rattle /opt/rattle \
    && cd /opt/rattle && git checkout "$RATTLE_REF" \
    && cd /opt/rattle/rattle && ./bootstrap.sh

COPY . /opt/factory
RUN mkdir -p /opt/factory/vendor && ln -s /opt/rattle /opt/factory/vendor/rattle

WORKDIR /w
ENTRYPOINT ["python3", "-m", "factory"]
