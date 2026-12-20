#!/usr/bin/env bash
# Publish the current repository snapshot (HEAD) to a public GitHub remote as a
# single squashed commit so private development history never leaks upstream.
# The private notes listed in EXCLUDED_PATHS are left out of that commit: they
# stay in this repository and never reach the public one.
#
# Usage:
#   scripts/push-github.sh [options] [commit message]
#
# Options:
#   -r, --remote NAME   Target git remote (default: github)
#   -b, --branch NAME   Target branch on remote (default: main)
#   -t, --tag TAG       Optional tag to push on the squashed commit (e.g. v0.1.0)
#   -n, --dry-run       Build the squashed commit and print its diff without pushing
#   -h, --help          Show this message
#
# Environment overrides:
#   GITHUB_COMMIT_NAME   Author/committer name  (default: glitchrook)
#   GITHUB_COMMIT_EMAIL  Author/committer email (default: glitchrook@users.noreply.github.com)

set -euo pipefail

REMOTE="github"
BRANCH="main"
TAG=""
DRY_RUN=0
MESSAGE=""

usage() {
  sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    -r|--remote)
      REMOTE="${2:?missing value for $1}"
      shift 2
      ;;
    -b|--branch)
      BRANCH="${2:?missing value for $1}"
      shift 2
      ;;
    -t|--tag)
      TAG="${2:?missing value for $1}"
      shift 2
      ;;
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      MESSAGE="$*"
      break
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "$MESSAGE" ]; then
        MESSAGE="${MESSAGE} $1"
      else
        MESSAGE="$1"
      fi
      shift
      ;;
  esac
done

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Error: must be run inside a git repository." >&2
  exit 1
fi

if [ -n "$(git status --porcelain)" ]; then
  echo "Error: working tree has uncommitted changes. Commit or stash them first." >&2
  exit 1
fi

if ! git remote get-url "$REMOTE" >/dev/null 2>&1; then
  echo "Error: git remote '$REMOTE' does not exist." >&2
  echo "Add it first, for example:" >&2
  echo "  git remote add $REMOTE https://github.com/glitchrook/<repo>.git" >&2
  exit 1
fi

HEAD_TREE="$(git rev-parse 'HEAD^{tree}')"

# Private notes and plans: kept here, dropped from the commit that is published.
EXCLUDED_PATHS=(
  "M4-TICKETS.md"
  "MILESTONES.md"
  "TODO.md"
  "unraid/TEMPLATE_CHECKLIST.md"
)
# A secret file is another matter: if one is tracked, stop rather than publish.
REFUSED_PATHS=(
  ".env"
)
for path in "${REFUSED_PATHS[@]}"; do
  if git ls-tree -r --name-only "$HEAD_TREE" -- "$path" | grep -q .; then
    echo "Error: refusing to publish: ${path} is tracked in HEAD" >&2
    exit 1
  fi
done

# The tree that is published: HEAD without the private notes.
PUBLISH_TREE="$HEAD_TREE"
EXCLUDED_PRESENT=()
for path in "${EXCLUDED_PATHS[@]}"; do
  if git ls-tree -r --name-only "$HEAD_TREE" -- "$path" | grep -q .; then
    EXCLUDED_PRESENT+=("$path")
  fi
done
if [ "${#EXCLUDED_PRESENT[@]}" -gt 0 ]; then
  TMP_INDEX="$(mktemp)"
  rm -f "$TMP_INDEX"
  GIT_INDEX_FILE="$TMP_INDEX" git read-tree "$HEAD_TREE"
  GIT_INDEX_FILE="$TMP_INDEX" git update-index --force-remove -- "${EXCLUDED_PRESENT[@]}"
  PUBLISH_TREE="$(GIT_INDEX_FILE="$TMP_INDEX" git write-tree)"
  rm -f "$TMP_INDEX"
  echo "Kept private (not in the public commit): ${EXCLUDED_PRESENT[*]}"
