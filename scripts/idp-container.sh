#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
mode=$1; shift
cfg=$(mktemp)
rm -f "$cfg"
trap 'rm -f "$cfg"' EXIT
cli=/opt/keycloak/bin/kcadm.sh
"$cli" config credentials --config "$cfg" --server http://127.0.0.1:8080/auth \
  --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD"
case "$mode" in
  list) "$cli" get users -r ai --fields id,username,email,enabled --config "$cfg" ;;
  create-verified|create-temporary)
    # Operator must have verified address ownership through a trusted workflow before use.
    if [[ $mode == create-temporary ]]; then
        read -r temp_pass
        [[ ${#temp_pass} -ge 14 && ${#temp_pass} -le 128 ]]
    else
        read -r -a token < /proc/sys/kernel/random/uuid
        temp_pass="Ai9!${token[0]}"
    fi
    new_id=$("$cli" create users -r ai --config "$cfg" -i -s "username=$1" -s "email=$2" \
      -s enabled=true -s emailVerified=true -s 'requiredActions=["UPDATE_PASSWORD"]')
    "$cli" set-password -r ai --config "$cfg" --userid "$new_id" --new-password "$temp_pass" --temporary
    if [[ $mode == create-verified ]]; then
        printf 'User UUID: %s\nTemporary password (local terminal only): %s\n' "$new_id" "$temp_pass"
    else
        printf 'User UUID: %s\n' "$new_id"
    fi
    ;;
  disable) "$cli" update "users/$1" -r ai --config "$cfg" -s enabled=false ;;
  enable) "$cli" update "users/$1" -r ai --config "$cfg" -s enabled=true ;;
  delete) "$cli" delete "users/$1" -r ai --config "$cfg" ;;
  sync-clients)
    domain=$1
    base=https://$domain
    "$cli" update clients/1b2c6806-1881-460d-8dce-23b7e2b5f1e0 -r ai --config "$cfg" \
      -s "redirectUris=[\"$base/account/callback\"]" -s "attributes.\"post.logout.redirect.uris\"=$base/account/"
    "$cli" update clients/40d02c26-a1df-43b8-9fa3-1fcf70aa8570 -r ai --config "$cfg" \
      -s "redirectUris=[\"$base/oauth/openid/callback\",\"$base/api/admin/oauth/openid/callback\"]" \
      -s "attributes.\"post.logout.redirect.uris\"=$base/"
    ;;
  sync-registration)
    # Keycloak only imports a realm on first boot. Patch only live registration fields.
    tmp=$(mktemp)
    trap 'rm -f "$cfg" "$tmp"' EXIT
    # Realm JSON is written in deterministic top-level order by settings.py.
    # There is no Python/jq dependency inside the Keycloak image. Extract the nested SMTP block.
    realm=/opt/keycloak/data/import/ai-realm.json
    if grep -q '"registrationAllowed": true' "$realm"; then
        {
          printf '{"registrationAllowed":true,"verifyEmail":true,"resetPasswordAllowed":true,\n'
          sed -n '/^  "smtpServer": {/,$p' "$realm"
        } >"$tmp"
    else
        printf '{"registrationAllowed":false,"verifyEmail":true,"resetPasswordAllowed":false}\n' >"$tmp"
    fi
    "$cli" update realms/ai --config "$cfg" -f "$tmp"
    ;;
esac
