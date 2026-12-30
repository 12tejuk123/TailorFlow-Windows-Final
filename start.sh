#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "Starting TailorFlow on http://127.0.0.1:8765 ..."
if command -v open >/dev/null 2>&1; then
  (sleep 1 && open "http://127.0.0.1:8765") &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 1 && xdg-open "http://127.0.0.1:8765") &
fi
exec python3 server.py
