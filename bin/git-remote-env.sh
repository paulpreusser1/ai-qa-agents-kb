# git-remote-env.sh - sourced by publish.sh and sync.sh before any git command
# that talks to origin. Not executable on its own.
#
# Why this exists. The scripts run inside an agent sandbox at the end of every
# QA run. In that sandbox two things a developer's terminal takes for granted
# are gone: the macOS keychain (git's credential-osxkeychain helper fails with
# "failed to get: 100001"), and after that git falls back to the editor's
# askpass program (Cursor / VS Code inject GIT_ASKPASS into their terminals),
# which has no pipe back to the editor and hangs. A hung publish is a hung run.
#
# So, for network git:
#   * terminal prompts and askpass are disabled - a missing credential fails
#     in milliseconds and publish.sh prints NOT_PUSHED instead of hanging
#   * a stalled connection is cut after 30 s of near-zero transfer
#   * the inherited credential-helper chain is reset (`credential.helper=`),
#     so the keychain is never consulted. Measured in the sandbox it either
#     fails after ~7 s or blocks indefinitely behind an access dialog nobody
#     can see; both are worse than an honest NOT_PUSHED
#   * when KB_GIT_TOKEN is set (in ~/.claude.env, never in git config or a
#     remote URL) a one-shot credential helper hands it to git. The helper body
#     names the *variable*; git expands it in the helper's own shell, so the
#     token never appears in a process argument list
#
# Consequence, stated plainly: over HTTPS the token is the only credential
# these scripts will use. SSH remotes are unaffected (no helper involved).
# Host-agnostic: GitHub (personal access token) and GitLab (project or personal
# access token) both accept a token as the HTTPS password with any non-empty
# username, so the helper sends `x-access-token`; the name is only a label.
#
# Usage:
#   . "$TOP/bin/git-remote-env.sh"
#   git "${KB_GIT_REMOTE_OPTS[@]}" fetch --quiet origin main

export GIT_TERMINAL_PROMPT=0
unset GIT_ASKPASS SSH_ASKPASS

# A shell started before the token was added to ~/.claude.env has no
# KB_GIT_TOKEN even though the file does. Read that one line (nothing else
# from the file) so a publish never depends on when the session started.
if [ -z "${KB_GIT_TOKEN:-}" ] && [ -r "${KB_ENV_FILE:-$HOME/.claude.env}" ]; then
  KB_GIT_TOKEN="$(grep -E '^(export )?KB_GIT_TOKEN=' "${KB_ENV_FILE:-$HOME/.claude.env}" \
    | tail -n 1 | cut -d= -f2- | tr -d '"'"'"'\r')"
  export KB_GIT_TOKEN
fi
unset VSCODE_GIT_ASKPASS_NODE VSCODE_GIT_ASKPASS_MAIN VSCODE_GIT_ASKPASS_EXTRA_ARGS VSCODE_GIT_IPC_HANDLE

KB_GIT_REMOTE_OPTS=(
  -c core.askPass=
  -c credential.helper=
  -c http.lowSpeedLimit=1
  -c http.lowSpeedTime=30
)

if [ -n "${KB_GIT_TOKEN:-}" ]; then
  KB_GIT_REMOTE_OPTS+=(
    -c 'credential.helper=!f() { echo username=x-access-token; echo "password=$KB_GIT_TOKEN"; }; f'
  )
  KB_GIT_AUTH="token"
else
  KB_GIT_AUTH="none"
fi
