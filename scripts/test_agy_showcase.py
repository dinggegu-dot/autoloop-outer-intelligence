"""核对首页图片、展示锚点、源码链接和对外运行边界。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CHART_TAG = '{http://www.w3.org/2000/svg}'
PINNED_ROOT = 'https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/'
LINKS = re.compile(r'(?<!!)\[[^\]\n]+\]\(([^()\n]+)\)')
IMAGE = re.compile(r'^!\[[^\]\n]+\]\(docs/assets/([^()/]+)\)$', re.MULTILINE)
RECORD_ROW = re.compile(r'^\| `([^ `]+)` \| \[[^\]\n]+\]\(\.\./README\.md#([^)]+)\) \| `([a-f0-9]{64})` \|$', re.MULTILINE)
SOURCE_FILES = {
    '网页工作台/frontend/ticket_sections.js',
    '网页工作台/server.py',
    '网页工作台/outer_workbench.py',
    '网页工作台/outer_channels.py',
    '网页工作台/superagent/agy_sdk/confirmation_funnel.py',
    '网页工作台/superagent/agy_sdk/agents.py',
    '网页工作台/superagent/agy_sdk/cli_backend.py',
    '网页工作台/superagent/test_agy_cli_backend.py',
    '网页工作台/superagent/test_agy_superagent.py',
}
OUTDATED_CLAIMS = re.compile(
    r'双端一键|双端一致|按推荐方案直接开工|串行深度\s*[=＝]\s*2|'
    r'0\s*(?:秒|等待)|1\.1\s*[x～倍]|2x\s*→\s*1x|'
    r'零回归|同一秒并跑|大任务比单跑更快|'
    r'免账号|无需(?:账号|登录)|复用本机 Antigravity Google 账号登录态|'
    r'CLI（免 API Key，默认首选）|已(?:在线接通|接通真实账号)'
)


def sections(text: str) -> dict[str, str]:
    return {title.lower().replace(' ', '-'): body
            for title, body in re.findall(r'^## (.+)\n([\s\S]*?)(?=^## |\Z)', text, re.MULTILINE)}


class ShowcaseTests(unittest.TestCase):
    def check_showcase(self, project: Path) -> set[str]:
        readme = (project / 'README.md').read_text(encoding='utf-8')
        verification = (project / 'docs/showcase-verification.md').read_text(encoding='utf-8')
        assets = project / 'docs/assets'
        files = {f.name for f in assets.iterdir() if f.is_file()}
        self.assertEqual(len(files), 8)
        self.assertEqual(sum(name.endswith('.svg') for name in files), 6)
        self.assertEqual(sum(name.endswith('.png') for name in files), 2)
        self.assertCountEqual(IMAGE.findall(readme), files)
        headings = sections(readme)
        rows = RECORD_ROW.findall(verification)
        self.assertCountEqual([filename for filename, _, _ in rows], files)
        for file, anchor, expected_digest in rows:
            with self.subTest(asset=file):
                self.assertIn(file, IMAGE.findall(headings[anchor]))
                self.assertEqual(hashlib.sha256((assets / file).read_bytes()).hexdigest(), expected_digest)
        for target in LINKS.findall(readme):
            if target.startswith('#'):
                self.assertIn(target[1:], headings)
        text = [readme, verification]
        self.assertIn('飞书负责提醒', readme)
        self.assertIn('本次澄清送入模型', readme)
        self.assertIn('另行批准', readme)
        for path in assets.glob('*.svg'):
            svg = ElementTree.parse(path).getroot()
            self.assertEqual(svg.tag, CHART_TAG + 'svg')
            for tag in ('title', 'desc'):
                self.assertTrue(svg.findtext(CHART_TAG + tag))
            self.assertTrue(svg.get('viewBox'))
            self.assertTrue(svg.findall('.//' + CHART_TAG + 'text'))
            self.assertFalse({CHART_TAG + 'script', CHART_TAG + 'foreignObject'} & {child.tag for child in svg.iter()})
            text.append(' '.join(svg.itertext()))
        self.assertIsNone(OUTDATED_CLAIMS.search('\n'.join(text)))
        return files

    def test_v2_readme_assets_anchors_hashes_and_sources(self):
        self.check_showcase(ROOT)
        paths = [
            ROOT / 'README.md',
            ROOT / 'docs/showcase-verification.md',
            ROOT / 'docs/architecture/agy-superagent-v3.md',
        ]
        for path in paths:
            self.assertIsNone(OUTDATED_CLAIMS.search(path.read_text(encoding='utf-8')))
            for target in LINKS.findall(path.read_text(encoding='utf-8')):
                if not target.startswith(('https://', 'http://', '#')):
                    self.assertTrue((path.parent / target.split('#', 1)[0]).is_file(), target)
        verification = paths[1].read_text(encoding='utf-8')
        self.assertTrue(SOURCE_FILES <= {link.removeprefix('../') for link in LINKS.findall(verification)})

        showcase_tree = os.environ.get('AUTOLOOP_SHOWCASE_TREE')
        if showcase_tree:
            self.check_showcase_branch(Path(showcase_tree))

    def check_showcase_branch(self, showcase: Path):
        for file in self.check_showcase(showcase):
            self.assertEqual((showcase / 'docs/assets' / file).read_bytes(), (ROOT / 'docs/assets' / file).read_bytes())
        docs = [showcase / 'README.md', showcase / 'docs/showcase-verification.md']
        pinned = []
        for path in docs:
            for target in LINKS.findall(path.read_text(encoding='utf-8')):
                if target.startswith(PINNED_ROOT):
                    pin, relative = target[len(PINNED_ROOT):].split('/', 1)
                    self.assertRegex(pin, r'^[a-f0-9]{40}$')
                    subprocess.run(['git', 'cat-file', '-e', f'{pin}:{relative}'], cwd=ROOT, check=True)
                    pinned.append((pin, relative))
                elif not target.startswith(('https://', 'http://', '#')):
                    self.assertTrue((path.parent / target.split('#', 1)[0]).is_file(), target)
        self.assertEqual(len({pin for pin, _ in pinned}), 1)
        self.assertTrue(SOURCE_FILES <= {relative for _, relative in pinned})
