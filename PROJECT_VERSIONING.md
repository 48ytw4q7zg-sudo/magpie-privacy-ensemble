# Project versioning

This repository uses a three-part project version: `<upstream-major>.<upstream-minor>.<project-main-submission-count>`.

- The first two numeric fields identify the upstream compatibility/release line used by this project.
- The final field is this repository's cumulative number of commits submitted to `main`, counting the initial project commit.
- Before this submission, `main` contains 11 project submissions. This is submission 12; therefore the package version is `0.3.12`.
- For every subsequent commit to `main`, increment the final numeric field by exactly one. Do not use a workflow run number as the counter.
- If the upstream major/minor line changes, update the first two fields and continue the same cumulative submission counter.
- `package.json` is the single source of truth. The installer reads its version and records that value in the install manifest; the service and page use the same version as their fallback.
- Update this file, `package.json`, and `CHANGELOG.md` in every main submission.
