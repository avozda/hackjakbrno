# IRIS for Health (FHIR R4 + SQL) for Railway. Same version as the kit's local container.
# The FHIR endpoint and Kitchen.* tables are created at runtime by the api's pre-deploy
# step (app/scripts/bootstrap_iris.py), so they land on the /durable volume.
FROM intersystems/irishealth-community:2026.3

# Set as a Railway service variable; Railway passes it as a build argument.
ARG IRIS_PASSWORD

USER root
RUN mkdir -p /durable && chown irisowner:irisowner /durable
USER irisowner

COPY --chown=irisowner:irisowner merge.cpf /tmp/merge.cpf
COPY --chown=irisowner:irisowner set_password.script /tmp/set_password.script

# Enable the CallIn service (native API from Python) and replace the default SYS password for
# the predefined login accounts. Done at build time; durable %SYS copies it on first start.
RUN test -n "$IRIS_PASSWORD" || (echo "IRIS_PASSWORD build arg is required" >&2; exit 1) && \
    iris start IRIS && \
    iris merge IRIS /tmp/merge.cpf && \
    sed "s|@PASSWORD@|$IRIS_PASSWORD|" /tmp/set_password.script | iris session IRIS -U %SYS && \
    iris stop IRIS quietly && \
    rm /tmp/set_password.script /tmp/merge.cpf

# Durable %SYS: on first start IRIS copies its data directory into /durable/iris (a
# subdirectory, because the volume root holds lost+found and must not be used directly).
# Set only now: during the build-time `iris start` above it must still be unset.
ENV ISC_DATA_DIRECTORY=/durable/iris

# Starts as root only to chown the Railway volume, then runs IRIS as irisowner.
USER root
COPY --chmod=755 entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]

EXPOSE 1972 52773
