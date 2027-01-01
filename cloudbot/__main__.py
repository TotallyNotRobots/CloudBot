import logging
import os
import sys
import time
from pathlib import Path
from typing import Final

from cloudbot.bot import CloudBot
from cloudbot.db import db_init

logger: Final = logging.getLogger("cloudbot")


def restart_bot(original_wd: Path) -> None:
    """Replace this process with a new one, using the same arguments.

    This only returns if Ctrl+C is pressed before the process is replaced.
    """
    # Ctrl+C can be pressed at any point until the process is replaced
    try:
        # sleep one second for timeouts
        time.sleep(1)
        os.chdir(original_wd)
        # `sys.argv` has the path of this file instead of `-m cloudbot`, and
        # running that directly means `cloudbot` can't be imported
        # https://docs.python.org/3/library/sys.html#sys.orig_argv
        args = sys.orig_argv[1:]
        logger.info("Restarting Bot")
        logger.debug("Restart arguments: %s", args)
        for f in [sys.stdout, sys.stderr]:
            f.flush()

        # close logging, and replace the program.
        logger.debug("Stopping logging engine")
        logging.shutdown()
        os.execv(sys.executable, [sys.executable, *args])
    except KeyboardInterrupt:
        logger.info("Received stop signal, no longer restarting")


def main() -> int:
    if not db_init():
        return 1

    # store the original working directory, for use when restarting
    original_wd = Path.cwd()

    # Logging optimizations, doing it here because we only want to change this if we're the main file
    logging._srcfile = None
    logging.logThreads = False
    logging.logProcesses = False

    logger.info("Starting CloudBot.")

    # CloudBot.run_forever() will return True if it should restart, False otherwise
    if CloudBot(base_dir=original_wd).run_forever():
        restart_bot(original_wd)

    # close logging, and exit the program.
    logger.debug("Stopping logging engine")
    logging.shutdown()
    return 0


# This is a simple call to main, so test coverage doesn't matter. We will
# track coverage of `main`.
if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
