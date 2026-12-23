import os
import sys
import time
from collections.abc import Callable

from .config import Config, config_path
from .inventory import inventory, is_source
from .paths import basename, inside
from .session import Session, signature

INTERVAL = 0.5


def _state(root: str, out: str, cfg: Config, config: str | None) -> dict[str, str]:
    """The signature of each input. A path without content that matters has none."""
    files = [f for f in inventory(root, cfg.ignore) if not inside(os.path.join(root, f), out)]
    state = dict.fromkeys(files, "")
    policy = config_path(root, config)
    for f in [*files, *([policy] if policy else [])]:
        if is_source(f) or basename(f) == "pyproject.toml" or f == policy:
            try:
                state[f] = signature(os.path.join(root, f))
            except FileNotFoundError:
                state[f] = "missing"
    return state


def watch(
    out: str,
    config: str | None,
    start: Callable[[], tuple[Session, Config]],
    publish: Callable[[Session], None],
):
    """Checks again after each change, until the user stops the command.

    The inputs are polled. A file system watcher needs a dependency, and it
    does not see the rules of `.gitignore`.
    """
    session, cfg = start()
    root = session.root
    # The state is read before the first check finishes, so a change during the
    # check makes the next state different.
    state = _state(root, out, cfg, config)
    publish(session)
    failed = False
    while True:
        time.sleep(INTERVAL)
        try:
            now = _state(root, out, cfg, config)
            if now == state:
                continue
            changed = [f for f in now if state.get(f) != now[f]]
            same = now.keys() == state.keys() and all(f in session.entries for f in changed)
            state = now
            if same and not failed:
                session.update(changed)
            else:
                session, cfg = start()
            publish(session)
            failed = False
        except Exception as err:
            # An editor often saves a file that is not complete. The next
            # change gives a new chance.
            failed = True
            print(str(err)[:2000], file=sys.stderr, flush=True)
