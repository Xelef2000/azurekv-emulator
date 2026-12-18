FROM python:3.13-slim
ARG SOURCE_URL=https://github.com/Xelef2000/azurekv-emulator
LABEL org.opencontainers.image.title="azurekv-emulator" \
      org.opencontainers.image.description="Development-only Azure Key Vault emulator for OpenBao; never use for production secrets" \
      org.opencontainers.image.source=$SOURCE_URL
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && \
    groupadd --gid 10001 emulator && \
    useradd --uid 10001 --gid emulator --no-create-home emulator && \
    mkdir /data && chown emulator:emulator /data
USER 10001:10001
EXPOSE 8443 8081
VOLUME ["/data"]
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health', timeout=2)"
ENTRYPOINT ["azurekv-emulator", "--host", "0.0.0.0", "--state-dir", "/data"]
