"""Tests voor tools/ghcr.sh, de gedeelde shell van de workflows release.yml
en image.yml: image_label en version_from_tag, met een nep-docker.

Draaien vanuit de hoofdmap:
    python3 -m unittest discover -s tests
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GHCR = ROOT / "tools" / "ghcr.sh"

# Een nep-docker: wat 'docker buildx imagetools inspect' teruggeeft, hangt af
# van MODE. Daarna roept het script image_label aan zoals de workflows doen.
SCRIPT = r'''
set -e
source "$GHCR"
docker() {
  case "$MODE" in
    ok)       echo '{"linux/amd64":{"config":{"Labels":{"org.x":"abc"}}}}' ;;
    warnok)   echo "WARNING: iets" >&2; echo '{"config":{"Labels":{"org.x":"abc"}}}' ;;
    notfound) echo "ERROR: ghcr.io/robtolboom/finapp:1: not found" >&2; return 1 ;;
    manifest) echo "ERROR: manifest unknown" >&2; return 1 ;;
    generic)  printf 'ERROR: eerste regel\nunknown: unknown error\n' >&2; return 1 ;;
    denied)   echo "ERROR: denied: requested access to the resource is denied" >&2; return 1 ;;
    forbid)   echo "ERROR: failed to authorize: unexpected status: 403 Forbidden" >&2; return 1 ;;
    helper)   echo 'exec: "docker-credential-x": executable file not found in $PATH' >&2; return 1 ;;
    nolabel)  echo '{"config":{"Labels":{}}}' ;;
  esac
}
if image_label ghcr.io/robtolboom/finapp:1 org.x $ARG; then
  echo "BESTAAT $label"
else
  echo "BESTAAT NIET"
fi
'''


@unittest.skipUnless(shutil.which("bash"), "bash ontbreekt")
class ImageLabelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_case(self, mode, arg=""):
        env = dict(os.environ, GHCR=str(GHCR), MODE=mode, ARG=arg, RUNNER_TEMP=self.tmp)
        return subprocess.run(["bash", "-c", SCRIPT], env=env, capture_output=True, text=True)

    def assertResult(self, mode, arg, code, text):
        p = self.run_case(mode, arg)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        self.assertIn(text, p.stdout)

    def test_found(self):
        self.assertResult("ok", "", 0, "BESTAAT abc")

    def test_warning_on_stderr_does_not_break_the_json(self):
        self.assertResult("warnok", "", 0, "BESTAAT abc")

    def test_not_found(self):
        self.assertResult("notfound", "", 0, "BESTAAT NIET")
        self.assertResult("manifest", "", 0, "BESTAAT NIET")

    def test_other_error_stops(self):
        # een storing bij GHCR is geen 'bestaat niet': de stap stopt
        self.assertResult("generic", "", 1, "::error::Kan ghcr.io/robtolboom/finapp:1 niet lezen: unknown: unknown error")
        self.assertResult("generic", "toegang", 1, "::error::")

    def test_access_errors_only_count_as_absent_with_toegang(self):
        self.assertResult("denied", "", 1, "::error::")
        self.assertResult("forbid", "", 1, "::error::")
        self.assertResult("denied", "toegang", 0, "BESTAAT NIET")
        self.assertResult("forbid", "toegang", 0, "BESTAAT NIET")

    def test_missing_credential_helper_is_not_absent(self):
        # 'not found' zonder dubbele punt ervoor is geen ontbrekend image
        self.assertResult("helper", "toegang", 1, "::error::")

    def test_missing_label_stops(self):
        self.assertResult("nolabel", "", 1, "label org.x is niet te lezen")


@unittest.skipUnless(shutil.which("bash"), "bash ontbreekt")
class VersionFromTagTest(unittest.TestCase):
    def version(self, tag):
        env = dict(os.environ, GHCR=str(GHCR), TAG=tag)
        return subprocess.run(["bash", "-c", 'set -e; source "$GHCR"; version_from_tag; echo "$VERSION"'],
                              env=env, capture_output=True, text=True)

    def test_good_tag(self):
        p = self.version("v1.2.3")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "1.2.3"))

    def test_other_forms_stop(self):
        for tag in ("1.2.3", "v1.2", "v1.2.3-rc1", "dev", ""):
            p = self.version(tag)
            self.assertEqual(p.returncode, 1, tag)
            self.assertIn("::error::", p.stdout)


if __name__ == "__main__":
    unittest.main()
