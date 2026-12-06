# Gedeelde shell voor de workflows release.yml en image.yml: inloggen op
# ghcr.io, de versie uit een tag halen en labels van een image lezen. Zo
# staat deze logica op één plek. Zie docs/release.md.
#
# Inlezen in een stap na 'Code ophalen':
#   source tools/ghcr.sh
# Verwacht in de omgeving: GH_TOKEN, GITHUB_ACTOR en RUNNER_TEMP (op GitHub
# altijd gezet), en TAG voor version_from_tag.

GHCR_TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ghcr_login() {
  echo "$GH_TOKEN" | docker login ghcr.io --username "$GITHUB_ACTOR" --password-stdin
}

# Zet VERSION uit TAG (vX.Y.Z); een andere vorm: ::error:: en de stap stopt.
version_from_tag() {
  if ! [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "::error::Tag '$TAG' heeft niet de vorm vX.Y.Z"
    exit 1
  fi
  VERSION="${TAG#v}"
}

# image_label REF LABEL [toegang]: leest een label van een image op ghcr.io
# in $label (code 0). Code 1 als het image er niet is, maar alleen bij een
# melding die dat echt zegt; met 'toegang' tellen ook meldingen over toegang
# mee, want bij de eerste release bestaat het package nog niet (zonder
# leesrecht kan de workflow ook niet pushen). Elke andere fout, zoals een
# storing bij GHCR: ::error:: en de stap stopt.
image_label() {
  local ref="$1" name="$2" absent=": not found|manifest unknown|name unknown"
  [ "${3:-}" = toegang ] && absent="$absent|denied|unauthorized|forbidden"
  label=""
  # stderr apart: een waarschuwing van imagetools hoort niet in de JSON
  if docker buildx imagetools inspect "$ref" --format '{{json .Image}}' \
      > "$RUNNER_TEMP/image.json" 2> "$RUNNER_TEMP/inspect.err"; then
    if ! label="$(python3 -B "$GHCR_TOOLS/release_tags.py" label "$name" < "$RUNNER_TEMP/image.json")"; then
      echo "::error::$ref bestaat, maar het label $name is niet te lezen"
      exit 1
    fi
    return 0
  fi
  if grep -qiE "$absent" "$RUNNER_TEMP/inspect.err"; then
    return 1
  fi
  echo "::error::Kan $ref niet lezen: $(tail -n 1 "$RUNNER_TEMP/inspect.err")"
  cat "$RUNNER_TEMP/inspect.err"
  exit 1
}
