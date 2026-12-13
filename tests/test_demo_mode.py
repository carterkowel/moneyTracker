"""Demo mode, the setup of the live demo, checked in a process of its own (see demo_checks.py)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def test_demo_mode(tmp_path):
    personal = tmp_path / "personal"
    env = {**os.environ, "MONEYTRACKER_MODE": "demo", "MONEYTRACKER_DATA_DIR": str(personal),
           "MONEYTRACKER_SANDBOX_DIR": str(tmp_path / "sandboxes")}
    env.pop("MONEYTRACKER_DEMO_SECRET", None)
    result = subprocess.run(
        [sys.executable, os.path.join(HERE, "demo_checks.py")],
        env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "demo checks passed" in result.stdout
    assert not personal.exists()
