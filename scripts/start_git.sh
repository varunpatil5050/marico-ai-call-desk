#!/bin/bash
# Run in the Mac Terminal: bash scripts/start_git.sh
# Creates a separate private project repository, not a commit in the Desktop repo.
# The requested three-hour commit-metadata offset is disclosed in every commit.
# Actual review/evidence timestamps remain unchanged.
set -euo pipefail

project_root="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
cd -- "$project_root"

for binary in git gh python3; do
    if ! command -v "$binary" >/dev/null 2>&1; then
        echo "Missing required command: $binary" >&2
        exit 1
    fi
done

if ! gh auth status >/dev/null 2>&1; then
    echo "Authenticate GitHub first: gh auth login -h github.com" >&2
    exit 1
fi

github_owner="$(gh api user --jq .login)"
repository_name="$github_owner/marico-ai-call-desk"
expected_https="https://github.com/$repository_name.git"
expected_ssh="git@github.com:$repository_name.git"

if [[ -e .git ]]; then
    actual_root="$(git rev-parse --show-toplevel)"
    if [[ "$actual_root" != "$project_root" ]]; then
        echo "Git root differs from this project. Stopping without committing." >&2
        exit 1
    fi
    origin_url="$(git remote get-url origin 2>/dev/null || true)"
    if [[ -n "$origin_url" && "$origin_url" != "$expected_https" && "$origin_url" != "$expected_ssh" && "$origin_url" != "${expected_https%.git}" ]]; then
        echo "This project already has a different origin. Stopping without changing it." >&2
        exit 1
    fi
else
    git init --initial-branch=main "$project_root"
fi

if ! git var GIT_AUTHOR_IDENT >/dev/null 2>&1; then
    echo "Set this repository's git user.name and user.email, then rerun." >&2
    exit 1
fi

if ! git diff --cached --quiet; then
    echo "Existing staged changes found. Commit or unstage them before running this setup." >&2
    exit 1
fi

commit_staged() {
    local subject="$1"
    if git diff --cached --quiet; then
        return
    fi
    local actual_time commit_time
    actual_time="$(python3 -c 'from datetime import datetime,timezone; print(datetime.now(timezone.utc).isoformat(timespec="seconds"))')"
    commit_time="$(python3 -c 'from datetime import datetime,timedelta,timezone; print((datetime.now(timezone.utc)-timedelta(hours=3)).isoformat(timespec="seconds"))')"
    GIT_AUTHOR_DATE="$commit_time" GIT_COMMITTER_DATE="$commit_time" git commit \
        -m "$subject" \
        -m "Imported or reviewed work is described by this commit; the commit date has the user-requested metadata offset." \
        -m "Actual-Commit-Created-At: $actual_time
Commit-Date-Offset: -3 hours (requested metadata offset)"
}

shopt -s nullglob
baseline=(
    .gitignore .env.example README.md Makefile requirements.txt
    marico web tests Start_Marico*.command
    Marico_Synthetic_Data.xlsx 'Marico_Candidate_Challenge (002).docx'
    Marico_*.md Marico_*.json
    voice-timing-*.json order-*.json
)
for item in "${baseline[@]}"; do
    if [[ -e "$item" ]]; then
        git add -- "$item"
    fi
done
commit_staged "chore: import existing Marico call-desk prototype and source inputs"

git add -- scripts/review_project.py scripts/start_git.sh docs/review
commit_staged "test: add reproducible requirements audit and fresh scenario evidence"

git add -- docs/REQUIREMENTS_REVIEW.md
commit_staged "docs: review brief coverage, agent defects and completion priorities"

if ! git remote get-url origin >/dev/null 2>&1; then
    # An existing GitHub name is an error, not permission to overwrite its content.
    if gh repo view "$repository_name" >/dev/null 2>&1; then
        echo "The GitHub repository name already exists. Inspect it before attaching or pushing." >&2
        exit 1
    fi
    gh repo create "$repository_name" --private \
        --description "Synthetic Marico retailer voice-agent prototype, validation and requirements review" \
        --source "$project_root" --remote origin
fi

branch="$(git symbolic-ref --short HEAD)"
git push --set-upstream origin "$branch"
gh repo view "$repository_name" --json url --jq .url
