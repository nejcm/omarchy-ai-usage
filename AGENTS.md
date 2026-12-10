# Agent Instructions

Checks: `python3 -m unittest discover tests` and `git diff --check`; QML suites need Qt 6 `qmltestrunner` (set `QMLTESTRUNNER` if it is not under a standard `qt6/bin`), otherwise they are skipped.

## Release

Only when asked to bump the version or cut a release:

1. Bump `version` in `manifest.json` (semver: `fix` → patch, `feat` → minor).
2. Commit the work as Conventional Commits, then a separate `chore: release vX.Y.Z` commit containing only the manifest bump.
3. Push `main` to `origin`.
4. Update the marketplace verification issue to the new release commit:
   - Find the open `[Verify]: AI usage — newer upstream commit` issue in `omacom/omarchy-plugin-marketplace`
     (`gh search issues "Verify AI usage" --match title --author nejcm --repo omacom/omarchy-plugin-marketplace --state open`).
   - Replace the SHA under `### Target commit` in its body with the full SHA of the release commit
     (`gh issue edit <n> -R omacom/omarchy-plugin-marketplace --body-file <file>`); keep the rest of the body unchanged.
   - If no open verify issue exists (the last one was closed), open a new one with the same title and body
     as the most recent closed verify issue, with the new target commit.
