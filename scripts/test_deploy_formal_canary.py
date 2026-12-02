"""用两代合成构建包验证升级与回退的资源检查。"""

from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import deploy_formal_canary as deploy


class CanaryUpgradeTests(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        root = Path(resources.enter_context(tempfile.TemporaryDirectory()))
        self.recovery = root / "state" / "deploy-before"
        self.recovery.mkdir(parents=True)
        self.original = self.recovery / "outer-canary-original"
        self.live = {"front": root / "live-front", "side": root / "live-side"}
        self.candidate = {"front": root / "next-front", "side": root / "next-side"}
        self.write_bundle(self.live, modular=False)
        self.write_bundle(self.candidate, modular=True)
        self.old_state = deploy.code_state(self.live)
        self.new_state = deploy.code_state(self.candidate)
        self.probes = []
        self.unavailable = None
        resources.enter_context(redirect_stdout(StringIO()))
        resources.enter_context(patch.multiple(
            deploy,
            APP=self.live["front"], STATE=self.recovery.parent, CANARY=self.live["side"],
            require_candidate=Mock(return_value=root), read_recovery=Mock(return_value={}),
            canary_config=Mock(return_value=((39001, 39002), ("front", "side", "gateway"))),
            launch=Mock(return_value=True), stop_canary=Mock(), start_canary=Mock(),
            build_upgrade=Mock(return_value=self.candidate), read_legacy=self.read_legacy,
            read_state=Mock(return_value={"synthetic-legacy-ticket"}), read_side_state=self.side_state,
        ))

    @staticmethod
    def write_bundle(roots, *, modular):
        front, side = roots["front"], roots["side"]
        ui = front / "outer-canary"
        ui.mkdir(parents=True)
        assets = deploy.TEAM_ASSETS if modular else deploy.LEGACY_TEAM_ASSETS
        source = b'<script type="module"' if modular else b'<script defer'
        (ui / "index.html").write_bytes(source + b' src="/outer-canary/app.js"></script>')
        for name in assets:
            path = ui / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic asset")
        (front / "index.html").write_bytes(
            b'id="outer-canary-submit" ' + deploy.TEAM_BUTTON + b" " + deploy.AUTHORIZED_GOAL,
        )
        for name in (*deploy.FRONT_FILES, *deploy.ADDITIONS):
            path = front / name
            if not path.exists():
                path.write_bytes(b"synthetic front source")
        (side / "app").mkdir(parents=True)
        for name in deploy.SIDE_FILES[1:]:
            (side / name).write_bytes(b"synthetic side source")

    def read_legacy(self):
        front = self.live["front"]

        def fetch(path):
            page = (front / "outer-canary/index.html").read_bytes()
            self.probes.append((b'type="module"' in page, path))
            if path == self.unavailable:
                raise HTTPError(path, 503, "synthetic unavailable", None, None)
            if path == "/workbench":
                return page
            if path == "/":
                return (front / "index.html").read_bytes()
            try:
                return (front / path.removeprefix("/")).read_bytes()
            except FileNotFoundError:
                raise HTTPError(path, 404, "synthetic missing", None, None) from None

        def get(path):
            self.assertEqual(path, "/api/outer-canary/drafts")
            return {"enabled": True, "goal_team_enabled": True, "drafts": []}

        return fetch, get, {"synthetic-legacy-ticket"}

    @staticmethod
    def side_state(*, backup=None, **_):
        if backup is not None:
            backup.mkdir()
        return {"outer_tickets": {"synthetic-team-ticket"}}

    def test_upgrade_from_old_bundle_and_manual_rollback(self):
        deploy.upgrade(self.original, "a" * 40)
        self.assertEqual(deploy.code_state(self.live), self.new_state)
        (backup,) = self.recovery.glob("outer-canary-upgrade-*")
        deploy.rollback_upgrade(backup)
        self.assertEqual(deploy.code_state(self.live), self.old_state)
        self.assertIn((True, "/outer-canary/frontend/config.js"), self.probes)
        self.assertNotIn((False, "/outer-canary/frontend/config.js"), self.probes)
        self.assertEqual(self.probes[-1], (False, "/outer-canary/task_presentation.js"))

    def test_new_asset_failure_automatically_restores_old_bundle(self):
        self.unavailable = "/outer-canary/frontend/team_stats_panel.js"
        with self.assertRaisesRegex(HTTPError, "503"):
            deploy.upgrade(self.original, "a" * 40)
        self.assertEqual(deploy.code_state(self.live), self.old_state)
        self.assertIn((True, self.unavailable), self.probes)
        self.assertNotIn((False, self.unavailable), self.probes)
        self.assertEqual(self.probes[-1], (False, "/outer-canary/task_presentation.js"))

    def test_previous_modular_bundle_uses_its_core_assets_before_and_after_upgrade(self):
        ui = self.live['front'] / 'outer-canary'
        (ui / 'index.html').write_text('<script type="module" src="/outer-canary/app.js"></script>')
        for name in deploy.MODULAR_TEAM_CORE:
            path = ui / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'prior module')
        prior_state = deploy.code_state(self.live)
        deploy.upgrade(self.original, 'a' * 40)
        self.assertEqual(deploy.code_state(self.live), self.new_state)
        (backup,) = self.recovery.glob('outer-canary-upgrade-*')
        deploy.rollback_upgrade(backup)
        self.assertEqual(deploy.code_state(self.live), prior_state)
        self.assertEqual(self.probes.count((True, '/outer-canary/frontend/team_stats_panel.js')), 1)


class CandidateLayoutTests(unittest.TestCase):
    def test_checks_front_module_and_side_package_before_switching(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp)
            CanaryUpgradeTests.write_bundle({'front': bundle / 'front', 'side': bundle}, modular=True)
            for name in deploy.CANARY_RUNTIME_SOURCES:
                path = bundle / 'app' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'synthetic required module')
            deploy.require_candidate_layout(bundle)

            candidates = (
                'front/outer-canary/frontend/decision_board.js',
                'app/outer_decision_http.py',
                'app/superagent/agy_sdk/workspace_access.py',
                'app/superagent/agy_sdk/cli_backend.py',
            )
            for name in candidates:
                with self.subTest(name=name):
                    path = bundle / name
                    content = path.read_bytes()
                    path.unlink()
                    with self.assertRaisesRegex(RuntimeError, name):
                        deploy.require_candidate_layout(bundle)
                    path.write_bytes(content)
