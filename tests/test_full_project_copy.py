from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_full_agent_generated_mesa_pipeline_in_isolated_copy() -> None:
    with tempfile.TemporaryDirectory(prefix="abms-v2-integration-") as temporary:
        target = Path(temporary)
        shutil.copytree(ROOT / "backend", target / "backend")
        shutil.copytree(
            ROOT / "tests" / "fixtures" / "mesa_counter_model",
            target / "fixture_model",
        )
        shutil.copy2(ROOT / "tests" / "full_pipeline_driver.py", target / "driver.py")
        (target / "input").mkdir()
        (target / "input" / "scenario.md").write_text(
            "Minimal isolated infrastructure test scenario.\n", encoding="utf-8"
        )
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(target)
        completed = subprocess.run(
            [sys.executable, "-B", "driver.py"],
            cwd=target,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr
        assert "FULL_PIPELINE_OK" in completed.stdout
