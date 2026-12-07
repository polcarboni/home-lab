# translator-api = the RELEASED translator image + this API (ADR 0013).
# The translator is used exactly as released (scripts/release.sh in its repo
# tags it youtube-translator:stable); nothing inside it is changed.
ARG TRANSLATOR_IMAGE=youtube-translator:stable
FROM ${TRANSLATOR_IMAGE}

# The API gets its OWN Python environment: installing FastAPI into the
# translator's environment (/opt/venv) could change packages it depends on.
# python3.11 is already in the image (the translator needs it too).
RUN python3.11 -m venv /opt/api-venv
COPY requirements.txt /api/requirements.txt
RUN /opt/api-venv/bin/pip install --no-cache-dir -r /api/requirements.txt

WORKDIR /api
COPY app /api/app

# The translator image's ENTRYPOINT runs the translator; replace it with the API.
# sh -c only to read the bind address from the environment; exec makes uvicorn
# process 1, so `docker stop` (SIGTERM) reaches it and it stops a running job.
# --no-access-log: no request lines (job ids) in the container log.
ENTRYPOINT ["sh", "-c", "exec /opt/api-venv/bin/uvicorn app.main:create_app --factory --no-access-log --host \"${TRANSLATOR_BIND:?set TRANSLATOR_BIND in api.env}\" --port \"${TRANSLATOR_PORT:-8000}\""]
