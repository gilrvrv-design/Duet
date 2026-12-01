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

# The release: the commit this image is built from and when, which every page's status
# bar shows (duet.studio.release). Fly's GitHub deploy builds from a checkout but passes no
# build argument, and Fly's machines know their image only by a deployment id, not a
# commit. So the build reads the commit from the checkout itself: .dockerignore keeps out
# .git but for the files that name HEAD's commit (.git/HEAD, the branch refs,
# packed-refs), and duet.studio.release reads them, without git, into
# src/duet/studio/_release.json with the build time. ".gi[t]" matches nothing in a context
# without them (an export, a worktree's .git file): the commit is then unknown, unless
# given: --build-arg DUET_COMMIT=<sha>.
COPY .gi[t] /tmp/checkout/.git/
RUN .venv/bin/python -m duet.studio.release /tmp/checkout && rm -rf /tmp/checkout
ARG DUET_COMMIT=""
ENV DUET_COMMIT=$DUET_COMMIT PORT=8000
EXPOSE 8000
CMD [".venv/bin/python", "tools/serve_with_rig.py"]
