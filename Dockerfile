# FinApp als kant-en-klaar image. Zie docs/plans/2026-12-05-releases-en-docker.md.
#
# Alleen de standaardbibliotheek van Python: het image is python:3.12-slim
# plus de map app/. Geen gegevens: de database staat in het volume /data.
#
# Het basisimage staat vast op de digest van de index voor alle platforms
# (amd64, arm64, ...), opgehaald met
#   docker buildx imagetools inspect python:3.12-slim
# Bijwerken is een bewuste wijziging in een pull request.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Gevuld door .github/workflows/image.yml (aangeroepen door release.yml en
# dev.yml); lokaal bouwen kan zonder, dan is de versie 'dev'.
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="FinApp" \
      org.opencontainers.image.description="Lokaal overzicht van je financiën" \
      org.opencontainers.image.source="https://github.com/RobTolboom/FinApp" \
      org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

ENV FINAPP_DB=/data/finapp.db \
    FINAPP_HOST=0.0.0.0 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Welke build dit is, voor de app: wijkt de versie af van app/version.py
# (zoals 'dev' bij het image :dev of bij zelf bouwen), dan toont de app
# "ontwikkelversie" met de commit. Telt niet mee in de codehash.
ENV FINAPP_BUILD_VERSION="${VERSION}" \
    FINAPP_BUILD_REVISION="${REVISION}"

# Een gewone gebruiker (UID/GID 1000). Met `user:` in docker-compose.yml kies
# je een andere, bijvoorbeeld je eigen gebruiker op een Synology. /data is
# van finapp, zodat ook een container zonder gekoppelde map kan schrijven.
RUN groupadd --gid 1000 finapp \
    && useradd --uid 1000 --gid finapp --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin finapp \
    && mkdir /data \
    && chown finapp:finapp /data

# Precies de codebestanden, net als de codehash (app/version.py): een kopie
# van de database of een bankexport in app/ komt zo nooit in het image. Met
# gewone COPY-regels in plaats van uitzonderingen in .dockerignore, omdat de
# oudere builder van Docker (zoals op een Synology) een map met alleen een
# uitzondering als 'app/**/*.js' overslaat. Komt er een map in app/ bij, dan
# hoort die hier; tools/docker_check.sh vergelijkt de lijst met bestanden.
COPY LICENSE /usr/share/doc/finapp/LICENSE
COPY app/*.py /app/
COPY app/static/*.html app/static/*.js app/static/*.css app/static/*.svg /app/static/
# COPY neemt de rechten van de bestanden in de checkout over; die hangen af
# van de umask en ACL's daar. Vast zetten: iedereen mag lezen, niemand
# behalve root mag schrijven, ook niet finapp of een gekozen gebruiker.
# (COPY --chmod kent de oudere builder van Docker niet.)
RUN chmod -R u=rwX,go=rX /app /usr/share/doc/finapp
WORKDIR /app

VOLUME /data
EXPOSE 8765
USER finapp

# Gezond zodra de app de startpagina geeft (200), of 401 als er een
# wachtwoord is; een ander antwoord (bijvoorbeeld 404 als de schermen
# ontbreken) of geen verbinding is ongezond. Met Python zelf (er zit geen curl in het image) en
# met http.client rechtstreeks, zodat een HTTP_PROXY in de omgeving niet
# meedoet: een foutmelding van een proxy zou anders als gezond tellen.
# 127.0.0.1 komt langs de controle op host en privé-adres. Kies een andere
# poort met FINAPP_PORT, niet met --port in een eigen command: de healthcheck
# leest alleen FINAPP_PORT.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import http.client, os, sys\nc = http.client.HTTPConnection('127.0.0.1', int(os.environ.get('FINAPP_PORT') or 8765), timeout=4)\nc.request('GET', '/')\nsys.exit(0 if c.getresponse().status in (200, 401) else 1)"]

CMD ["python", "app.py", "--no-browser"]
