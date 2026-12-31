#!/bin/sh
# Keys Back — start on a Fly Sprite (or anywhere with Python 3.10+).
# Standard library only, nothing to install.
# Demo house by default; set the WorkOS env vars (see README / .env.example)
# for real invites, room roles and take-backs.
set -eu
cd "$(dirname "$0")"
PORT="${PORT:-8080}"
export PORT
echo "Keys Back starting on port $PORT (check /api/evidence for the live mode)"
exec python3 app.py
