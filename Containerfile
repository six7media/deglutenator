# python:3.12-slim-trixie
FROM docker.io/library/python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
RUN pip install --no-cache-dir --disable-pip-version-check uv==0.14.0
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src src
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM docker.io/library/python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY knowledge knowledge
COPY footer.json ./
# The footer shows the day the site last changed, in Central time.
RUN TZ=CST6CDT,M3.2.0,M11.1.0 date +%F > updated.txt
RUN useradd --uid 10001 --no-create-home cook && mkdir /data && chown cook /data
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOST=0.0.0.0 PORT=8000 DEGLUTENATOR_DATA=/data DEGLUTENATOR_KNOWLEDGE=/app/knowledge
USER cook
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "deglutenator"]
