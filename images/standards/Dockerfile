FROM python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

ARG TARGETARCH
COPY runtime.lock.json verify_runtime.py /tmp/bijux-runtime/
COPY apks/${TARGETARCH}/ /tmp/bijux-runtime/apks/${TARGETARCH}/
RUN python -I /tmp/bijux-runtime/verify_runtime.py --directory /tmp/bijux-runtime --architecture "$TARGETARCH" \
    && apk add --no-network --repositories-file /dev/null --upgrade /tmp/bijux-runtime/apks/"$TARGETARCH"/*.apk \
    && python -I /tmp/bijux-runtime/verify_runtime.py --directory /tmp/bijux-runtime --architecture "$TARGETARCH" --installed \
    && python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip /tmp/bijux-runtime

LABEL org.opencontainers.image.title="bijux-std standards interface" \
      org.opencontainers.image.source="https://github.com/bijux/bijux-std" \
      org.opencontainers.image.revision="@BIJUX_STD_REVISION@" \
      org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.licenses="MIT" \
      io.bijux.interface="1"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/nonexistent
COPY --chown=65532:65532 source/ /opt/bijux-std/source/
COPY --chown=65532:65532 source.pack context.json entrypoint.py /opt/bijux-std/
COPY source/LICENSE source/NOTICE /usr/share/licenses/bijux-std/
WORKDIR /work
USER 65532:65532
ENTRYPOINT ["python", "-I", "/opt/bijux-std/entrypoint.py"]
CMD ["version"]
