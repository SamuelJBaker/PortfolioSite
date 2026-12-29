# tastemap

Offline pipeline that turns listening history into `out/taste.v1.json` for the
/listening page. Phase L1: pipeline, contract, tests, previews. No site UI.

Setup, commands, and the config reference are filled in at step 10. Plan and
verified API notes: `docs/listening-l1/PLAN.md`.

    uv sync
    uv run python -m tastemap <fetch|enrich|build|preview|all>
    uv run pytest
    uv run ruff check

The virtualenv must live outside the repo: the site's `eslint .` would
otherwise lint JavaScript shipped inside Python packages. Create it once:

    mkdir -p ~/.cache/tastemap
    UV_PROJECT_ENVIRONMENT=$HOME/.cache/tastemap/venv uv sync
    ln -s ~/.cache/tastemap/venv .venv
