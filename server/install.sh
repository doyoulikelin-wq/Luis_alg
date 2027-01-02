#!/usr/bin/env bash
# Run from a 0700 temporary directory on the target server. Supply initial
# administrator credentials and model secret as owner-only files; never pass values on argv.
set -eu
umask 077
cd "$(dirname "$0")"
# --check is offline. --code-only updates an existing service without replacing
# secrets, units, proxy, indexes or the separately provisioned calculation packages.
case "$#:${1-}" in
    0:) mode=full ;;
    1:--check) mode=check ;;
    1:--code-only) mode=code ;;
    *) echo "Usage: bash install.sh [--check|--code-only]" >&2; exit 2 ;;
esac
app=/opt/example-app
code=(
    server.py turn_router.py city_reading.py chat_images.py feng_shui.py advisory.py advisory_days.py almanac.py advisory_prompts.py advisory_profile.py
    advisory_citations.py advisory_context.py advisory_response.py advisory_routing.py
    light_dialogue.py dialogue_view.py image_chart.py
    storage.py identity.py user_insights.py model_pool.py streaming.py usage_meter.py admin_chat.py admin_view.py
    impressions.py impression_questions.py impression_insight.py memory_events.py dietary_preferences.py memory_retention.py
    classics_search.py chart_questions.py position_verifier.py reading_context.py reading_notes.py
    luck_periods.py shape_context.py ripple_chat.py ripple_score.py shape_knowledge.py island_updates.py
    lab_birth.py dao_compute.py dao_context.py dao_dialogue.py dao_feedback.py dao_gx.py dao_store.py
    dao_voice.py dao_yang.py lundao_pair.py dao.css dao.js dao_voice.js lab_api.py lab_store.py
    lab.html lab.css lab.js materials.py material_preview.py material_works.py materials.css materials.js
    reading_tools.py
    learning.html learning.css learning.js learning_http.py learning_lab.py
    learning_intent.py learning_context.py learning_tools.py learning_consistency.py
    learning_memory.py learning_voice.py learning_care.py
)
data=(classics.json solar_terms.json lunar_months.json shape_knowledge.json birth-regions.json
      birth-world.json Birthplace-LICENSE.txt material_works.json)
python=/usr/bin/python3
if test "$mode" = check; then python=python3; fi
"$python" -I -B - "${code[@]}" "${data[@]}" <<'PYTHON'
import json
from pathlib import Path
import sys

for name in sys.argv[1:]:
    path = Path(name)
    if not path.is_file() or path.is_symlink() or not path.stat().st_size:
        raise SystemExit(f"Missing or invalid deployment file: {name}")
    if path.suffix == '.py':
        compile(path.read_bytes(), name, 'exec')
    elif path.suffix == '.json':
        json.loads(path.read_bytes())
PYTHON
if test "$mode" = check; then
    printf '%s\n' "${code[@]}" "${data[@]}"
    exit 0
fi

install_code() {
    install -m 0644 "${code[@]}" "$app/"
}

restart_and_check() {
    systemctl restart guigui.service
    for attempt in {1..20}; do if curl -fsS --max-time 2 http://127.0.0.1:8080/guigui/api/v1/health >/dev/null 2>&1; then break; fi; sleep .5; done
    curl -fsS --max-time 5 http://127.0.0.1:8080/guigui/api/v1/health >/dev/null
    for lab_path in /guiguillm/ /guiguillm/lab.js /guiguillm/lab.css /guiguillm/learning /guiguillm/learning.js /guiguillm/learning.css /guiguillm/dao.css /guiguillm/dao.js /guiguillm/dao_voice.js /guiguillm/materials.js /guiguillm/materials.css; do
        curl -fsS --max-time 5 "http://127.0.0.1:8080$lab_path" >/dev/null
    done
}

# The installed unit selects the provider. A fresh installation writes its own
# drop-in only when the operator explicitly selects OpenAI.
fresh=no
key_override=
if test "$mode" = code || systemctl cat guigui.service >/dev/null 2>&1; then
    unit_env=$(systemctl show guigui.service -p Environment --value)
    settings=$(printf '%s' "$unit_env" | "$python" -I -B -c '
import shlex,sys
env=dict(item.split("=",1) for item in shlex.split(sys.stdin.read()) if "=" in item)
provider=env.get("GUIGUI_MODEL_PROVIDER","deepseek")
key="GUIGUI_OPENAI_KEY" if provider=="openai" else "GUIGUI_MODEL_KEY"
if key in env and not env[key].startswith("/"):
    sys.exit("The configured credential must be an absolute file path")
print(provider,env.get(key,""),sep="\t")')
    unset unit_env
    IFS=$'\t' read -r provider key_override <<< "$settings"
else
    provider=${GUIGUI_MODEL_PROVIDER-deepseek}
    fresh=yes
fi
case "$provider" in
    deepseek) key_file=/etc/example-app/provider.key; secret=model.secret ;;
    openai) key_file=/etc/example-app/openai.key; secret=openai.secret ;;
    *) echo 'Invalid GUIGUI_MODEL_PROVIDER' >&2; exit 1 ;;
esac
if test -n "$key_override"; then key_file=$key_override; fi
# Match the server's file decoding and whitespace handling. Never print the key.
key_check='from pathlib import Path
import sys
path = Path(sys.argv[1])
sys.exit(not (path.is_file() and path.read_text().strip()))'

