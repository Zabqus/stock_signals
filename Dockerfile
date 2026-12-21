FROM python:3.11-slim

LABEL org.opencontainers.image.title="stock_signals" \
      org.opencontainers.image.description="Skaner sygnałów rynku akcji USA z alertami Telegram" \
      org.opencontainers.image.source="https://github.com/Zabqus/stock_signals"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STOCK_SIGNALS_HOME=/app

WORKDIR /app

# najpierw zależności (warstwa cache'owana, dopóki nie zmienisz pyproject.toml)
COPY pyproject.toml ./
COPY src ./src
RUN pip install ".[dashboard]"

COPY dashboard ./dashboard
COPY .streamlit ./.streamlit
COPY config ./config.default

# Domyślna konfiguracja trafia do /app/config przy pierwszym starcie (jeśli wolumen jest pusty),
# więc możesz edytować settings.yaml / watchlist.yaml na hoście bez przebudowy obrazu.
RUN printf '#!/bin/sh\nset -e\nmkdir -p /app/config /app/data\nfor f in /app/config.default/*; do\n  [ -e "/app/config/$(basename "$f")" ] || cp "$f" /app/config/\ndone\nexec "$@"\n' \
    > /usr/local/bin/entrypoint.sh && chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["entrypoint.sh"]
CMD ["python", "-m", "stock_signals", "daemon"]
