# Contributing

Agent Studio is a private project. These rules keep several people and AI sessions from overwriting each other.

## Branches

- `main` on GitHub is the integrated version the installed app runs. Start new work from it.
- One branch per change; merge three-way onto the current `main`, never copy whole files from an older base.
- Never commit another session's uncommitted work.

## Before you commit

```powershell
cd tests
python -m pytest -q -p no:cacheprovider
cd ..
python tools/feature_guard.py .
```

- When you add a feature, add one marker for it in `tools/feature_guard.py` and a test in `tests/`.
- Interface changes go in the Arabic source (`web/v3.js`, `web/v3.css`); then rebuild English with
  `tools/build_en.py --extract`, fill `i18n/en.json` (no apostrophes or backticks), `tools/build_en.py`, `--check`.

## Installing a change

Install only when no conversation is running, keep the backup folder the installer makes, and run
`tools/feature_guard.py` against the folder you install from.

## Style

- Plain words in the interface; times in Cairo time, 12-hour format.
- No em dashes in text or comments.
- Commit messages say what changed and why, in one paragraph.