check_service_key() {
    if ! runuser -u guigui -- "$python" -I -B -c "$key_check" "$key_file" 2>/dev/null; then
        echo "Provision a readable $provider key and verify connectivity before updating." >&2
        exit 1
    fi
}

if test "$mode" = code; then
    check_service_key
    systemctl is-active --quiet guigui.service
    # Do not deploy an exported placeholder over the private registration policy.
    owner=$(grep '^OWNER =' identity.py)
    if test "$owner" != "$(grep '^OWNER =' "$app/identity.py")"; then
        echo "Registration policy differs. Check private deployment settings." >&2
        exit 1
    fi
    for source in dao_voice.py "${data[@]}"; do
        if ! cmp -s "$source" "$app/$source"; then
            echo "Changed data or voice module: $source. Use a full deployment with matching dependencies." >&2
            exit 1
        fi
    done
    install_code
    restart_and_check
    systemctl is-active guigui.service
    exit 0
fi

if test -n "$key_override"; then
    # Custom files belong to the operator and are never replaced on install.
    check_service_key
elif ! "$python" -I -B -c "$key_check" "$secret" 2>/dev/null; then
    echo "Missing or invalid $provider key file $secret." >&2
    exit 1
fi
if test ! -s dao.sha256; then
    echo "Stage both calculation packages with tools/prepare_dao.py first." >&2
    exit 1
fi
sha256sum -c --quiet dao.sha256
for preview_tool in bwrap prlimit pdfinfo pdftoppm; do
    if ! command -v "$preview_tool" >/dev/null; then
        echo "Missing $preview_tool. On Alibaba Cloud Linux install the signed distribution packages with: dnf install bubblewrap util-linux poppler-utils" >&2
        exit 1
    fi
done
install -d -o root -g root -m 0700 /opt/example-app-tools
install -o root -g root -m 0600 prepare_material_corpus.py material_excerpts.py material_excerpt_index.json /opt/example-app-tools/
/usr/bin/python3 -B check_catalog.py /opt/example-library/evidence_seed.json
getent passwd guigui >/dev/null || useradd --system --home-dir /var/lib/example-app --shell /sbin/nologin guigui
install -d -m 0755 -o root -g root /opt/example-app
install -d -m 0750 -o root -g guigui /etc/example-app
install -d -m 0700 -o guigui -g guigui /var/lib/example-app
knowledge=/opt/example-library
corpus=${GUIGUI_CLASSICS_CORPUS:-/var/lib/example-library/corpus}
corpus_args=()
if test -d "$corpus"; then
    corpus_args=(--corpus-root "$corpus")
elif test -n "${GUIGUI_CLASSICS_CORPUS:-}"; then
    echo "Missing classic texts at $corpus. Check the corpus path before rebuilding the index." >&2
    exit 1
fi
/usr/bin/python3 -B classics_search.py --seed "$knowledge/evidence_seed.json" \
    --universal "$knowledge/universal_sources.json" "${corpus_args[@]}" --output classics.sqlite3
install -o root -g guigui -m 0640 classics.sqlite3 /etc/example-app/.classics.next
mv -f /etc/example-app/.classics.next /etc/example-app/classics.sqlite3
if test -z "$key_override"; then
    install -o root -g guigui -m 0640 "$secret" "$key_file"
fi
check_service_key
install_code
install -m 0644 "${data[@]}" "$app/"
while read -r digest item; do
    install -D -m 0640 -o root -g guigui "$item" "/opt/example-app/$item"
done < dao.sha256
(cd /opt/example-app && sha256sum -c --quiet /dev/stdin) < dao.sha256
if test -s voice-deps.tar; then
    bash ./install-asr.sh
fi
for unit in guigui-island.service guigui-island.timer; do install -m 0644 "$unit" "/etc/systemd/system/$unit"; done
install -o root -g guigui -m 0640 /etc/example-gateway/access.token /etc/example-app/gateway.token
runuser -u guigui -- /usr/bin/python3 -B /opt/example-app/storage.py initialize
if test -d /var/lib/example-app-materials/current; then
    runuser -u guigui -- env GUIGUI_MATERIAL_ROOT=/var/lib/example-app-materials/current /usr/bin/python3 -B /opt/example-app/materials.py index
fi
if test -f owner-account.json; then
    runuser -u guigui -- /usr/bin/python3 -B /opt/example-app/identity.py set-owner < owner-account.json
fi
install -m 0644 guigui.service /etc/systemd/system/guigui.service
if test "$fresh" = yes && test "$provider" = openai; then
    install -d -m 0755 /etc/systemd/system/guigui.service.d
    printf '%s\n' '[Service]' 'Environment=GUIGUI_MODEL_PROVIDER=openai' > /etc/systemd/system/guigui.service.d/provider.conf
fi
systemctl daemon-reload
systemctl enable --now guigui-island.timer
systemctl enable --now guigui.service
restart_and_check
route=/etc/nginx/conf.d/example-app.conf
if test -e "$route"; then cp -p "$route" prior-route.conf; fi
install -m 0644 guigui.conf "$route"
if ! /usr/bin/nginx -t; then
    if test -f prior-route.conf; then install -m 0644 prior-route.conf "$route"; else rm "$route"; fi
    exit 1
fi
/usr/bin/nginx -s reload
systemctl is-active guigui.service
