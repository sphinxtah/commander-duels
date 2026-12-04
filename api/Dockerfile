FROM python:3.12.10-slim
WORKDIR /app
COPY requirements.lock pyproject.toml alembic.ini VERSION ./
COPY api ./api
COPY catalog ./catalog
# The Planeswalker roster, the starter decks, the shop's price list and its pack artwork (v0.4.3),
# and since v1.0.3 the sealed catalogue of v1.0.2, which this list had left out: without it the
# shop sold only the price list's packs. tests/test_image_content.py checks that every content
# file the API and the worker read is here, and CI checks the image itself.
COPY content/planeswalkers.json content/starter-decks.json content/starter-deck-prices.json content/pack-prices.json content/pack-art.json content/print-runs.json content/pack-supply.json content/sealed-products.json content/price-estimates.json content/campaign.json content/how-to-play-cards.json ./content/
ENV CD_CONTENT_DIR=/app/content
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps .
# The card image cache and the catalog's bulk files; named volumes mounted here start with this owner.
RUN install -d -o 10001 -g 10001 /var/lib/commander-duels/card-images /var/lib/commander-duels/catalog
USER 10001:10001
EXPOSE 8000
# The API resolves client addresses itself, from CD_TRUSTED_PROXIES only.
# WebSocket messages are small JSON commands; 64 KiB is plenty.
CMD ["uvicorn", "api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--ws-max-size", "65536"]
