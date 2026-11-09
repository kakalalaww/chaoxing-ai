# Bundled WorkBuddy2API

`wb2api.exe` is bundled so this project does not need a separate
`D:\workbuddy2api` installation.

- Listens on `127.0.0.1:7863`
- `config.json` uses an empty `api_key` and binds only to localhost
- `auths/` contains the WorkBuddy account credentials
- Panel: `http://127.0.0.1:7863/panel/`

`run_ai.py` starts this binary automatically when port 7863 is not already
serving a healthy WorkBuddy instance. It stops the bundled process when
`run_ai.py` exits.

Keep this directory private. The `auths/` files are credentials.
