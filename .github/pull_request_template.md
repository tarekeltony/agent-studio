## What changes and why

## Checks
- [ ] `cd tests && python -m pytest -q -p no:cacheprovider` passes
- [ ] `python tools/feature_guard.py .` reports all features present
- [ ] English rebuilt (`tools/build_en.py --check` is up to date) if the interface changed
- [ ] No keys, databases, APKs, settings or employee data in the diff
- [ ] Based on the current `main` (three-way merge, no whole-file copy from an older base)
