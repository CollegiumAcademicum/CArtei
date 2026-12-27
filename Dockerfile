FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS builder

WORKDIR /app
ENV UV_PYTHON_PREFERENCE=only-system UV_COMPILE_BYTECODE=1

# python-ldap compiles against libldap/libsasl in the builder stage only;
# gcc and -dev headers are dropped from the final runtime image.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libldap-dev \
    libsasl2-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


FROM python:3.14-slim-bookworm

# Runtime shared libraries for python-ldap (no compiler or dev headers).
RUN apt-get update && apt-get install -y --no-install-recommends \
    libldap-2.5-0 \
    libsasl2-2 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 cartei \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin cartei

WORKDIR /app

COPY --from=builder --chown=10001:10001 /app/.venv /app/.venv
COPY --link --chown=10001:10001 . .

ENV PATH="/app/.venv/bin:$PATH"

# Collect static assets at build time so the runtime container can run read-only.
RUN DEBUG=true python manage.py collectstatic --noinput --settings=cartei.settings \
    && chown -R 10001:10001 /app/staticfiles

# Commit this image was built from (CI passes the git SHA); see /version/.
ARG GIT_SHA=dev
ENV CARTEI_VERSION=$GIT_SHA

USER cartei
EXPOSE 8000

CMD ["sh", "-c", \
  "python manage.py migrate --settings=cartei.settings && \
   { python manage.py purge_sessions --settings=cartei.settings || echo 'purge_sessions failed (ignored)'; } && \
   gunicorn cartei.wsgi:application --config gunicorn.conf.py"]
