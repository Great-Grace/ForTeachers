# ForTeachers as one local container: the dashboard, the checks and every document tool at pinned versions.
# The model work is not in here: an agent on the teacher's machine answers the stage requests (agent/worker.py).

FROM node:22-bookworm-slim AS web
WORKDIR /app
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY index.html tsconfig.json tsconfig.app.json tsconfig.node.json vite.config.ts ./
COPY public public
COPY src src
RUN pnpm exec vite build


FROM ubuntu:26.04
LABEL org.opencontainers.image.title="ForTeachers" \
      org.opencontainers.image.description="수학 문제지에서 검산된 해설 초안을 만들고 선생님이 고쳐 내보내는 로컬 프로그램 (대시보드·검산·문서 도구)" \
      org.opencontainers.image.source="https://github.com/Great-Grace/ForTeachers" \
      org.opencontainers.image.url="https://github.com/Great-Grace/ForTeachers" \
      org.opencontainers.image.documentation="https://github.com/Great-Grace/ForTeachers/blob/main/docs/SETUP.md" \
      org.opencontainers.image.licenses="Apache-2.0 AND LicenseRef-Commons-Clause" \
      org.opencontainers.image.vendor="Great-Grace"
ARG PANDOC_VERSION=3.9.0.2
ARG H2O_VERSION=0.8.1
ARG H2O_SHA256=6cb8fb69b5a38b7dba4ba3318d856a2a500037fbcc07bfc70aac7dfbc836b5b0
ARG UV_VERSION=0.11.8
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8

# LibreOffice + Java: 한글·Word uploads (H2Orestart is a Java extension; the math module reads Hancom equations).
# It comes from the LibreOffice PPA, which tracks the newest release: Ubuntu 24.04's own 24.2 could not open the HWPX
# files the export writes.
# libheif: HEIC photos. fonts-*: Korean fonts for conversion and PDF.
RUN apt-get update -q \
 && apt-get install -y -q --no-install-recommends ca-certificates curl software-properties-common gpg-agent \
      python3 libheif-examples libheif-plugin-libde265 default-jre-headless \
      fonts-noto-cjk fonts-nanum fontconfig \
 && add-apt-repository -y ppa:libreoffice/ppa \
 && apt-get update -q \
 && apt-get install -y -q --no-install-recommends libreoffice-writer-nogui libreoffice-math-nogui libreoffice-java-common \
 && apt-get purge -y software-properties-common gpg-agent && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

# Pandoc is pinned: Ubuntu's 3.1 writes Typst math differently and the exports are checked against 3.9's.
RUN arch=$(dpkg --print-architecture) \
 && curl -fsSL -o /tmp/pandoc.deb "https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-1-${arch}.deb" \
 && dpkg -i /tmp/pandoc.deb && rm /tmp/pandoc.deb

RUN curl -fsSL "https://astral.sh/uv/${UV_VERSION}/install.sh" | env UV_INSTALL_DIR=/usr/local/bin sh

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_PREFERENCE=only-system
COPY server/pyproject.toml server/uv.lock server/
RUN cd server && uv sync --frozen --no-dev && rm -rf /root/.cache/uv

COPY server server
COPY engine engine
COPY --from=web /app/dist dist

ENV FORTEACHERS_HOST=0.0.0.0 \
    FORTEACHERS_PORT=8000 \
    FORTEACHERS_DATA_PATH=/data \
    FORTEACHERS_OFFICE_PROFILE=/opt/forteachers/office-profile \
    # Renderers run unwrapped: bubblewrap needs privileges a container does not have, and the container is the
    # boundary here (one teacher, own files, port published to this machine only).
    FORTEACHERS_SANDBOX=off \
    HOME=/tmp/forteachers-home \
    PYTHONDONTWRITEBYTECODE=1

# The conversion profile with the Hancom filter, prepared once at build time.
RUN mkdir -p /opt/forteachers "$HOME" \
 && curl -fsSL -o /opt/forteachers/H2Orestart.oxt "https://github.com/ebandal/H2Orestart/releases/download/v${H2O_VERSION}/H2Orestart.oxt" \
 && echo "${H2O_SHA256}  /opt/forteachers/H2Orestart.oxt" | sha256sum -c - \
 && server/.venv/bin/python -m server.office prepare --oxt /opt/forteachers/H2Orestart.oxt \
 && chmod -R a+rX /opt/forteachers /app && chmod 1777 "$HOME" \
 && mkdir -p /data && chmod 1777 /data

VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/health >/dev/null || exit 1
USER 1000:1000
CMD ["server/.venv/bin/python", "-m", "server"]
