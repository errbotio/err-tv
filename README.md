err-tv
======

*This is a plugin for [errbot](https://errbot.io/)
to query TV show info, seasons, and upcoming episodes (powered by [TVmaze](https://www.tvmaze.com/)).*


Installation
------------

### Using Errbot's `!repos install`

Execute `!repos install errbotio/err-tv`.

This plugin uses only the Python standard library and requires no additional runtime dependencies or API keys.

### Using `pip` (entry point package)

```bash
pip install git+https://github.com/errbotio/err-tv.git
```

Errbot will automatically discover the plugin via the `errbot.plugins` entry point.


Usage
-----

Execute `!help TV` to get an overview of available commands.

### Examples

```text
!tv info breaking bad
!tv next breaking bad
!tv seasons breaking bad
!tv season 3 breaking bad
!tv episode 01x03 breaking bad
```


Testing & Development
---------------------

Requires Python 3.12 or newer.

1. Create a virtual environment and install the plugin with development dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install ".[dev]"
   ```

2. Run the test suite:

   ```bash
   pytest -v
   ```

3. Run linting, import sorting, and formatting checks (or install the git pre-commit hook):

   ```bash
   ruff check .
   ruff format --check .
   ```

   To run checks automatically before every commit:

   ```bash
   pre-commit install
   pre-commit run --all-files
   ```
