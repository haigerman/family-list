FROM python:3.13-slim

# DejaVu für die PDFs (Umlaute, €, ✔); „extra“ bringt die Kursivschnitte
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-dejavu-extra \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY familylist_wrapper ./familylist_wrapper

RUN useradd --system --uid 10001 wrapper
USER wrapper

ENV PORT=8000 \
    FONT_DIR=/usr/share/fonts/truetype/dejavu \
    PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["python", "-m", "familylist_wrapper"]
