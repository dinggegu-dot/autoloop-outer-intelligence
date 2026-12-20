"""测试磁盘客观真相校准器（会话后漂移检测）与隔离 Git Worktree 管理。"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from threadline.git_truth import (
    collect_disk_truth,
    compute_worktree_changeset,
    create_isolated_worktree,
    remove_isolated_worktree,
)


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
    (repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(repo), check=True)


class GitTruthTest(unittest.TestCase):
    def test_renamed_and_untracked_paths_are_not_display_strings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "repo"
            _init_git_repo(repo)
            name = " 代码 -> 新版.py "
            subprocess.run(["git", "mv", "app.py", name], cwd=repo, check=True)
            other = '未跟踪\n文件.txt'
            (repo / other).write_text("sample")
            truth = collect_disk_truth(repo, reference_ts=time.time() - 10)
            self.assertEqual({e["path"] for e in truth["modified_after_reference"]}, {name, other})
            self.assertEqual(len(truth["dirty_files"]), 2)

    def test_disk_truth_detects_post_session_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "demo"
            _init_git_repo(repo)
            ref_ts = time.time() - 5.0
            (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
            os.utime(repo / "app.py", (time.time(), time.time()))

            truth = collect_disk_truth(repo, reference_ts=ref_ts)
            self.assertTrue(truth["is_git_repo"])
            self.assertEqual(len(truth["dirty_files"]), 1)
            self.assertEqual(truth["dirty_files"][0]["path"], "app.py")
            self.assertEqual(len(truth["modified_after_reference"]), 1)
            self.assertIn("print('v2')", truth["diff_excerpt"])

    def test_isolated_worktree_and_changeset_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            _init_git_repo(repo)
            wt_dest = root / "wt_1"
            wt_path, base_sha = create_isolated_worktree(repo, wt_dest)
            try:
                (wt_path / "app.py").write_text("print('worktree-v2')\n", encoding="utf-8")
                (wt_path / "new.txt").write_text("hello\n", encoding="utf-8")
                cs = compute_worktree_changeset(wt_path, base_sha=base_sha)
                self.assertEqual(cs["modified_or_added"], ["app.py", "new.txt"])
                self.assertEqual(len(cs["digest"]), 64)
                # 主目录应毫发无损
                self.assertEqual((repo / "app.py").read_text(encoding="utf-8"), "print('v1')\n")
                self.assertFalse((repo / "new.txt").exists())
            finally:
                remove_isolated_worktree(repo, wt_path)
            self.assertFalse(wt_path.exists())

    def test_worktree_rejects_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            _init_git_repo(repo)
            wt_path, base_sha = create_isolated_worktree(repo, root / "wt_sym")
            try:
                (wt_path / "evil_link").symlink_to("/etc/hosts")
                with self.assertRaises(RuntimeError):
                    compute_worktree_changeset(wt_path, base_sha=base_sha)
            finally:
                remove_isolated_worktree(repo, wt_path)


if __name__ == "__main__":
    unittest.main()
