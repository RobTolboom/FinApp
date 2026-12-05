#!/usr/bin/env bash
# Bouwt het Docker-image van FinApp en controleert het. Draait bij elke pull
# request op GitHub (job Docker in .github/workflows/controle.yml) en kan ook
# met de hand, bijvoorbeeld op een NAS via SSH:
#
#   sudo bash tools/docker_check.sh
#
# Het script raakt een bestaande FinApp-installatie niet: het gebruikt eigen
# namen (finapp-check-...), opent geen poort, koppelt nooit een bestaande map
# data/ en werkt alleen met een tijdelijke map. Aan het eind ruimt het alles
# op wat het zelf heeft gemaakt.
set -euo pipefail
cd "$(dirname "$0")/.."

ID="finapp-check-$$-$RANDOM"
IMAGE="$ID:test"
WORK="$(mktemp -d)"
CONTAINERS=()

cleanup() {
    # -v: ook het anonieme volume voor /data van deze testcontainers;
    # gekoppelde mappen en benoemde volumes blijven staan
    for c in "${CONTAINERS[@]+"${CONTAINERS[@]}"}"; do docker rm -f -v "$c" >/dev/null 2>&1 || true; done
    docker image rm -f "$IMAGE" >/dev/null 2>&1 || true
    chmod -R u+rwx "$WORK" 2>/dev/null || true
    rm -rf "$WORK"
}
trap cleanup EXIT

fail() { echo "FOUT: $*" >&2; exit 1; }
ok() { echo "ok:   $*"; }

# Wacht tot een container gezond is; stopt met een fout als hij stopt of na 90 s.
wait_healthy() {
    local name="$1" status
    for _ in $(seq 1 45); do
        status="$(docker inspect -f '{{.State.Status}} {{.State.Health.Status}}' "$name")"
        case "$status" in
            "running healthy") return 0 ;;
            exited*|dead*) docker logs "$name" >&2 || true; fail "$name stopte: $status" ;;
        esac
        sleep 2
    done
    docker logs "$name" >&2 || true
    fail "$name werd niet gezond binnen 90 seconden ($status)"
}

echo "Image bouwen ..."
docker build --quiet --tag "$IMAGE" . >/dev/null
ok "image gebouwd"

# 1. Inhoud: alleen code in /app, de licentie apart, geen gegevens.
files="$(docker run --rm --entrypoint find "$IMAGE" /app -type f | sort)"
unexpected="$(printf '%s\n' "$files" | grep -vE '^/app/.+\.(py|html|js|css)$' || true)"
[ -z "$unexpected" ] || fail "onverwachte bestanden in /app:"$'\n'"$unexpected"
printf '%s\n' "$files" | grep -qx '/app/app.py' || fail "/app/app.py ontbreekt"
docker run --rm --entrypoint test "$IMAGE" -f /usr/share/doc/finapp/LICENSE || fail "LICENSE ontbreekt"
ok "/app bevat alleen code ($(printf '%s\n' "$files" | wc -l | tr -d ' ') bestanden), LICENSE staat apart"

# 2. Niet als root.
uid="$(docker run --rm --entrypoint id "$IMAGE" -u)"
[ "$uid" != "0" ] || fail "het image draait als root"
ok "draait als gebruiker $uid"

# 3. Start zonder gekoppelde map, met alleen-lezen bestandssysteem en een
#    wachtwoord: de healthcheck krijgt 401 en moet dat als gezond zien.
docker run --detach --name "$ID-a" --read-only --tmpfs /tmp \
    --health-interval 2s --env FINAPP_PASSWORD=controle "$IMAGE" >/dev/null
CONTAINERS+=("$ID-a")
wait_healthy "$ID-a"
logs="$(docker logs "$ID-a" 2>&1)"
printf '%s\n' "$logs" | grep -q '^FinApp .*, codehash ' || fail "geen regel met versie en codehash bij het starten"
printf '%s\n' "$logs" | grep -q 'Database: /data/finapp.db' || fail "database niet in /data"
ok "start zonder gekoppelde map, alleen-lezen, met wachtwoord: gezond"

# De codehash in het image moet gelijk zijn aan die van de code hier: dan
# zit er niets anders in en niets ontbreekt.
if command -v python3 >/dev/null 2>&1; then
    expected="$(python3 -c 'import sys; sys.path.insert(0, "app"); import version; print(version.code_hash())')"
    actual="$(printf '%s\n' "$logs" | sed -n 's/^FinApp .*, codehash //p' | head -n 1)"
    [ "$actual" = "$expected" ] || fail "codehash in het image ($actual) wijkt af van de code hier ($expected)"
    ok "codehash gelijk aan de code hier ($actual)"
else
    echo "over: codehash niet vergeleken (geen python3 op dit systeem)"
fi

# 4. Een andere gebruiker zonder eigen regel in het image (zoals 1026:100 op
#    een Synology), een gekoppelde map en een andere poort: de healthcheck
#    volgt FINAPP_PORT.
mkdir "$WORK/data"
chmod 777 "$WORK/data"
docker run --detach --name "$ID-b" --read-only --tmpfs /tmp --user 4321:4321 \
    --volume "$WORK/data:/data" --health-interval 2s \
    --env FINAPP_PORT=8123 --env FINAPP_NO_PASSWORD=1 "$IMAGE" >/dev/null
CONTAINERS+=("$ID-b")
wait_healthy "$ID-b"
[ -f "$WORK/data/finapp.db" ] || fail "geen database in de gekoppelde map"
ok "andere gebruiker, gekoppelde map, poort 8123: gezond, database in de map"

# 5. Een gekoppelde map zonder schrijfrechten: FinApp moet stoppen met een
#    duidelijke melding, niet starten en later fouten geven.
mkdir "$WORK/alleen-lezen"
chmod 555 "$WORK/alleen-lezen"
docker run --detach --name "$ID-c" --volume "$WORK/alleen-lezen:/data" \
    --env FINAPP_NO_PASSWORD=1 "$IMAGE" >/dev/null
CONTAINERS+=("$ID-c")
state=""
for _ in $(seq 1 30); do
    state="$(docker inspect -f '{{.State.Status}}' "$ID-c")"
    [ "$state" = "exited" ] && break
    sleep 1
done
if [ "$state" = "exited" ]; then
    docker logs "$ID-c" 2>&1 | grep -q 'niet schrijfbaar' || { docker logs "$ID-c" >&2; fail "melding over schrijfrechten ontbreekt"; }
    ok "map zonder schrijfrechten: stopt met een duidelijke melding"
else
    echo "over: dit systeem dwingt rechten op gekoppelde mappen niet af; controle 5 overgeslagen"
fi

echo "Alle controles geslaagd."
