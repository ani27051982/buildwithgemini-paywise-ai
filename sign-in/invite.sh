#!/usr/bin/env bash
# Makes an account for somebody you invite, with the role "member" and a password for their first sign-in, when they
# choose their own. It runs in the image of Keycloak, as the job "invite" on Google Cloud or beside the stack in Docker:
#
#   docker compose exec -e KEYCLOAK_URL=http://localhost:8080 -e KEYCLOAK_ADMIN=admin -e KEYCLOAK_ADMIN_PASSWORD=admin \
#     keycloak bash -c "$(cat sign-in/invite.sh)" invite cleo cleo@example.test Cleo Member
#
# Author: Animesh Kumar Dubey
set -euo pipefail
if [ $# -ne 4 ]; then
  echo "usage: invite <user name> <mail> <first name> <last name>" >&2
  exit 2
fi
kcadm() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
trap 'rm -f /tmp/kcadm.config' EXIT

password=$(tr -dc 'A-HJ-NP-Za-km-z2-9' < <(head -c 512 /dev/urandom) | head -c 16)
kcadm config credentials --server "$KEYCLOAK_URL" --realm master --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" 2> /dev/null
kcadm create users -r paywise -s username="$1" -s email="$2" -s firstName="$3" -s lastName="$4" -s emailVerified=true -s enabled=true
kcadm add-roles -r paywise --uusername "$1" --rolename member
kcadm set-password -r paywise --username "$1" --new-password "$password" --temporary
echo "Tell $3 the user name $1 and this password for the first sign-in: $password"
