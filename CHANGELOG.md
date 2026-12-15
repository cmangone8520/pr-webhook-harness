# Changelog

## Unreleased

- FastAPI now requires version 0.166 or newer, which requires Starlette 1.6
  or newer. Deployments that pin an older FastAPI or Starlette must update
  their constraints. See [Starlette's 1.0 release notes][starlette-1] for
  removals that may affect custom handlers using Starlette directly.

[starlette-1]: https://github.com/Kludex/starlette/releases/tag/1.0.0
