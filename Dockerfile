# FileForge — © Nimesh Piyathissa
# Debian trixie: ffmpeg 7.x built with libass, libharfbuzz, libfribidi, libx265, libvpx (VP9) and -display_rotation
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg mediainfo aria2 fonts-dejavu-core fonts-noto-core ca-certificates curl unzip build-essential \
      libraqm0 libfribidi0 libharfbuzz0b \
 && curl -fsSL https://rclone.org/install.sh | bash \
 && apt-get purge -y build-essential unzip \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bot ./bot
COPY scripts ./scripts
# bot fonts for watermarks/subtitles (Noto Sans Sinhala is included; add your own TTF/OTF files to fonts/)
COPY fonts ./fonts

# Pillow's wheels load libraqm/libfribidi at runtime -> correct Sinhala/Tamil shaping for text watermarks.
# (Without them the bot falls back to libass through ffmpeg, which shapes correctly too.)
RUN python -c "from PIL import features; print('Pillow RAQM:', features.check('raqm'))" \
 && ffmpeg -hide_banner -filters | grep -E " (ass|subtitles) " >/dev/null

RUN useradd --create-home --uid 1000 botuser \
 && mkdir -p /app/downloads /app/temp /app/sessions /app/logs /app/config /app/font_cache \
 && chown -R botuser:botuser /app
USER botuser

CMD ["python", "-m", "bot"]
