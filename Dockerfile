FROM python:3.12-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /uvx /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates kicad kicad-symbols kicad-footprints fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 reviewer
WORKDIR /opt/server
COPY pyproject.toml uv.lock README.md LICENSE NOTICE.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --no-cache
ENV PATH="/opt/server/.venv/bin:$PATH"
USER reviewer
RUN mkdir -p /home/reviewer/.config/kicad/9.0 && \
    cp /usr/share/kicad/template/*-lib-table /home/reviewer/.config/kicad/9.0/
WORKDIR /home/reviewer/projects
ENTRYPOINT ["pcbkit-kicad"]
CMD ["--root", "/home/reviewer/projects"]
