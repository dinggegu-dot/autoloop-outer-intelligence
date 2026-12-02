"""仅用模拟文件元数据和验签回执测试可执行文件授权。"""
import stat
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from superagent.agy_sdk import cli_backend


class AgyExecutableTrustTests(unittest.TestCase):
    def test_signature_requirement_is_enforced_by_codesign(self):
        candidate = Path('/synthetic/bin/agy')
        with (
            patch.object(cli_backend.sys, 'platform', 'darwin'),
            patch.object(cli_backend, '_valid_executable', return_value=cli_backend._CODESIGN_EXEC),
            patch.object(cli_backend.subprocess, 'run') as run,
        ):
            run.side_effect = (
                SimpleNamespace(returncode=3),
                subprocess.TimeoutExpired('codesign', 8),
                SimpleNamespace(returncode=0),
                SimpleNamespace(returncode=3),
            )
            self.assertFalse(cli_backend._verify_google_codesign(candidate))
            self.assertFalse(cli_backend._verify_google_codesign(candidate))
            self.assertTrue(cli_backend._verify_google_codesign(candidate))
            self.assertFalse(cli_backend._verify_google_codesign(candidate))

        command = run.call_args.args[0]
        self.assertEqual(command[0], '/usr/bin/codesign')
        self.assertTrue({'--verify', '--strict', '--all-architectures'}.issubset(command))
        requirement = command[command.index('--test-requirement') + 1]
        self.assertTrue(requirement.startswith('=anchor apple generic'))
        self.assertIn('identifier "agy"', requirement)
        self.assertIn('1.2.840.113635.100.6.2.6', requirement)
        self.assertIn('1.2.840.113635.100.6.1.13', requirement)
        self.assertIn('certificate leaf[subject.OU] = "EQHXZ8M8AV"', requirement)
        self.assertEqual(command[-2:], ['--', str(candidate)])
        self.assertEqual(run.call_args.kwargs['env'], {'PATH': '/usr/bin:/bin'})
        self.assertEqual(run.call_count, 4)

    def test_mutable_or_symlink_path_never_reaches_signature_verification(self):
        candidate = Path('/synthetic/bin/agy')
        parent = candidate.parent
        directory = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0)
        executable = SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)
        for path, metadata in (
            (parent, SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=501)),
            (parent, SimpleNamespace(st_mode=stat.S_IFDIR | 0o775, st_uid=0)),
            (candidate, SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=501)),
            (candidate, SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_uid=0)),
            (parent, SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_uid=0)),
        ):
            with (
                self.subTest(path=path, mode=metadata.st_mode, uid=metadata.st_uid),
                patch.object(Path, 'lstat', autospec=True) as lstat,
                patch.object(cli_backend, '_no_extended_acl', return_value=True),
                patch.object(cli_backend.os, 'access', return_value=True),
                patch.object(cli_backend, '_verify_google_codesign', return_value=True) as verify,
            ):
                lstat.side_effect = lambda p: metadata if p == path else executable if p == candidate else directory
                self.assertIsNone(cli_backend._valid_agy_executable(candidate))
                verify.assert_not_called()

    def test_root_protected_candidate_still_requires_a_valid_signature(self):
        candidate = Path('/synthetic/bin/agy')
        directory = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0)
        executable = SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)
        with (
            patch.object(Path, 'lstat', autospec=True) as lstat,
            patch.object(cli_backend, '_no_extended_acl', return_value=True) as acl_check,
            patch.object(cli_backend.os, 'access', return_value=True),
            patch.object(cli_backend, '_verify_google_codesign', side_effect=(False, True)) as verify,
        ):
            lstat.side_effect = lambda p: executable if p == candidate else directory
            self.assertIsNone(cli_backend._valid_agy_executable(candidate))
            self.assertEqual(cli_backend._valid_agy_executable(candidate), candidate)
            acl_check.side_effect = lambda p: p != candidate.parent
            self.assertIsNone(cli_backend._valid_agy_executable(candidate))

        self.assertEqual(verify.call_count, 2)
