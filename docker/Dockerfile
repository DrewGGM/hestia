# Hestia · imagen del agente: Hermes Agent + Claude Code CLI + sshd para el sandbox.
# Hermes sigue siendo la imagen oficial, sin cambios. Esta capa solo añade:
#   - el CLI oficial de Claude Code (para delegar programación con tu suscripción)
#   - el wrapper claude-hestia, que lo ejecuta aislado del resto de secretos
#   - openssh-server: la misma imagen corre el gateway y el sandbox de la terminal (ADR-0010)
ARG HERMES_VERSION=v1.0.7
FROM nousresearch/hermes-agent:${HERMES_VERSION}

# Versión fijada: Dependabot no la vigila, actualízala a propósito (npm view @anthropic-ai/claude-code version)
ARG CLAUDE_CODE_VERSION=2.1.353

USER root
# --prefix /usr/local: el prefijo global de npm en la imagen de Hermes no está en el PATH.
# --allow-scripts: npm ≥12 bloquea los postinstall; solo se permite el de Claude Code (baja su binario nativo).
RUN npm install -g --prefix /usr/local --allow-scripts=@anthropic-ai/claude-code \
      "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force \
 && claude --version

RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-server \
 && rm -rf /var/lib/apt/lists/* \
 && install -d -o hermes -g hermes -m 700 /opt/sandbox-ssh /opt/lectora /opt/lectora-personal

COPY --chmod=755 scripts/claude-hestia /usr/local/bin/claude-hestia
COPY --chmod=644 docker/sshd_config /etc/ssh/hestia_sshd_config

ENV HESTIA_CLAUDE_TOKEN_FILE=/opt/data/secrets/claude_code_oauth_token \
    HESTIA_CLAUDE_HOME=/opt/data/claude-code
