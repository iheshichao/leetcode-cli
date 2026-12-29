# Repository Guidelines

## Project Structure

This workspace contains only this guide. No language or build system has been selected. Follow the chosen toolchain’s standard layout. If it leaves the layout open, use `src/` for CLI code, `tests/` for tests, and `tests/fixtures/` for sample problem data and expected output.

Keep argument parsing and terminal output separate from problem lookup so tests can exercise lookup without launching a shell.

## Build, Test, and Local Development

No build, run, or test commands are configured yet. When adding the first executable, document the required runtime version and exact setup, build, run, and test commands in `README.md`. Include a help invocation and an example that works offline. Verify both from the project root.

## Coding Style and Naming

Use the language’s standard formatter and indentation defaults. Document formatting and lint commands when adding those tools. Prefer descriptive command names such as `show` and hyphenated long options such as `--problem-id`.

## Testing Guidelines

No test framework or coverage threshold is configured. Use the chosen framework’s naming conventions and describe the expected behavior in each test name, for example `rejects_missing_problem_id`. For CLI changes, check standard output, standard error, and exit status for valid and invalid input. Use sanitized fixtures for network responses.

## Commits and Pull Requests

No Git history is available to establish a commit convention. Use short, imperative subjects such as `Handle missing problem IDs`. Work on a separate branch and run `git diff --cached --check` before committing.

Describe the behavior change, link any related issue, and list the verification commands and results. Include a short terminal transcript for user-visible changes. Remove session cookies and tokens from examples and fixtures.
