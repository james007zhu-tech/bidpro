#!/usr/bin/env bash
# Install bidpro as an Agent Skill for Claude Code, OpenAI Codex and Google Gemini CLI.
# Idempotent. Default method: symlink. Use --copy to copy files instead.
set -euo pipefail

SKILL_NAME="bidpro"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

DO_CLAUDE=0
DO_CODEX=0
DO_GEMINI=0
UNINSTALL=0
METHOD="symlink"
DRY_RUN=0

usage() {
  cat <<USAGE
Usage: $(basename "$0") [options]

Install targets (choose one or more; default when none given: --all):
  --claude       Claude Code        -> ~/.claude/skills/${SKILL_NAME}
  --codex        OpenAI Codex       -> ~/.agents/skills/${SKILL_NAME}
  --gemini       Google Gemini CLI  -> ~/.gemini/skills/${SKILL_NAME}
  --all          All three targets above

Actions:
  --uninstall    Remove the installed skill from the selected targets
  --copy         Copy files instead of creating a symlink
  --symlink      Create a symlink to this repository (default)
  --dry-run      Show what would be done without changing anything
  -h, --help     Show this help

Grok Bot: import or upload this skill folder through your Grok Bot skill settings.
USAGE
}

log() { printf '%s\n' "$*"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --claude) DO_CLAUDE=1 ;;
    --codex) DO_CODEX=1 ;;
    --gemini) DO_GEMINI=1 ;;
    --all) DO_CLAUDE=1; DO_CODEX=1; DO_GEMINI=1 ;;
    --uninstall) UNINSTALL=1 ;;
    --copy) METHOD="copy" ;;
    --symlink) METHOD="symlink" ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [ $DO_CLAUDE -eq 0 ] && [ $DO_CODEX -eq 0 ] && [ $DO_GEMINI -eq 0 ]; then
  DO_CLAUDE=1; DO_CODEX=1; DO_GEMINI=1
fi

run() {
  if [ $DRY_RUN -eq 1 ]; then
    printf '[dry-run]'; printf ' %q' "$@"; printf '\n'
  else
    "$@"
  fi
}

is_our_copy() {
  # A copied install is ours if it contains a SKILL.md declaring this skill name.
  [ -f "$1/SKILL.md" ] && grep -q "^name: ${SKILL_NAME}$" "$1/SKILL.md"
}

remove_existing() {
  local dest="$1"
  if [ -L "$dest" ]; then
    run rm -f "$dest"
  elif [ -e "$dest" ]; then
    if is_our_copy "$dest"; then
      run rm -rf "$dest"
    else
      echo "error: $dest exists and is not a $SKILL_NAME install; refusing to overwrite" >&2
      return 1
    fi
  fi
}

install_one() {
  local label="$1" base="$2"
  local dest="${base}/${SKILL_NAME}"
  if [ "$METHOD" = "symlink" ] && [ -L "$dest" ] && [ "$(readlink "$dest")" = "$SRC_DIR" ]; then
    log "$label: already installed (symlink) at $dest"
    return 0
  fi
  remove_existing "$dest"
  run mkdir -p "$base"
  if [ "$METHOD" = "symlink" ]; then
    run ln -s "$SRC_DIR" "$dest"
    log "$label: linked $dest -> $SRC_DIR"
  else
    run mkdir -p "$dest"
    # Copy repository contents except VCS and cache folders.
    if [ $DRY_RUN -eq 1 ]; then
      log "[dry-run] copy $SRC_DIR -> $dest"
    else
      (cd "$SRC_DIR" && tar --exclude='./.git' --exclude='__pycache__' --exclude='*.pyc' -cf - .) | (cd "$dest" && tar -xf -)
    fi
    log "$label: copied to $dest"
  fi
}

uninstall_one() {
  local label="$1" base="$2"
  local dest="${base}/${SKILL_NAME}"
  if [ -L "$dest" ]; then
    run rm -f "$dest"
    log "$label: removed symlink $dest"
  elif [ -e "$dest" ]; then
    if is_our_copy "$dest"; then
      run rm -rf "$dest"
      log "$label: removed $dest"
    else
      echo "$label: $dest exists but is not a $SKILL_NAME install; left untouched" >&2
    fi
  else
    log "$label: not installed ($dest)"
  fi
}

TARGETS=()
[ $DO_CLAUDE -eq 1 ] && TARGETS+=("Claude Code|${HOME}/.claude/skills")
[ $DO_CODEX -eq 1 ] && TARGETS+=("OpenAI Codex|${HOME}/.agents/skills")
[ $DO_GEMINI -eq 1 ] && TARGETS+=("Google Gemini|${HOME}/.gemini/skills")

for t in "${TARGETS[@]}"; do
  label="${t%%|*}"
  base="${t#*|}"
  if [ $UNINSTALL -eq 1 ]; then
    uninstall_one "$label" "$base"
  else
    install_one "$label" "$base"
  fi
done
