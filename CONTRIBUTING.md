# Contributing to Zora

Thank you for contributing to Zora, created by JAI SURYA P.

## Development Setup

1. Use Python 3.10 or newer.
2. Create and activate a virtual environment.
3. Install `requirements.txt`.
4. Copy `.env.example` to `.env` and provide valid credentials locally.
5. Never commit `.env`, credentials, databases, or workspace output.

```bash
python -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Making Changes

- Keep changes focused and preserve existing interfaces.
- Add or update tests for behavior changes when test infrastructure exists.
- Avoid logging secrets or sensitive message content.
- Use least-privilege permissions for tools and external integrations.
- Update [README.md](README.md), [.env.example](.env.example), and deployment documentation when configuration or setup changes.

## Validation

At minimum, run syntax checks and exercise the affected interface:

```bash
python -m compileall main.py zora
python main.py api
curl http://127.0.0.1:8000/health
```

Do not run shell, browser, file, or PC-control tools against real sensitive data unless the change is explicitly intended and safe test fixtures are available.

## Pull Requests

- Describe the problem and the implemented behavior.
- Include setup steps and validation performed.
- Document breaking changes and configuration migrations.
- Report any security implications.
