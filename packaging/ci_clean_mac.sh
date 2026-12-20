#!/usr/bin/env bash
# Make a CI Mac look like a normal person's Mac, so tests catch anything the frozen
# app secretly borrows from the build machine (CA certificates, Homebrew dylibs,
# the python.org framework). Only for throwaway CI runners: it uses sudo mv.
#
#   bash packaging/ci_clean_mac.sh hide      # before testing the built app / Setup
#   bash packaging/ci_clean_mac.sh restore   # afterwards (also safe to call twice)
set -uo pipefail

HIDE=(/Library/Frameworks/Python.framework /opt/homebrew /usr/local/opt /usr/local/Cellar /usr/local/etc/openssl@3)

case "${1:-}" in
  hide)
    for p in "${HIDE[@]}"; do
      if [[ -e "$p" && ! -e "$p.cw-hidden" ]]; then
        sudo mv "$p" "$p.cw-hidden" && echo "hidden: $p"
      fi
    done
    ;;
  restore)
    for p in "${HIDE[@]}"; do
      if [[ -e "$p.cw-hidden" && ! -e "$p" ]]; then
        sudo mv "$p.cw-hidden" "$p" && echo "restored: $p"
      fi
    done
    ;;
  *)
    echo "usage: $0 hide|restore" >&2; exit 2 ;;
esac
