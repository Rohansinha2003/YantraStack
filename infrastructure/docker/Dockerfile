# YantraStack in a container: the runtime with its drivers, the API and Studio. For trying it out, for tests, and for a
# hub on a server. A robot is better served by the system image or the installer (docs/operating-system.md).
#
#   docker build -f infrastructure/docker/Dockerfile -t yantrastack .
#
# Base images are fixed by their digests, npm packages by package-lock.json and Python packages by the hashes in
# os/images/locks. Only the packages of Ubuntu are the newest ones of the day.

FROM node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214 AS studio
WORKDIR /src
COPY package.json package-lock.json ./
COPY sdk/typescript/package.json sdk/typescript/
COPY apps/studio/package.json apps/studio/
RUN npm ci --no-audit --no-fund
COPY sdk/typescript sdk/typescript
COPY apps/studio apps/studio
# The developer console shows the example programs.
COPY examples/console examples/console
COPY sdk/cpp/examples sdk/cpp/examples
RUN npm run build --workspace sdk/typescript && npm run build --workspace apps/studio

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS programs
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends g++ cmake ninja-build libsqlite3-dev
WORKDIR /src
COPY CMakeLists.txt ./
COPY third_party third_party
COPY core core
COPY firmware firmware
COPY sdk/cpp sdk/cpp
COPY scripts/build.sh scripts/
RUN scripts/build.sh release yantrad yantra-micro-host && strip build/release/yantrad build/release/firmware/host/yantra-micro-host

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS python
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends python3 python3-venv
WORKDIR /src
RUN python3 -m venv /opt/yantrastack/python
COPY os/images/locks/linux.txt locked.txt
RUN /opt/yantrastack/python/bin/pip install --quiet --no-cache-dir --require-hashes --no-deps --only-binary :all: -r locked.txt
COPY pyproject.toml README.md ./
COPY packages/schemas packages/schemas
COPY sdk/python sdk/python
COPY services/api services/api
COPY simulation/mujoco simulation/mujoco
COPY ai/yantra_ai ai/yantra_ai
RUN /opt/yantrastack/python/bin/pip install --quiet --no-cache-dir --no-deps .

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
RUN apt-get update -q \
  && DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends python3 libsqlite3-0 bubblewrap libosmesa6 ca-certificates \
  && rm -rf /var/lib/apt/lists/* \
  && useradd --system --uid 10001 --user-group --home-dir /var/lib/yantrastack --shell /usr/sbin/nologin yantra \
  && install -d -o yantra -g yantra -m 700 /var/lib/yantrastack
WORKDIR /opt/yantrastack
COPY --from=python /opt/yantrastack/python python
COPY --from=programs /src/build/release/yantrad /src/build/release/firmware/host/yantra-micro-host bin/
COPY --from=studio /src/apps/studio/out share/studio
COPY drivers drivers
COPY ai/model-registry ai/model-registry
COPY examples examples
COPY docs docs
COPY LICENSE ./
COPY infrastructure/docker/entrypoint bin/entrypoint
ENV PATH=/opt/yantrastack/python/bin:/opt/yantrastack/bin:/usr/bin:/bin YANTRA_HOME=/var/lib/yantrastack LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
USER yantra
VOLUME /var/lib/yantrastack
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=1s CMD ["entrypoint", "healthy"]
ENTRYPOINT ["entrypoint"]
