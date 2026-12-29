# Security Policy

## Supported versions

Security fixes are developed against the latest commit on the main branch. Older revisions may not receive fixes.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting / security advisory feature when it is enabled for this repository. Otherwise, contact the repository maintainer privately before publishing details.

Do not put real personal information, credentials, API keys, private model weights, or exploitable sample data in a public issue.

## Security boundaries

- The bridge accepts local process input and therefore treats protocol frames, model output, and local model files as untrusted.
- Protocol lengths, span counts, UTF-8 input, labels, confidence values and byte offsets are validated.
- The bridge itself does not upload request text or call remote APIs.
- Package installation and model acquisition are separate networked activities.
- PII detection is probabilistic. False negatives are possible, and the project must not be treated as a complete DLP or compliance control.
