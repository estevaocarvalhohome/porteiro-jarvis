#!/bin/sh
# Entrada do add-on. As opcoes do Supervisor ficam em /data/options.json (lidas pelo app).
set -e
cd /app
exec python3 -m uvicorn main:app --host 0.0.0.0 --port 8099
