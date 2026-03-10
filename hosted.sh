#!/bin/bash
# Wrapper for vmm-cli.py on hosted.dstack.info
# Set credentials in ~/.hosted-dstack or as env vars
[ -f ~/.hosted-dstack ] && source ~/.hosted-dstack
export DSTACK_VMM_URL=${DSTACK_VMM_URL:-https://hosted.dstack.info}
export DSTACK_VMM_AUTH_USER=${DSTACK_VMM_AUTH_USER:?Set DSTACK_VMM_AUTH_USER}
export DSTACK_VMM_AUTH_PASSWORD=${DSTACK_VMM_AUTH_PASSWORD:?Set DSTACK_VMM_AUTH_PASSWORD}
exec python3 ~/projects/dstack/dstack/vmm/src/vmm-cli.py "$@"
