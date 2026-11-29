FROM python:3.14-slim@sha256:a2b82f3c48559aa0a8446d9af49826b6e2b2016f4cd2afabfe6013ec53729170

WORKDIR /app

# Patch OS packages (clears base-image CVEs in perl-base, libc6, util-linux, …)
# and install system deps for reportlab, and the time zone database the
# Calendar and Verifactu read through zoneinfo.
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends libffi-dev tzdata && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# pip is only needed at build time. Removing it from the runtime image also
# removes its vendored copies of setuptools and msgpack, which carry CVEs the
# app never uses.
RUN pip install --no-cache-dir --require-hashes -r requirements.txt && \
    pip uninstall -y pip

COPY . .

# Writable dirs for runtime data
# (the data folder is /app; the code is in /app/contaautonomo and /app/modules)
RUN mkdir -p instance logs backups invoices_pdf expenses_files documents_files \
    tax_forms invoice_logos pdf_signature_files

ENV FLASK_DEBUG=0
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

EXPOSE 5000

VOLUME ["/app/instance", "/app/backups", "/app/logs"]

ENTRYPOINT ["python", "deploy/docker_entrypoint.py"]
