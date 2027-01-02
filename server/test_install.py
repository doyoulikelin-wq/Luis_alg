"""Validate deployment input without secrets, services or any installation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class DeploymentTests(unittest.TestCase):
    def test_runtime_manifest(self):
        command = ['bash', 'install.sh', '--check']
        actual = subprocess.check_output(command, cwd=ROOT, text=True).splitlines()
        tools = {'service_replay.py', 'check_catalog.py', 'material_excerpts.py', 'material_excerpt_index.json',
                 'prepare_material_corpus.py'}
        expected = {p.name for p in ROOT.iterdir()
                    if p.suffix in {'.py', '.js', '.json', '.html', '.css'}
                    and not p.name.startswith(('test_', 'build_')) and p.name not in tools}
        self.assertCountEqual(actual, expected | {'Birthplace-LICENSE.txt'})

        # Check the runtime bundle on its own. No deployment secrets or DAO packages.
        with tempfile.TemporaryDirectory() as stage:
            for name in actual + ['install.sh']:
                shutil.copyfile(ROOT / name, Path(stage, name))
            subprocess.run(command, cwd=stage, stdout=subprocess.DEVNULL, check=True)
            Path(stage, 'server.py').unlink()
            missing = subprocess.run(command, cwd=stage, capture_output=True, text=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('server.py', missing.stderr)
