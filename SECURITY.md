# Security Policy

## Supported Project State

Zora is currently distributed as application source. Release and support status should be documented in [CHANGELOG.md](CHANGELOG.md) for every published version.

## Reporting a Vulnerability

Do not post credentials or exploit details in public issues.

To report a vulnerability, provide the maintainer JAI SURYA P with:

- Affected component, file, or interface
- Steps to reproduce in a controlled environment
- Impact assessment
- Relevant logs or a minimal proof of concept
- Suggested remediation, if available

Remove API keys, access tokens, personal data, and session database contents from reports.

The maintainer will acknowledge the report, investigate, and coordinate a fix and disclosure timeline.

## Security Requirements

Zora processes third-party API credentials and may execute local tools. Operators must:

- Keep `GROQ_API_KEY` and messaging credentials secret.
- Restrict access to the workspace directory and SQLite database.
- Run Zora under a dedicated, non-administrator account when possible.
- Use TLS and authentication in front of the REST API.
- Restrict firewall access to trusted networks.
- Disable unrelated tools in high-privilege deployments.
- Back up and retain data according to a reviewed policy.
- Keep Python dependencies and operating-system packages patched.

The REST API has permissive CORS and no built-in authentication or authorization. Do not expose port `8000` directly to the public internet.
