#!/bin/sh
# launchd starts this at login and periodically if Ollama stops responding.
if /usr/bin/curl --noproxy '*' --fail --silent --max-time 3 \
    http://127.0.0.1:11434/api/version >/dev/null; then
    exit 0
fi
exec /usr/bin/open -g -a /Applications/Ollama.app
