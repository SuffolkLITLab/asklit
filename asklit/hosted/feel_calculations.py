"""Run bpmn-io FEEL in a bounded, credential-free Node process."""

import json
from shutil import which
from pathlib import Path
import subprocess
from threading import BoundedSemaphore


class FeelError(ValueError):
    def __init__(self, message, key=None):
        super().__init__(message)
        self.key = key


_RUNTIME = Path(__file__).with_name("feel_runtime").resolve()
_WORKERS = BoundedSemaphore(2)


def run_feel(expressions, facts, types, *, syntax_only=False):
    if not expressions:
        return {}
    if not _WORKERS.acquire(timeout=.25):
        raise FeelError("The calculation service is busy. Try again.")
    try:
        data = json.dumps({
            "expressions": expressions, "facts": facts, "types": types, "syntaxOnly": syntax_only,
        }, allow_nan=False, ensure_ascii=False)
        node = which("node")
        if node is None:
            raise OSError("Node.js is unavailable.")
        execution = subprocess.run(
            [
                node, "--permission", f"--allow-fs-read={_RUNTIME}",
                "--no-addons", "--disable-proto=throw", "--max-old-space-size=64",
                str(_RUNTIME / "run.mjs"),
            ],
            input=data, capture_output=True, text=True, timeout=2,
            env={"TZ": "UTC"},
            check=True,
        )
        result = json.loads(execution.stdout)
    except subprocess.TimeoutExpired:
        raise FeelError("The FEEL calculation exceeded its time limit.") from None
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise FeelError("The FEEL calculation service is unavailable.") from None
    finally:
        _WORKERS.release()
    if "error" in result:
        raise FeelError(result["error"], result.get("key"))
    return result["values"]
