#!/usr/bin/env bash
# Bouwt het Docker-image van FinApp en controleert het. Draait bij elke pull
# request op GitHub (job Docker in .github/workflows/controle.yml) en kan ook
# met de hand, bijvoorbeeld op een NAS via SSH:
#
#   sudo bash tools/docker_check.sh
#
# Het script raakt een bestaande FinApp-installatie en andere containers niet:
# - eigen namen (finapp-check-...), en alleen containers die het zelf heeft
#   aangemaakt worden verwijderd (via hun ID uit --cidfile);
# - de testcontainers draaien zonder netwerk (--network none) en openen geen
#   poort;
# - het koppelt nooit een bestaande map, alleen een tijdelijke map;
# - het schrijft niets in deze map (python3 -B: geen __pycache__).
# Na afloop zijn de testcontainers met hun anonieme volume, het gebouwde
# image en de tijdelijke map weg. Wat blijft: het basisimage python:3.12-slim
# en de bouwcache van Docker, die ook nodig zijn voor het echte image. Lukt
# het opruimen niet, dan meldt het script wat er is blijven staan.
set -euo pipefail
cd "$(dirname "$0")/.."

ID="finapp-check-$$-$RANDOM"
IMAGE="$ID:test"
LEGACY="$ID:legacy"
WORK="$(mktemp -d)"

