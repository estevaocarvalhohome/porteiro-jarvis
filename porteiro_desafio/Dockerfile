ARG BUILD_FROM
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# Base do HA pode ser Alpine (apk) ou Debian (apt) — instala o Python no que existir.
RUN if command -v apk >/dev/null 2>&1; then \
      apk add --no-cache python3 py3-pip curl; \
    else \
      apt-get update && apt-get install -y --no-install-recommends python3 python3-pip python3-venv curl \
      && rm -rf /var/lib/apt/lists/*; \
    fi

COPY requirements.txt /tmp/requirements.txt
RUN python3 -m pip install --break-system-packages -r /tmp/requirements.txt || \
    python3 -m pip install -r /tmp/requirements.txt

WORKDIR /app
COPY app/ /app/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
