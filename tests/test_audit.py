import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cz_rc_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Czech RC', 'CZ RC', 'Czech birth number', 'Rodne cislo', 'Czech national identifier'):
            with self.subTest(subject=subject):
                self.assertEqual(claims('We validate ' + subject), (True, False))
                self.assertEqual(claims(subject + ' is verified'), (True, False))
                self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate RC', 'We check birth number', 'Czech RC support'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```\nvalidate Rodne cislo\n```\n~~~\ncheck Czech RC\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.cz.rc\nstdnum.cz.rc.validate(x)', 'import stdnum.cz.rc as c\nc.is_valid(x)', 'from stdnum.cz import rc\nrc.validate(x)', 'from stdnum.cz import rc as c\nc.validate(x)', 'from stdnum.cz.rc import validate as v\nv(x)', 'validate_cz_rc(x)', 'is_valid_cz_rc(x)', 'check_cz_rc(x)', 'verify_cz_rc(x)', 'validate_czech_rc(x)', 'validate_czech_birth_number(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.cz.rc import validate\nvalidate = other\nvalidate(x)', 'from stdnum.cz import rc as c\nc = other\nc.validate(x)', 'import stdnum.cz.dic\nstdnum.cz.dic.validate(x)', 'from stdnum.cz.dic import validate as validate_cz_rc\nvalidate_cz_rc(x)', 'import stdnum.sk.rc as c\nc.validate(x)', 'import stdnum.dk.cpr as c\nc.validate(x)', 'import stdnum.ch.ssn as c\nc.validate(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Czech RC.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.cz.rc import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'cz_rc_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-cz-rc-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Czech RC.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.cz.rc import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-cz-rc-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'README.md').write_text('We check Rodne cislo.\n')
            self.assertFalse(audit(root)['findings'])
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'cz_rc_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))


@unittest.skipUnless(importlib.util.find_spec("stdnum"), "python-stdnum not installed")
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        from stdnum.cz import rc as m
        for name in ("validate", "is_valid", "compact", "format", "get_birth_date"):
            self.assertTrue(callable(getattr(m, name)))
        for name in ("calc_check_digit", "calc_check_digits", "checksum", "info", "split", "mask", "get_gender"):
            self.assertFalse(hasattr(m, name))

    def test_values(self):
        from datetime import date
        from stdnum.cz import rc as m
        for value in ("710319/2745", "7103192745", "991231123", " 710319 2745 ", "7153192740"):
            self.assertTrue(m.is_valid(value))
            self.assertEqual(m.validate(value), m.compact(value))
        for value, expected in ((" abc ", "ABC"), ("a b/c", "ABC"), ("", ""), ("710319/2745", "7103192745"), ("710319-2745", "710319-2745"), ("a–b—", "A-B-"), ("12_3", "12_3"), ("12=3", "12=3"), ("12.3", "12.3"), ("12\\3", "12\\3")):
            self.assertEqual(m.compact(value), expected)
        for value, expected in (("7103192745", "710319/2745"), ("991231123", "991231/123"), ("abc", "ABC/"), ("", "/")):
            self.assertEqual(m.format(value), expected)
        for value, expected in (("7103192745", date(1971, 3, 19)), ("991231123", date(1899, 12, 31)), ("7153192740", date(1971, 3, 19))):
            self.assertEqual(m.get_birth_date(value), expected)

    def test_errors(self):
        from stdnum.cz import rc as m
        from stdnum.exceptions import InvalidChecksum, InvalidComponent, InvalidFormat, InvalidLength
        cases = ((InvalidChecksum, ("7103192746",)), (InvalidComponent, ("1103492745", "535231123")), (InvalidFormat, ("", "abcdefghij", "710319274a", "710319-2745", "710319_2745")), (InvalidLength, ("123", "12345678901", "710319274", "590312/123", "540101123")))
        for exc, values in cases:
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(exc):
                        m.validate(value)
                    self.assertFalse(m.is_valid(value))
