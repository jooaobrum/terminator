"""Exit codes (plan door 7) and the one error type commands raise to reach them."""

from __future__ import annotations

OK = 0
FAILURE = 1
USAGE = 2  # usage error, no lock, conflict, private folder rejected, lock schema too new
PREREQUISITE = 3  # not a git repo, no agent CLI, repo id missing
GUARD = 4
RUN_LOCK = 5
UPDATE = 6
INTERRUPTED = 130


class TerminatorError(Exception):
    """A failure the user can act on: `message` says what is wrong, `fix` the one line that fixes it."""

    def __init__(self, message: str, code: int = USAGE, fix: str = "", details: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.fix = fix
        self.details = details or []
