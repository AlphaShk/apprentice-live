#!/bin/bash
# Move an issue on the team's board (GitHub project "Hackathon board"), adding it if needed.
#
#   scripts/board.sh 12 "In progress"
#   scripts/board.sh 12 "Waiting for VM"
#   scripts/board.sh 12 Done
#
# Columns: Todo, In progress, Waiting for VM, Done. Closing an issue moves it to Done by
# itself. Needs gh with the project permission, once: gh auth refresh -h github.com -s project
set -euo pipefail

# The repository this checkout belongs to; the board is a user project of its owner.
REPO="$(gh repo view --json nameWithOwner --jq .nameWithOwner)" || { echo "board: gh cannot see this repository" >&2; exit 1; }
OWNER="${REPO%%/*}"
TITLE="Hackathon board"

die() { printf 'board: %s\n' "$*" >&2; exit 1; }
[ $# -eq 2 ] || die "Use: scripts/board.sh <issue number> \"Todo|In progress|Waiting for VM|Done\""
issue="$1"; status="$2"

number="$(gh project list --owner "$OWNER" --format json --jq ".projects[] | select(.title == \"$TITLE\") | .number")" \
    || die "gh cannot list the projects. Give it the permission once: gh auth refresh -h github.com -s project"
[ -n "$number" ] || die "No project named '$TITLE' that you can see. Ask the owner to add you to it."
project_id="$(gh project view "$number" --owner "$OWNER" --format json --jq .id)"
read -r field_id option_id < <(gh project field-list "$number" --owner "$OWNER" --format json \
    --jq ".fields[] | select(.name == \"Status\") | \"\(.id) \(.options[] | select(.name == \"$status\") | .id)\"")
[ -n "${option_id:-}" ] || die "No column '$status'. Columns: Todo, In progress, Waiting for VM, Done."
item_id="$(gh project item-add "$number" --owner "$OWNER" --url "https://github.com/$REPO/issues/$issue" --format json --jq .id)"
gh project item-edit --id "$item_id" --project-id "$project_id" --field-id "$field_id" --single-select-option-id "$option_id" >/dev/null
echo "issue #$issue is now in '$status'"
