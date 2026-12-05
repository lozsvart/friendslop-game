"""Tests. The saved login goes to a temporary folder, never the real ~/.config."""

import atexit
import os
import shutil
import tempfile

_config = tempfile.mkdtemp(prefix="friendslop-test-config-")
os.environ["FRIENDSLOP_CONFIG_DIR"] = _config
atexit.register(shutil.rmtree, _config, ignore_errors=True)
