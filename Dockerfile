# Duet end to end, without hardware: the Hub's server and a rig (the firmware's own core,
# built as a PC program on simulated hardware), in one container. Open its port in a
# browser to play a duet. tools/serve_with_rig.py says how they are started.
#
#   docker build -t duet . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY duet
#
# ANTHROPIC_API_KEY (or the OpenAI key CHATGPT_Midi_Converter) is only needed to write new
# songs with the Songwriter.
#
# The Hub and the rig run as the user duet, never root (tools/docker_entrypoint.sh). The
# firmware lab (DUET_FIRMWARE_LAB=1) builds and runs uploaded code in a sandbox
# (src/duet/rig_sim/sandbox.py): bubblewrap, as duet's subordinate uid 100000 (newuidmap,
# from uidmap), which owns nothing here. It needs user namespaces: a Fly machine has them;
# under Docker's default seccomp profile the sandbox cannot start, and the lab stays off.
FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ make bubblewrap uidmap \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv==0.11.32 \
 && useradd --uid 10001 --create-home --shell /usr/sbin/nologin duet \
 && echo "duet:100000:65536" > /etc/subuid \
 && echo "duet:100000:65536" > /etc/subgid \
 && mkdir -p /data && chown duet:duet /data

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src src
RUN uv sync --frozen --no-dev --extra api --extra llm --extra pitch

COPY firmware firmware
COPY tools tools
COPY examples examples
COPY docs/images docs/images
COPY docs/bench-wiring.html docs/bench-wiring.html
RUN make -s -C firmware build/duet_device && chown -R duet:duet firmware/build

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
# Starts as root only to give duet the volume Fly mounts root-owned (/data), then runs
# everything as duet. With docker run --user duet it starts as duet straight away.
ENTRYPOINT ["/bin/sh", "tools/docker_entrypoint.sh"]
CMD [".venv/bin/python", "tools/serve_with_rig.py"]
