# Contributing

## Quick guidelines

- Keep commits focused and descriptive.
- Avoid committing generated files (Python bytecode, virtualenvs, `node_modules`, embedded build output). See `.gitignore`.
- If you add configuration or credentials for local testing, use a sample file (e.g., `.env.example`) and keep real secrets out of the repo.

## Project structure

- `Software/`: Python receivers and Flask dashboard.
- `stm32/`: Firmware workspace and vendor files.

## Third-party code

`stm32/STWINBX1_WIFI-main/` is a third-party ST code drop. Please keep any upstream licensing/notice files intact.
