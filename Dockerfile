# Aucune dépendance à installer : l'image contient seulement Python et le code.
ARG IMAGE_PYTHON=python:3.14-slim
FROM ${IMAGE_PYTHON}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MDC_ADRESSE=0.0.0.0 MDC_RACINE=/hote MDC_DONNEES=/donnees
COPY macdiskcleaner/ /app/macdiskcleaner/
WORKDIR /app
EXPOSE 8765
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8765/sante', timeout=4).read() != b'ok')"]
CMD ["python", "-m", "macdiskcleaner"]
