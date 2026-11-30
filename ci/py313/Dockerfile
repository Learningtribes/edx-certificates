# Python 3.13 runtime for the certificate agent, used by the local devstack sidecar.
#
# The image carries the interpreter and the toolchain only. The virtualenv is built at
# install time into a volume (see the devstack sidecar), so it can be reset without
# rebuilding the image and the image stays identical across runs.
#
# Build:  docker build -f ci/py313/Dockerfile -t ltdps/certs:py313-local .
FROM python:3.13-slim-bookworm

# Mirrors are arguments, not defaults baked in silently: the same ones the platform's
# py313 devstack images accept, for the same reason (a build from inside China needs
# them, and a build elsewhere must not be forced through them).
ARG DEBIAN_MIRROR=
ARG DEBIAN_SECURITY_MIRROR=
ARG PIP_INDEX_URL=
ARG UV_VERSION=0.13.8

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LANG=C.UTF-8

RUN set -eux; \
    if [ -n "$DEBIAN_MIRROR" ]; then \
        sed -i "s|http://deb.debian.org/debian|$DEBIAN_MIRROR|g" /etc/apt/sources.list.d/debian.sources; \
    fi; \
    if [ -n "$DEBIAN_SECURITY_MIRROR" ]; then \
        sed -i "s|http://deb.debian.org/debian-security|$DEBIAN_SECURITY_MIRROR|g" /etc/apt/sources.list.d/debian.sources; \
    fi; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        curl \
        # gpg is not optional: gen_cert signs every certificate, and python-gnupg drives the
        # binary rather than reimplementing it. Without it the signature comes back empty and
        # the guard in gen_cert raises at generation time.
        gnupg \
        git \
        libffi-dev \
        libssl-dev \
        pkg-config \
        fonts-dejavu-core \
    ; \
    if [ -n "$PIP_INDEX_URL" ]; then \
        pip config set global.index-url "$PIP_INDEX_URL"; \
    fi; \
    pip install --no-cache-dir "uv==$UV_VERSION"; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

# The layout matches production (playbooks/roles/certs): the checkout sits inside the app
# root, the virtualenv beside it, and the GPG keyring and the local document root under the
# same root. settings.py computes `ENV_ROOT = REPO_PATH.parent`, so env.json and auth.json
# are read from the app root and nowhere else.
ENV CERTS_APP_ROOT=/edx/app/certs \
    CERTS_CODE_DIR=/edx/app/certs/certificates \
    CERTS_VENV=/edx/app/certs/venvs/certs \
    CERT_GPG_DIR=/edx/app/certs/gnupg \
    CERT_WEB_ROOT=/edx/app/certs/www-data \
    HOME=/edx/app/certs \
    PATH=/edx/app/certs/venvs/certs/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin

# settings.py configures a file handler on ENV_ROOT at import time, and the app root is a
# volume in the run, so it starts empty: create it and the directories the agent writes to,
# or every entry point dies before it can report anything.
RUN mkdir -p "$CERTS_APP_ROOT" "$CERTS_APP_ROOT/log" "$CERT_GPG_DIR" "$CERT_WEB_ROOT" /var/tmp/certificates \
    && chmod 0700 "$CERT_GPG_DIR" \
    && chmod 0777 "$CERT_WEB_ROOT" /var/tmp/certificates

WORKDIR $CERTS_CODE_DIR

# Idle forever: every command runs through `docker exec`, exactly like the other py313
# sidecars, so one container serves install, shell and the agent loop.
CMD ["sleep", "infinity"]