cleanup() {
    local left=()
    # -v: ook het anonieme volume voor /data van deze testcontainers;
    # gekoppelde mappen en benoemde volumes blijven staan
    for cid in "$WORK"/*.cid; do
        [ -s "$cid" ] || continue
        docker rm -f -v "$(cat "$cid")" >/dev/null 2>&1 || left+=("container $(cat "$cid")")
    done
    for img in "$IMAGE" "$LEGACY"; do
        if docker image inspect "$img" >/dev/null 2>&1; then
            docker image rm -f "$img" >/dev/null 2>&1 || left+=("image $img")
        fi
    done
    chmod -R u+rwx "$WORK" 2>/dev/null || true
    rm -rf "$WORK" || left+=("map $WORK")
    if [ "${#left[@]}" -gt 0 ]; then
        echo "LET OP: niet opgeruimd:" >&2
        printf '  %s\n' "${left[@]}" >&2
    fi
}
trap cleanup EXIT

fail() { echo "FOUT: $*" >&2; exit 1; }
ok() { echo "ok:   $*"; }

# Start een testcontainer zonder netwerk; het ID gaat via --cidfile naar de
# tijdelijke map, ook als de container daarna niet start.
start() {
    local tag="$1"; shift
    docker run --detach --network none --cidfile "$WORK/$tag.cid" --name "$ID-$tag" "$@" "$IMAGE" >/dev/null
}

# Wacht tot een container gezond is; stopt met een fout als hij stopt of na 90 s.
wait_healthy() {
    local name="$1" status=""
    for _ in $(seq 1 45); do
        status="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}geen-healthcheck{{end}}' "$name")"
        case "$status" in
            "running healthy") return 0 ;;
            *geen-healthcheck) fail "het image heeft geen HEALTHCHECK" ;;
            exited*|dead*) docker logs "$name" >&2 || true; fail "$name stopte: $status" ;;
        esac
        sleep 2
    done
    docker logs "$name" >&2 || true
    fail "$name werd niet gezond binnen 90 seconden ($status)"
}

# Precies de codebestanden uit app/ (dezelfde regels als de codehash), de
# licentie apart, geen gegevens. Een ontbrekend bestand valt zo ook op een
# systeem zonder python3 op.
expected="$(find app \( -name '.*' -o -name '@*' -o -name '#*' -o -name __pycache__ \) -prune -o \
    -type f \( -name '*.py' -o -name '*.html' -o -name '*.js' -o -name '*.css' -o -name '*.svg' \) -print \
    | sed 's|^app/|/app/|' | sort)"
check_files() {
    local image="$1" files
    files="$(docker run --rm --network none --entrypoint find "$image" /app -type f | sort)"
    if [ "$files" != "$expected" ]; then
        echo "verwacht:" >&2; echo "$expected" >&2
        echo "in het image ($image):" >&2; echo "$files" >&2
        fail "de bestanden in /app wijken af van de codebestanden in app/"
    fi
    docker run --rm --network none --entrypoint test "$image" -f /usr/share/doc/finapp/LICENSE \
        || fail "LICENSE ontbreekt"
    # leesbaar voor iedereen, schrijfbaar voor niemand behalve root
    local wrong
    wrong="$(docker run --rm --network none --entrypoint find "$image" /app /usr/share/doc/finapp \
        \( -perm -g+w -o -perm -o+w -o ! -perm -o+r \) -print)"
    [ -z "$wrong" ] || fail "verkeerde rechten in het image:"$'\n'"$wrong"
    echo "$(wc -l <<<"$files" | tr -d ' ')"
}

echo "Image bouwen ..."
docker build --quiet --force-rm --tag "$IMAGE" . >/dev/null
ok "image gebouwd"

# 1. Inhoud.
n="$(check_files "$IMAGE")"
ok "/app bevat precies de codebestanden ($n), leesbaar, niet schrijfbaar; LICENSE staat apart"

# 1b. Ook met de oudere builder van Docker (zoals op een Synology): die
#     verwerkt .dockerignore en COPY soms anders dan BuildKit.
if DOCKER_BUILDKIT=0 docker build --quiet --force-rm --tag "$LEGACY" . >/dev/null 2>"$WORK/legacy.err"; then
    n="$(check_files "$LEGACY")"
    ok "ook met de oudere builder: precies de codebestanden ($n)"
else
    if grep -qi 'legacy builder' "$WORK/legacy.err" && grep -qi 'removed\|not supported\|no longer' "$WORK/legacy.err"; then
        echo "over: de oudere builder is hier niet beschikbaar; controle 1b overgeslagen"
    else
        cat "$WORK/legacy.err" >&2
        fail "bouwen met de oudere builder mislukte"
    fi
fi

# 2. Niet als root.
uid="$(docker run --rm --network none --entrypoint id "$IMAGE" -u)"
[ "$uid" != "0" ] || fail "het image draait als root"
ok "draait als gebruiker $uid"

# 3. Start zonder gekoppelde map, met alleen-lezen bestandssysteem en een
#    wachtwoord: de healthcheck krijgt 401 en moet dat als gezond zien.
start a --read-only --tmpfs /tmp --health-interval 2s --env FINAPP_PASSWORD=controle
wait_healthy "$ID-a"
logs="$(docker logs "$ID-a" 2>&1)"
grep -q '^FinApp .*, codehash ' <<<"$logs" || fail "geen regel met versie en codehash bij het starten"
grep -q 'Database: /data/finapp.db' <<<"$logs" || fail "database niet in /data"
ok "start zonder gekoppelde map, alleen-lezen, met wachtwoord: gezond"

# De codehash in het image moet gelijk zijn aan die van de code hier: dan
# zit er niets anders in en niets ontbreekt. -B: geen __pycache__ hier.
if command -v python3 >/dev/null 2>&1; then
    expected="$(python3 -B -c 'import sys; sys.path.insert(0, "app"); import version; print(version.code_hash())')"
    actual="$(sed -n 's/^FinApp .*, codehash //p' <<<"$logs" | head -n 1)"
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
start b --read-only --tmpfs /tmp --user 4321:4321 --volume "$WORK/data:/data" \
    --health-interval 2s --env FINAPP_PORT=8123 --env FINAPP_NO_PASSWORD=1
wait_healthy "$ID-b"
[ -f "$WORK/data/finapp.db" ] || fail "geen database in de gekoppelde map"
ok "andere gebruiker, gekoppelde map, poort 8123: gezond, database in de map"

# 5. Een gekoppelde map zonder schrijfrechten: FinApp moet stoppen met een
#    duidelijke melding, en in een container geen commando met een letterlijk
#    pad noemen (dat pad bestaat alleen in de container). Eerst nagaan of dit
#    systeem rechten op gekoppelde mappen afdwingt; alleen als dat niet zo is,
#    mag de controle worden overgeslagen. Anders is een container die blijft
#    draaien een fout: dan werkt de schrijfproef niet meer.
mkdir "$WORK/alleen-lezen"
chmod 555 "$WORK/alleen-lezen"
if docker run --rm --network none --volume "$WORK/alleen-lezen:/data" --entrypoint touch "$IMAGE" /data/proef >/dev/null 2>&1; then
    echo "over: dit systeem dwingt rechten op gekoppelde mappen niet af; controle 5 overgeslagen"
else
    start c --volume "$WORK/alleen-lezen:/data" --env FINAPP_NO_PASSWORD=1
    state=""
    for _ in $(seq 1 30); do
        state="$(docker inspect -f '{{.State.Status}}' "$ID-c")"
        [ "$state" = "exited" ] && break
        sleep 1
    done
    logs_c="$(docker logs "$ID-c" 2>&1)"
    [ "$state" = "exited" ] || { echo "$logs_c" >&2; fail "FinApp draait door op een map zonder schrijfrechten: de schrijfproef werkt niet"; }
    grep -q 'niet schrijfbaar' <<<"$logs_c" || { echo "$logs_c" >&2; fail "melding over schrijfrechten ontbreekt"; }
    grep -q 'gekoppeld' <<<"$logs_c" || { echo "$logs_c" >&2; fail "melding noemt de gekoppelde map niet"; }
    if grep -q 'chown' <<<"$logs_c"; then echo "$logs_c" >&2; fail "melding noemt een chown-commando met een pad uit de container"; fi
    ok "map zonder schrijfrechten: stopt met een duidelijke melding, zonder chown op een pad uit de container"
fi

echo "Alle controles geslaagd."
