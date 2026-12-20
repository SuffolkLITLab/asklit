"""Run bpmn-io FEEL in a bounded, credential-free Node process."""

import json
from shutil import which
from pathlib import Path
import subprocess
from threading import BoundedSemaphore
from time import monotonic

from . import poverty_guidelines


class FeelError(ValueError):
    def __init__(self, message, key=None):
        super().__init__(message)
        self.key = key


_RUNTIME = Path(__file__).with_name("feel_runtime").resolve()
_WORKERS = BoundedSemaphore(2)


def run_feel(expressions, facts, types, *, syntax_only=False, tables=()):
    if not expressions:
        return {}
    if not _WORKERS.acquire(timeout=.25):
        raise FeelError("The calculation service is busy. Try again.")
    try:
        node = which("node")
        if node is None:
            raise OSError("Node.js is unavailable.")
        # A missing lookup pauses the pure calculation. Replay with the answer
        # under one deadline, without network access or a general tool dispatcher.
        deadline = monotonic() + 2
        guidelines = []
        while True:
            data = json.dumps({
                "expressions": expressions, "facts": facts, "types": types,
                "syntaxOnly": syntax_only, "guidelines": guidelines, "tables": tables,
            }, allow_nan=False, ensure_ascii=False)
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise FeelError("The FEEL calculation exceeded its time limit.")
            execution = subprocess.run(
                [
                    node, "--permission", f"--allow-fs-read={_RUNTIME}",
                    "--no-addons", "--disable-proto=throw", "--max-old-space-size=64",
                    str(_RUNTIME / "run.mjs"),
                ],
                input=data, capture_output=True, text=True, timeout=remaining,
                env={"TZ": "UTC"},
                check=True,
            )
            result = json.loads(execution.stdout)
            if "guideline" not in result:
                break
            if len(guidelines) >= 4:
                raise FeelError("Use at most four distinct FPL lookups per rule.", result["key"])
            size, year, state = result["guideline"]
            try:
                amount = poverty_guidelines.poverty_guideline(
                    poverty_guidelines.current_year() if year is None else year,
                    poverty_guidelines.DEFAULT_AREA if state is None else state, size,
                )
            except ValueError as error:
                raise FeelError(str(error), result["key"]) from None
            guidelines.append({"args": result["guideline"], "amount": amount})
    except FeelError:
        raise
    except subprocess.TimeoutExpired:
        raise FeelError("The FEEL calculation exceeded its time limit.") from None
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise FeelError("The FEEL calculation service is unavailable.") from None
    finally:
        _WORKERS.release()
    if "error" in result:
        raise FeelError(result["error"], result.get("key"))
    return result["values"]
