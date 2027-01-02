# AGENTS.md

Rules for an AI coding agent that works on CoreELEC for Home Assistant, and for the person who runs it. Code written
by hand follows the same rules. Where a change goes and how it is reviewed is in [CONTRIBUTING.md](CONTRIBUTING.md).

CoreELEC for Home Assistant is a custom integration for Home Assistant 2026.10.4 or newer, written in Python, with a card
for dashboards in JavaScript, `remote.js`. It runs commands as root, over SSH, on other people's CoreELEC boxes.

## The pull request goes to `main`

- `main` is the only branch. Start your branch from it, and open the pull request against it.

## Before you write

- Read the code you are going to change, and the code that calls it.
- Do not write a Home Assistant function, class or constant from memory. Find it in Home Assistant's source or
  developer documentation, for the versions that `requirements-dev.txt` (the oldest one supported) and
  `requirements-newest.txt` install. The code has to work with both.
- Read the rules for the files you change in [.coderabbit.yaml](.coderabbit.yaml), under `path_instructions`. The
  review of your pull request applies them.
- Make one change. Leave the code that the change does not need as it is: no reformatting, no renaming, no tidying.
- Keep a pull request under about 400 changed lines. Split a larger change into pull requests that each work alone.

## Comments

Add a comment only where a reader would otherwise make a mistake.

- A comment is one or two lines. A docstring is one line.
- It warns about a trap, or it points to related code. It does not say what the next line does, why you chose this
  way, or what the code was before.
- No banners, no section dividers, no `TODO`.
- A longer reason goes in the pull request text, not in the code.

```python
# Bad: it says what the code says
# Loop over the sensors and update each one

# Good: it warns about a trap
# This runs as root on the box: the command stays a constant, with no value from outside
```

A comment, help text, label or test name that does not match the code is a bug. Check each one that you add or change.

## Code

`.coderabbit.yaml` has the rules for each path. The ones that most changes meet:

- A command that runs on the box is a constant. No value from a user or from the box goes into it.
- The password never appears in a log line or an exception.
- Texts live in `custom_components/coreelec/translations/en.json` only. There is no `strings.json`.
- Ruff decides formatting and names. Run it, and leave its result as it is.
- Write the code yourself. Do not copy code from another project.

## Tests

- A change to what the integration does comes with a test. A bug fix comes with a test that fails without the fix.
- A test runs the integration's real code and checks what a user would see: an entity's state, a text in Home
  Assistant, a log line. It does not copy the code under test, and it does not put a stand-in in its place.
- Prove each new test: take your change out, see the test fail, put the change back.
- Tests talk to a real SSH server, `tests/fake_box.py`. Do not mock `asyncssh` or the integration's own code.
- The tests of the card run it in Google Chrome, which has to be installed.
- Import Home Assistant's test helpers from `tests/ha_helpers.py`: their package has another name since 2026.11.
- No real MAC address, host name or password in a test.

## Before you open the pull request

1. Run the checks. CI uses Python 3.14:

   ```bash
   tests/install.sh requirements-dev.txt
   ruff check . && ruff format --check . && mypy
   pytest -q -n auto --timeout 60
   ```

   CI runs the tests a second time, with the newest Home Assistant, which can be a beta. To do that yourself, run
   `tests/install.sh requirements-newest.txt` in a virtual environment of its own.

2. Get a second review of the finished diff. Start a new session, or a second agent, that has not seen your work. Give
   it the diff, this file and `.coderabbit.yaml`. Do not give it your notes or your reasoning. Ask it for real
   failures only: an input or a state, and the wrong result that a user would see.

3. Reproduce each failure it reports, then fix it. If you leave one, say why in the pull request.

4. Read your whole diff once more. Take out debug output, every change that the pull request does not need, and every
   comment over two lines.

5. Fill in the pull request template.

## The pull request

- The title starts with `fix:`, `feat:`, `docs:`, `test:` or `ci:`, then says in plain words what a user gets. A pull
  request of one commit gives that commit the same subject.
- The text says what changes and how you tested it, in a few lines.
- The commits and the text describe the change and nothing else: no tool signature, no `Co-authored-by` line for a
  tool, no link to a chat session.
