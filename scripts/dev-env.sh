# Source this file; it does not run on its own.
# Sets DB_NAME, API_PORT and WEB_PORT the same way the backend settings do:
# real environment variables win, then .env.session, then .env, then the defaults.
_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$_root/.env.session" ]; then
  while IFS='=' read -r _key _value || [ -n "$_key" ]; do
    case "$_key" in ''|\#*) continue ;; esac
    if [ -z "${!_key+x}" ]; then export "$_key=$_value"; fi
  done < "$_root/.env.session"
fi
# Then .env, for these three only (L6: DB_NAME in .env used to be ignored by make,
# so `make demo` wrote into elip_dev while the docs said otherwise).
if [ -f "$_root/.env" ]; then
  while IFS='=' read -r _key _value || [ -n "$_key" ]; do
    case "$_key" in DB_NAME|API_PORT|WEB_PORT) ;; *) continue ;; esac
    _value="${_value%%#*}"; _value="${_value%"${_value##*[![:space:]]}"}"
    if [ -z "${!_key+x}" ] && [ -n "$_value" ]; then export "$_key=$_value"; fi
  done < "$_root/.env"
fi
export DB_NAME="${DB_NAME:-elip_dev}"
export API_PORT="${API_PORT:-8100}"
export WEB_PORT="${WEB_PORT:-3100}"
export API_URL="${API_URL:-http://localhost:$API_PORT}"
unset _root _key _value
