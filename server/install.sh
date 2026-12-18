#!/usr/bin/env bash
# Run from a 0700 temporary directory on the target server. Supply initial
# administrator credentials and model secret as owner-only files; never pass values on argv.
set -eu
umask 077
cd "$(dirname "$0")"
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
install -d -o root -g root -m 0700 /opt/guigui-tools
install -o root -g root -m 0600 prepare_material_corpus.py material_excerpts.py material_excerpt_index.json /opt/guigui-tools/
/usr/bin/python3 -B check_catalog.py /opt/bazi-knowledge/current/app/evidence_seed.json
getent passwd guigui >/dev/null || useradd --system --home-dir /var/lib/guigui --shell /sbin/nologin guigui
install -d -m 0755 -o root -g root /opt/guigui
install -d -m 0750 -o root -g guigui /etc/guigui
install -d -m 0700 -o guigui -g guigui /var/lib/guigui
knowledge=/opt/bazi-knowledge/current/app
corpus=${GUIGUI_CLASSICS_CORPUS:-/var/lib/bazi-knowledge/guigui-classics}
corpus_args=()
if test -d "$corpus"; then
    corpus_args=(--corpus-root "$corpus")
elif test -n "${GUIGUI_CLASSICS_CORPUS:-}"; then
    echo "Missing classic texts at $corpus. Check the corpus path before rebuilding the index." >&2
    exit 1
fi
/usr/bin/python3 -B classics_search.py --seed "$knowledge/evidence_seed.json" \
    --universal "$knowledge/universal_sources.json" "${corpus_args[@]}" --output classics.sqlite3
install -o root -g guigui -m 0640 classics.sqlite3 /etc/guigui/.classics.next
mv -f /etc/guigui/.classics.next /etc/guigui/classics.sqlite3
for source in server.py chat_images.py advisory.py storage.py identity.py user_insights.py streaming.py usage_meter.py admin_chat.py admin_view.py classics_search.py classics.json \
    chart_questions.py position_verifier.py reading_context.py reading_notes.py luck_periods.py solar_terms.json lunar_months.json shape_context.py shape_knowledge.py shape_knowledge.json \
    lab_birth.py birth-regions.json birth-world.json Birthplace-LICENSE.txt \
    dao_compute.py dao_context.py dao_dialogue.py dao_feedback.py dao_gx.py dao_store.py dao_voice.py dao_yang.py lundao_pair.py dao.css dao.js dao_voice.js \
    lab_api.py lab_store.py lab.html lab.css lab.js materials.py material_preview.py material_works.py material_works.json materials.css materials.js; do
    install -m 0644 "$source" "/opt/guigui/$source"
done
while read -r digest item; do
    install -D -m 0640 -o root -g guigui "$item" "/opt/guigui/$item"
done < dao.sha256
(cd /opt/guigui && sha256sum -c --quiet /dev/stdin) < dao.sha256
if test -s voice-deps.tar; then
    bash ./install-asr.sh
fi
install -m 0644 island_updates.py /opt/guigui/island_updates.py
for unit in guigui-island.service guigui-island.timer; do install -m 0644 "$unit" "/etc/systemd/system/$unit"; done
install -o root -g guigui -m 0640 model.secret /etc/guigui/deepseek.key
install -o root -g guigui -m 0640 /etc/blessed-gateway/api-token /etc/guigui/blessed.token
runuser -u guigui -- /usr/bin/python3 -B /opt/guigui/storage.py initialize
if test -d /var/lib/guigui-materials/current; then
    runuser -u guigui -- env GUIGUI_MATERIAL_ROOT=/var/lib/guigui-materials/current /usr/bin/python3 -B /opt/guigui/materials.py index
fi
if test -f owner-account.json; then
    runuser -u guigui -- /usr/bin/python3 -B /opt/guigui/identity.py set-owner < owner-account.json
fi
install -m 0644 guigui.service /etc/systemd/system/guigui.service
systemctl daemon-reload
systemctl enable --now guigui-island.timer
systemctl enable --now guigui.service
systemctl restart guigui.service
for attempt in {1..20}; do if curl -fsS --max-time 2 http://127.0.0.1:8776/guigui/api/v1/health >/dev/null 2>&1; then break; fi; sleep .5; done
curl -fsS --max-time 5 http://127.0.0.1:8776/guigui/api/v1/health >/dev/null
for lab_path in /guiguillm/ /guiguillm/lab.js /guiguillm/lab.css /guiguillm/dao.css /guiguillm/dao.js /guiguillm/dao_voice.js /guiguillm/materials.js /guiguillm/materials.css; do
    curl -fsS --max-time 5 "http://127.0.0.1:8776$lab_path" >/dev/null
done
route=/www/server/panel/vhost/nginx/extension/8.160.185.134/guigui.conf
if test -e "$route"; then cp -p "$route" prior-route.conf; fi
install -m 0644 guigui.conf "$route"
if ! /usr/bin/nginx -t; then
    if test -f prior-route.conf; then install -m 0644 prior-route.conf "$route"; else rm "$route"; fi
    exit 1
fi
/usr/bin/nginx -s reload
systemctl is-active guigui.service
