#!/usr/bin/env bash
set -euo pipefail
umask 022

service=ai-hakaton-backend
app_dir=/opt/$service
config_dir=/etc/$service
unit=/etc/systemd/system/$service.service
current=$app_dir/current

exec 9>/run/lock/$service.lock
flock -x 9

if ! id "$service" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$service"
fi
install -d -m 0755 "$app_dir/releases"
install -d -m 0750 -o root -g "$service" "$config_dir"
release=$(mktemp -d "$app_dir/releases/release.XXXXXXXX")
chmod 0755 "$release"
cp -r main.py requirements.txt src tests "$release/"

python3 -m venv "$release/.venv"
python="$release/.venv/bin/python"
"$python" -m pip install --disable-pip-version-check --no-cache-dir -r "$release/requirements.txt"
"$python" -m pip check
(cd "$release" && "$python" -m unittest discover -s tests)

if [[ ! -f $config_dir/backend.env ]]; then
    (umask 077; "$python" - <<'PY'
import json
from secrets import token_hex
from subprocess import check_output

from dotenv import set_key

container = json.loads(check_output(['docker', 'inspect', 'ai-hakaton-postgres17']))[0]
container_env = dict(item.split('=', 1) for item in container['Config']['Env'])
path = 'initial.env'
settings = {
    'DB_USER': container_env.get('POSTGRES_USER'),
    'DB_PASS': container_env.get('POSTGRES_PASSWORD'),
    'DB_NAME': container_env.get('POSTGRES_DB'),
    'JWT_SECRET': token_hex(32),
}
for key, value in settings.items():
    if not value:
        raise SystemExit(f'Missing database configuration for {key} in ai-hakaton-postgres17')
    set_key(path, key, value)
PY
    )
    install -m 0640 -o root -g "$service" initial.env "$config_dir/backend.env"
fi
ln -s "$config_dir/backend.env" "$release/.env"

previous=$(readlink "$current" || true)
if [[ -f $unit ]]; then
    cp "$unit" previous.service
fi

activate_release() {
    ln -s "$1" "$release_link"
    mv -Tf "$release_link" "$current"
}

release_link="$app_dir/.current.${release##*.}"
install -m 0644 deploy/"$service.service" "$unit"
activate_release "$release"
if systemctl daemon-reload && systemctl restart "$service"; then
    for ((attempt=1; attempt<=60; attempt++)); do
        if systemctl is-active --quiet "$service" &&
            curl --fail --silent --max-time 2 http://192.168.3.49:8080/openapi.json >/dev/null; then
            systemctl enable "$service"
            printf 'Backend is running from %s\n' "$release"
            exit 0
        fi
        sleep 1
    done
fi

journalctl -u "$service" -n 40 --no-pager >&2 || true
if [[ -f previous.service && -n $previous ]]; then
    install -m 0644 previous.service "$unit"
    activate_release "$previous"
    systemctl daemon-reload
    systemctl restart "$service"
else
    systemctl stop "$service"
fi
exit 1
