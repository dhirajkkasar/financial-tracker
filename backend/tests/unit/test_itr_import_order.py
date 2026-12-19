import subprocess
import sys


def test_the_assembler_can_be_imported_first():
    # A fresh interpreter: inside pytest another module has usually broken the cycle.
    r = subprocess.run([sys.executable, "-c", "import app.services.itr_assembler"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
