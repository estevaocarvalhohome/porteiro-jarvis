#!/bin/sh
# Entrada do add-on. As opcoes do Supervisor ficam em /data/options.json (lidas pelo app).
# SUPERVISOR_TOKEN (usado pela previa de voz) so chega ao processo via s6 with-contenv.
set -e
cd /app
WC=""
for p in /usr/bin/with-contenv /command/with-contenv /bin/with-contenv; do
  if [ -x "$p" ]; then WC="$p"; break; fi
done
if [ -n "$WC" ]; then
  exec "$WC" python3 -m uvicorn main:app --host 0.0.0.0 --port 8099
fi
exec python3 -m uvicorn main:app --host 0.0.0.0 --port 8099
