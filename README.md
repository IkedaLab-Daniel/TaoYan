# TaoYan

A personal, authorization-aware security-testing project. The first part is Xún, a recon agent that maps
websites you have registered as your own and never contacts anything else.

Use it only on sites you own.

## Setup

Needs Python 3.15 or newer. From the project folder:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install --no-deps -e .
cp example.env .env && chmod 600 .env
```

Get a Groq key at <https://console.groq.com/keys> and paste it after `GROQ_API_KEY=` in `.env`. Git ignores
`.env`. Never put a key in `example.env`, which is committed.

## Tests

```sh
.venv/bin/pytest -q
```

The tests use no internet and no Groq quota.
