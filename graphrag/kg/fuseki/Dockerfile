# Immutable knowledge-graph image: one image tag = one data release.
#
#   docker build -f kg/fuseki/Dockerfile --build-arg RELEASE=<id> -t rcnum-kg:<id> .
#
# Stage 1 bulk-loads the release N-Quads into a TDB2 database offline
# (tdb2.tdbloader: much faster and safer than HTTP uploads into a live server).
# Stage 2 copies the finished database into a clean Fuseki image.
# Rolling back = running the previous image tag.

ARG FUSEKI_IMAGE=stain/jena-fuseki:5.1.0

FROM ${FUSEKI_IMAGE} AS loader
ARG RELEASE
RUN test -n "${RELEASE}" || (echo "--build-arg RELEASE=<release id> is required" && exit 1)
COPY build/releases/${RELEASE}/kg.nq.gz /staging/kg.nq.gz
USER root
RUN mkdir -p /fuseki-db && chown fuseki:fuseki /fuseki-db
USER fuseki
RUN java -Xmx2g -cp /jena-fuseki/fuseki-server.jar tdb2.tdbloader \
        --loc /fuseki-db/rcnum /staging/kg.nq.gz \
 && java -cp /jena-fuseki/fuseki-server.jar tdb2.tdbstats --loc /fuseki-db/rcnum > /tmp/stats.opt \
 && mv /tmp/stats.opt /fuseki-db/rcnum/Data-0001/stats.opt

FROM ${FUSEKI_IMAGE}
ARG RELEASE
LABEL org.opencontainers.image.title="rcnum-kg" \
      org.opencontainers.image.description="RCnum knowledge graph (read-only SPARQL endpoint)" \
      org.opencontainers.image.version="${RELEASE}"
ENV KG_RELEASE=${RELEASE} \
    JVM_ARGS="-Xmx1g"
COPY --from=loader --chown=fuseki:fuseki /fuseki-db /fuseki-db
COPY kg/fuseki/config.ttl /fuseki-config/config.ttl
COPY build/releases/${RELEASE}/release.json /fuseki-config/release.json
USER fuseki

EXPOSE 3030
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
  CMD curl -fsS "http://localhost:3030/rcnum/sparql?query=ASK%7B%7D" > /dev/null || exit 1

# Bypass the base image entrypoint (it manages a writable admin setup we do not use).
ENTRYPOINT ["/sbin/tini", "--"]
CMD ["sh", "-c", "exec /jena-fuseki/fuseki-server --config=/fuseki-config/config.ttl"]
