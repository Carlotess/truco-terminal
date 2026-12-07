# Servidor dedicado del truco: solo el servidor (sin pantalla, sin audio, sin imágenes).
#   docker compose up -d          (ver compose.yaml y la sección del README)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# usuario sin privilegios y sin shell de login
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin truco

WORKDIR /app
# solo los cuatro módulos que usa el servidor (motor, protocolo, WebSocket y servidor)
COPY --chown=root:root --chmod=0444 truco_motor.py truco_red.py truco_ws.py truco_servidor.py ./

USER truco
EXPOSE 4747/tcp

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["python3", "truco_servidor.py", "--chequear"]

ENTRYPOINT ["python3", "truco_servidor.py"]
CMD ["--host", "0.0.0.0", "--puerto", "4747", "--max-salas", "50"]
