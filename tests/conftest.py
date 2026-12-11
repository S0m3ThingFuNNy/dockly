"""Test setup: every test run uses a throw-away data folder (config, action log, templates, dockly.log) and never touches
your real agent/ files."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="dockly-test-")
os.environ["DOCKLY_HOME"] = _tmp             # DATA: action-log.jsonl, templates.local.json, dockly.log
os.environ["DOCKLY_CONFIG"] = str(Path(_tmp) / "config.json")
os.environ["DOCKLY_NO_MEDIA"] = "1"          # no Windows media / volume calls during tests
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
