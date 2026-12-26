FROM python:3.12-slim

# Bibliothèque standard uniquement : aucune dépendance pip à installer.
WORKDIR /app
COPY app/ ./app/
COPY main.py ./main.py
COPY config/ ./config/

RUN useradd --system --no-create-home kidsshorts \
    && mkdir -p /app/data \
    && chown -R kidsshorts:kidsshorts /app
USER kidsshorts

# HOST 0.0.0.0 partout en conteneur. PORT n'est PAS figé ici : Render
# fournit PORT (défaut 10000) et le code l'écoute ; en local le code
# retombe sur 8080 (docker-compose fixe explicitement 8080).
# Aucun VOLUME : sur Render gratuit le système de fichiers est éphémère
# (catalogue en mémoire, disque best-effort) ; en local, docker-compose
# monte ./data si on veut la persistance.
ENV HOST=0.0.0.0 \
    DATA_DIR=/app/data \
    CONFIG_DIR=/app/config
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8080')+'/health', timeout=4)"

CMD ["python3", "main.py"]
