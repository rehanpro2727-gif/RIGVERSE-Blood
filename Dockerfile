# RIGVERSE-Blood container image (best effort).
#
# Blood (https://github.com/anomalyco/blood) is early pre-alpha and, at the
# time of writing, does not publish a stable, versioned toolchain image or
# release tarball that this Dockerfile can pin to. The build therefore takes
# the Blood toolchain location as a build argument instead of pretending a
# canonical download exists:
#
#   docker build \
#     --build-arg BLOOD_TARBALL_URL=<url-to-a-blood-0.0.28-linux-tarball> \
#     -t rigverse-blood .
#
# The tarball is expected to contain a `blood` executable either at its root
# or under `bin/`. If upstream packaging changes (different archive layout,
# an official image, a package-manager release), adjust the builder stage
# below; everything after the toolchain is installed is ordinary.
#
# In the author's workspace the toolchain lives at
# ~/workspace/blood-hello/.blood/bin/blood (Blood 0.0.28); a tarball of that
# `.blood` directory, or an equivalent upstream build, is what
# BLOOD_TARBALL_URL should point at. The Blood native backend also needs an
# LLVM/clang toolchain at build time, installed in the builder stage.
#
# Runtime contract:
#   PORT         HTTP port (default 4000)
#   RIGVERSE_DB  SQLite database file (default /data/rigverse.db)
# Persist /data as a volume or the catalog/builds reset with the container.

# ---------------------------------------------------------------- builder
FROM debian:bookworm-slim AS builder

ARG BLOOD_TARBALL_URL=""
ARG BLOOD_SHA256=""

# Native build dependencies for the Blood compiler backend.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates \
      clang \
      curl \
      llvm \
      build-essential \
      pkg-config \
 && rm -rf /var/lib/apt/lists/*

# Install the Blood toolchain from the operator-supplied tarball.
# Fails loudly (rather than silently producing a broken image) when no
# toolchain location has been provided.
RUN set -eu; \
    if [ -z "$BLOOD_TARBALL_URL" ]; then \
      echo "ERROR: BLOOD_TARBALL_URL build arg is required." >&2; \
      echo "Blood 0.0.28 is pre-alpha with no pinned upstream release image;" >&2; \
      echo "pass --build-arg BLOOD_TARBALL_URL=<tarball containing a blood binary>." >&2; \
      exit 1; \
    fi; \
    mkdir -p /opt/blood; \
    curl -fsSL "$BLOOD_TARBALL_URL" -o /tmp/blood.tar.gz; \
    if [ -n "$BLOOD_SHA256" ]; then \
      echo "$BLOOD_SHA256  /tmp/blood.tar.gz" | sha256sum -c -; \
    fi; \
    tar -xzf /tmp/blood.tar.gz -C /opt/blood; \
    rm /tmp/blood.tar.gz; \
    if [ -x /opt/blood/blood ]; then \
      ln -s /opt/blood/blood /usr/local/bin/blood; \
    elif [ -x /opt/blood/bin/blood ]; then \
      ln -s /opt/blood/bin/blood /usr/local/bin/blood; \
    elif [ -x /opt/blood/.blood/bin/blood ]; then \
      ln -s /opt/blood/.blood/bin/blood /usr/local/bin/blood; \
    else \
      echo "ERROR: no blood executable found in tarball (looked in /, /bin, /.blood/bin)." >&2; \
      find /opt/blood -maxdepth 3 -type f | head -50 >&2; \
      exit 1; \
    fi; \
    blood --version || blood version || true

WORKDIR /src
COPY . .

# Verify, then build the native server binary. `blood pkg lock` resolves the
# declared package dependencies (http, sql, sql.sqlite) for this toolchain.
RUN blood pkg lock \
 && blood check \
 && blood build rigverse.app.main -o /out/rigverse-blood

# ---------------------------------------------------------------- runtime
FROM debian:bookworm-slim AS runtime

# curl is only needed for the HEALTHCHECK; ca-certificates for any outbound
# HTTPS the server may make. The binary itself is a native executable.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system rigverse \
 && useradd --system --gid rigverse --home-dir /data --shell /usr/sbin/nologin rigverse \
 && mkdir -p /data \
 && chown rigverse:rigverse /data

COPY --from=builder /out/rigverse-blood /usr/local/bin/rigverse-blood

ENV PORT=4000 \
    RIGVERSE_DB=/data/rigverse.db

# SQLite state (catalog seed, builds, sessions) lives here.
VOLUME ["/data"]

USER rigverse
WORKDIR /data
EXPOSE 4000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT:-4000}/health" || exit 1

ENTRYPOINT ["/usr/local/bin/rigverse-blood"]
