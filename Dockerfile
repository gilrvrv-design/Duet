# Duet end to end, without hardware: the Hub's server and a rig (the firmware's own core,
# built as a PC program on simulated hardware), in one container. Open its port in a
# browser to play a duet. tools/serve_with_rig.py says how they are started.
#
#   docker build -t duet . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY duet
#
# ANTHROPIC_API_KEY is only needed to write new songs with the Songwriter.
FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ make \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv==0.11.32

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src src
RUN uv sync --frozen --no-dev --extra api --extra llm

COPY firmware firmware
COPY tools tools
COPY examples examples
COPY docs/images docs/images
RUN make -s -C firmware build/duet_device

# The commit the system check page shows: fly deploy --build-arg DUET_COMMIT=$(git rev-parse --short HEAD)
ARG DUET_COMMIT=""
ENV DUET_COMMIT=$DUET_COMMIT PORT=8000
EXPOSE 8000
CMD [".venv/bin/python", "tools/serve_with_rig.py"]
