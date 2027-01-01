FROM python:3.12-slim-bookworm AS packages
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check --target /site -r requirements.txt

FROM python:3.12-slim-bookworm
ENV LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /work
# Prefetch independent packages concurrently through apt, preserving its signed index checks.
RUN apt-get -o Acquire::Retries=3 update
RUN set -eu; \
    packages='xvfb openbox xdotool libreoffice-calc libreoffice-impress fonts-liberation fonts-crosextra-carlito fonts-dejavu-core libxcb-randr0 libxcb-shm0 dbus-x11'; \
    cd /var/cache/apt/archives; \
    apt-get --print-uris -y --no-install-recommends install $packages \
    | awk '/http/ && $2 ~ /[.]deb$/ {split($2, p, "_"); print p[1]}' \
    | xargs -r -n 12 -P 6 apt-get -o Acquire::Retries=3 download; \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends $packages; \
    rm -rf /var/lib/apt/lists/*; mkdir -p /reports
COPY --from=packages /site/ /usr/local/lib/python3.12/site-packages/