fi

if [ -z "$MESSAGE" ]; then
  if [ -n "$TAG" ]; then
    MESSAGE="Release ${TAG}"
  else
    MESSAGE="$(git log -1 --pretty=%s)"
  fi
fi

AUTHOR_NAME="${GITHUB_COMMIT_NAME:-glitchrook}"
AUTHOR_EMAIL="${GITHUB_COMMIT_EMAIL:-glitchrook@users.noreply.github.com}"

# Fetch only the target branch on the public remote to find its current tip (if any).
REMOTE_TIP=""
if git ls-remote --exit-code --heads "$REMOTE" "$BRANCH" >/dev/null 2>&1; then
  git fetch --quiet --no-tags "$REMOTE" "refs/heads/${BRANCH}"
  REMOTE_TIP="$(git rev-parse FETCH_HEAD)"
  REMOTE_TREE="$(git rev-parse "${REMOTE_TIP}^{tree}")"
  if [ "$REMOTE_TREE" = "$PUBLISH_TREE" ]; then
    echo "${REMOTE}/${BRANCH} already matches what would be published (${REMOTE_TIP})."
    COMMIT="$REMOTE_TIP"
    UNCHANGED=1
  else
    UNCHANGED=0
  fi
else
  UNCHANGED=0
fi

if [ "$UNCHANGED" -eq 0 ]; then
  if [ -n "$REMOTE_TIP" ]; then
    COMMIT="$(
      GIT_AUTHOR_NAME="$AUTHOR_NAME" \
      GIT_AUTHOR_EMAIL="$AUTHOR_EMAIL" \
      GIT_COMMITTER_NAME="$AUTHOR_NAME" \
      GIT_COMMITTER_EMAIL="$AUTHOR_EMAIL" \
      git commit-tree "$PUBLISH_TREE" -p "$REMOTE_TIP" -m "$MESSAGE"
    )"
    echo "Created squashed commit ${COMMIT} on top of ${REMOTE}/${BRANCH} (${REMOTE_TIP}):"
    git show --stat --oneline "$COMMIT"
  else
    COMMIT="$(
      GIT_AUTHOR_NAME="$AUTHOR_NAME" \
      GIT_AUTHOR_EMAIL="$AUTHOR_EMAIL" \
      GIT_COMMITTER_NAME="$AUTHOR_NAME" \
      GIT_COMMITTER_EMAIL="$AUTHOR_EMAIL" \
      git commit-tree "$PUBLISH_TREE" -m "$MESSAGE"
    )"
    echo "Created initial root squashed commit ${COMMIT} (no history from origin):"
    git show --stat --oneline "$COMMIT"
  fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo
  echo "[dry-run] Would push ${COMMIT} -> ${REMOTE}:${BRANCH}"
  if [ -n "$TAG" ]; then
    echo "[dry-run] Would push tag ${TAG} -> ${REMOTE} (pointing to ${COMMIT})"
  fi
  exit 0
fi

if [ "$UNCHANGED" -eq 0 ]; then
  git push "$REMOTE" "${COMMIT}:refs/heads/${BRANCH}"
fi

if [ -n "$TAG" ]; then
  TAG_OBJECT="$(
    GIT_COMMITTER_NAME="$AUTHOR_NAME" \
    GIT_COMMITTER_EMAIL="$AUTHOR_EMAIL" \
    git mktag <<EOF
object ${COMMIT}
type commit
tag ${TAG}
tagger ${AUTHOR_NAME} <${AUTHOR_EMAIL}> $(date +%s) +0000

${MESSAGE}
EOF
  )"
  git push "$REMOTE" "${TAG_OBJECT}:refs/tags/${TAG}"
  echo "Pushed tag ${TAG} -> ${REMOTE}"
fi

echo "Done: ${REMOTE}/${BRANCH} is now at ${COMMIT}."
