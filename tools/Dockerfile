# The `backup` and `restore` services: the Postgres image (pg_dump / pg_restore must match the server's version) plus
# the two scripts, so a release needs no files next to the compose file. Published as ghcr.io/<owner>/arthascope-tools
# with the same tags as the app image. Pinned by digest (the tag is kept for reading); Dependabot proposes updates.
FROM pgvector/pgvector:pg19@sha256:982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837

LABEL org.opencontainers.image.title="ArthaScope tools" \
      org.opencontainers.image.description="Database dump and restore helpers for ArthaScope" \
      org.opencontainers.image.licenses="MIT"

# Debian security fixes newer than the pinned base image. The server's entrypoint helper (gosu, a Go binary that
# scanners flag for its old standard library) is only used to start Postgres, which this image never does.
RUN apt-get update \
    && apt-get -y --no-install-recommends upgrade \
    && rm -rf /var/lib/apt/lists/* /usr/local/bin/gosu

COPY backup-sidecar.sh restore-apply.sh /opt/arthascope/
CMD ["sh", "/opt/arthascope/backup-sidecar.sh"]
