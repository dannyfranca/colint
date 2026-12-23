import os
import subprocess


class GitError(Exception):
    pass


def git(root: str, *args: str, data: bytes | None = None) -> bytes:
    """The output of one Git command. A path is never a pattern."""
    command = ["git", "--literal-pathspecs", *args]
    try:
        return subprocess.run(command, cwd=root, input=data, capture_output=True, check=True).stdout
    except subprocess.CalledProcessError as err:
        detail = err.stderr.decode("utf-8", "replace").strip()
        raise GitError(f"git {args[0]} failed. {detail}") from err


def names(output: bytes) -> list[str]:
    """The entries of an output that `-z` separates."""
    return [n for n in os.fsdecode(output).split("\0") if n]
