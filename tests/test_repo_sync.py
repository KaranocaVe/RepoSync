from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "repo_sync.py"
MODULE_SPEC = importlib.util.spec_from_file_location("repo_sync", MODULE_PATH)
assert MODULE_SPEC and MODULE_SPEC.loader
repo_sync = importlib.util.module_from_spec(MODULE_SPEC)
sys.modules[MODULE_SPEC.name] = repo_sync
MODULE_SPEC.loader.exec_module(repo_sync)


class LocalTestTargetClient(repo_sync.BaseTargetClient):
    platform_name = "localtest"
    web_base = "https://mirror.example"

    def __init__(self, remote_url: str):
        super().__init__("token")
        self.remote_url = remote_url

    def authenticated_git_url(self, namespace: str, repo_name: str) -> str:
        return self.remote_url

    def git_http_extra_headers(self) -> list[str]:
        return []


class ConfigTests(unittest.TestCase):
    def test_load_config_defaults_rewrite_readme_links_false(self) -> None:
        config = """
defaults:
  release_limit: 1
  max_parallel: 1
repos:
  - id: sample
    source:
      full_name: owner/repo
      private: false
    targets:
      gitcode:
        enabled: true
        namespace: mirror
        name: repo
        visibility: public
"""
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            config_path = Path(tmp_dir_name) / "repos.yaml"
            config_path.write_text(config, encoding="utf-8")
            _, entries = repo_sync.load_config(config_path)
        self.assertFalse(entries[0]["targets"]["gitcode"]["rewrite_readme_links"])

    def test_load_config_keeps_explicit_rewrite_readme_links_true(self) -> None:
        config = """
defaults:
  release_limit: 1
  max_parallel: 1
repos:
  - id: sample
    source:
      full_name: owner/repo
      private: false
    targets:
      gitcode:
        enabled: true
        namespace: mirror
        name: repo
        visibility: public
        rewrite_readme_links: true
"""
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            config_path = Path(tmp_dir_name) / "repos.yaml"
            config_path.write_text(config, encoding="utf-8")
            _, entries = repo_sync.load_config(config_path)
        self.assertTrue(entries[0]["targets"]["gitcode"]["rewrite_readme_links"])


class RewriteTests(unittest.TestCase):
    def test_gitcode_uses_plain_remote_url_and_auth_header(self) -> None:
        client = repo_sync.GitCodeTargetClient("token-value")
        client._login = "karanocave"
        self.assertEqual(client.authenticated_git_url("mirror", "repo"), "https://gitcode.com/mirror/repo.git")
        headers = client.git_http_extra_headers()
        self.assertEqual(len(headers), 1)
        self.assertTrue(headers[0].startswith("AUTHORIZATION: Basic "))
        self.assertNotIn("token-value", headers[0])

    def test_gitcode_rewrites_same_repo_links_only(self) -> None:
        client = repo_sync.GitCodeTargetClient("token")
        content = "\n".join(
            [
                "repo https://github.com/owner/repo",
                "clone https://github.com/owner/repo.git",
                "blob https://github.com/owner/repo/blob/main/docs/guide.md#L1",
                "tree https://github.com/owner/repo/tree/main/docs",
                "web-raw https://github.com/owner/repo/raw/refs/heads/main/tools/install.sh",
                "raw https://raw.githubusercontent.com/owner/repo/main/assets/logo.svg",
                "external https://github.com/other/repo/blob/main/README.md",
                "issues https://github.com/owner/repo/issues/1",
                "download https://github.com/owner/repo/releases/download/v1.0.0/app.tar.gz",
            ]
        )
        rewritten, replacements = repo_sync.rewrite_readme_links(
            content,
            source_full_name="owner/repo",
            client=client,
            namespace="mirror",
            repo_name="repo",
        )
        self.assertEqual(replacements, 6)
        self.assertIn("https://gitcode.com/mirror/repo", rewritten)
        self.assertIn("https://gitcode.com/mirror/repo.git", rewritten)
        self.assertIn("https://gitcode.com/mirror/repo/blob/main/docs/guide.md#L1", rewritten)
        self.assertIn("https://gitcode.com/mirror/repo/tree/main/docs", rewritten)
        self.assertIn("https://api.gitcode.com/api/v5/repos/mirror/repo/raw/tools/install.sh?ref=main", rewritten)
        self.assertIn("https://api.gitcode.com/api/v5/repos/mirror/repo/raw/assets/logo.svg?ref=main", rewritten)
        self.assertIn("https://github.com/other/repo/blob/main/README.md", rewritten)
        self.assertIn("https://github.com/owner/repo/issues/1", rewritten)
        self.assertIn("https://github.com/owner/repo/releases/download/v1.0.0/app.tar.gz", rewritten)

    def test_gitcode_rewrites_verified_release_and_archive_routes(self) -> None:
        source = "https://github.com/owner/repo"
        target = "https://gitcode.com/mirror/repo"
        target_api = "https://api.gitcode.com/api/v5/repos/mirror/repo"
        raw = "https://raw.gitcode.com/mirror/repo"
        cases = {
            f"{source}/releases": f"{target}/releases",
            f"{source}/releases/latest": f"{target}/releases/latest",
            f"{source}/releases/tag/v2.0.0#notes": f"{target}/releases/v2.0.0#notes",
            f"{source}/releases/download/v2.0.0/app%20(arm).zip": f"{target}/releases/download/v2.0.0/app%20%28arm%29.zip",
            f"{source}/releases/latest/download/checksums.txt": f"{target}/releases/download/v2.0.0/checksums.txt",
            f"{source}/releases/download/v1.0.0/missing.zip": f"{source}/releases/download/v1.0.0/missing.zip",
            f"{source}/releases/tag/v1.0.0": f"{source}/releases/tag/v1.0.0",
            f"{source}/archive/refs/tags/v2.0.0.tar.gz": f"{raw}/archive/refs/heads/v2.0.0.tar.gz",
            "https://codeload.github.com/owner/repo/zip/refs/heads/main": f"{raw}/archive/refs/heads/main.zip",
            f"{source}/compare/v1.0.0...v2.0.0": f"{target}/compare/v1.0.0...v2.0.0",
            "https://api.github.com/repos/owner/repo/releases/latest": f"{target_api}/releases/latest",
            "git@github.com:owner/repo.git": "git@gitcode.com:mirror/repo.git",
            "../../releases": f"{target}/releases",
            f"{source}/wiki/Install": f"{source}/wiki/Install",
            f"{source}/pull/1": f"{source}/pull/1",
            "https://github.com/user-attachments/assets/id": "https://github.com/user-attachments/assets/id",
        }
        content = " ".join(f"[link]({url})" for url in cases)
        context = repo_sync.LinkContext(
            default_branch="main", refs=("main",),
            release_assets={"v2.0.0": {"app (arm).zip", "checksums.txt"}},
            latest_release="v2.0.0",
        )
        args = dict(source_full_name="owner/repo", client=repo_sync.GitCodeTargetClient("token"),
                    namespace="mirror", repo_name="repo", context=context)
        rewritten, replacements = repo_sync.rewrite_readme_links(content, **args)
        self.assertEqual(rewritten, " ".join(f"[link]({url})" for url in cases.values()))
        self.assertEqual(replacements, sum(key != value for key, value in cases.items()))
        self.assertEqual(repo_sync.rewrite_readme_links(rewritten, **args), (rewritten, 0))

    def test_gitcode_raw_keeps_fragment_query_and_full_refs(self) -> None:
        content = (
            'curl "https://github.com/owner/repo/raw/refs/heads/feature/docs/path/install.sh#$(date +%s)"\n'
            "https://raw.githubusercontent.com/owner/repo/HEAD/install.ps1\n"
            "[asset](https://github.com/owner/repo/blob/main/assets/File%20(1).png?raw=true&x=one%20two#icon)"
        )
        raw = "https://api.gitcode.com/api/v5/repos/mirror/repo/raw"
        rewritten, count = repo_sync.rewrite_readme_links(
            content, source_full_name="owner/repo", client=repo_sync.GitCodeTargetClient("token"),
            namespace="mirror", repo_name="repo",
            context=repo_sync.LinkContext(default_branch="main", refs=("feature/docs", "main")),
        )
        self.assertEqual(count, 3)
        self.assertEqual(
            rewritten,
            f'curl "{raw}/path/install.sh?ref=feature%2Fdocs#$(date +%s)"\n'
            f"{raw}/install.ps1\n"
            f"[asset]({raw}/assets/File%20%281%29.png?x=one%20two#icon)",
        )

    def test_gitcode_upload_candidate_parsing_tolerates_malformed_url(self) -> None:
        client = repo_sync.GitCodeTargetClient("token")
        candidates = client.extract_upload_candidates({"upload_url": "https://[bad-upload-url"})
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["strategy"], "raw")
        self.assertEqual(candidates[1]["strategy"], "multipart")

    def test_gitcode_rewrite_ignores_invalid_ipv6_placeholder_urls(self) -> None:
        client = repo_sync.GitCodeTargetClient("token")
        content = "\n".join(
            [
                "placeholder http://[serverAddr]:7500 should stay",
                "placeholder https://[serverAddr]:7500 should stay",
                "repo https://github.com/fatedier/frp/blob/master/README.md",
            ]
        )
        rewritten, replacements = repo_sync.rewrite_readme_links(
            content,
            source_full_name="fatedier/frp",
            client=client,
            namespace="karanocave",
            repo_name="frp",
        )
        self.assertEqual(replacements, 1)
        self.assertIn("http://[serverAddr]:7500", rewritten)
        self.assertIn("https://[serverAddr]:7500", rewritten)
        self.assertIn("https://gitcode.com/karanocave/frp/blob/master/README.md", rewritten)

    def test_gitee_rewrites_same_repo_links_only(self) -> None:
        client = repo_sync.GiteeTargetClient("token")
        content = (
            "See https://github.com/owner/repo/tree/main/src "
            "and https://raw.githubusercontent.com/owner/repo/refs/heads/main/README.md"
        )
        rewritten, replacements = repo_sync.rewrite_readme_links(
            content,
            source_full_name="owner/repo",
            client=client,
            namespace="mirror",
            repo_name="repo",
        )
        self.assertEqual(replacements, 2)
        self.assertIn("https://gitee.com/mirror/repo/tree/main/src", rewritten)
        self.assertIn("https://gitee.com/mirror/repo/raw/main/README.md", rewritten)


class ReadmeSelectionTests(unittest.TestCase):
    def test_gitcode_selects_tracked_localized_and_nested_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            root = Path(tmp_dir_name)
            repo_sync.run_command(["git", "init", str(root)])
            files = ["README.md", "README_zh.md", "docs/Guide.mdx", "vendor/lib/README.md", "tools/install.sh"]
            for name in [*files, "untracked.md"]:
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text("test", encoding="utf-8")
            (root / "alias.md").symlink_to("README.md")
            repo_sync.run_command(repo_sync.git_repo_command(root, "add", "--", *files, "alias.md"))
            actual = repo_sync.find_rewrite_docs(root, all_docs=True)
            self.assertEqual({str(path.relative_to(root)) for path in actual}, set(files[:3]))

    def test_find_root_readme_path_prefers_priority_case_insensitive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            root_dir = Path(tmp_dir_name)
            (root_dir / "README.rst").write_text("rst", encoding="utf-8")
            (root_dir / "readme.MD").write_text("md", encoding="utf-8")
            selected = repo_sync.find_root_readme_path(root_dir)
        self.assertIsNotNone(selected)
        self.assertEqual(selected.name, "readme.MD")

    def test_find_root_readme_path_returns_none_without_root_readme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            root_dir = Path(tmp_dir_name)
            (root_dir / "docs").mkdir()
            self.assertIsNone(repo_sync.find_root_readme_path(root_dir))


class ReadmeRewriteGitFlowTests(unittest.TestCase):
    def test_rewrite_target_readme_links_commits_and_pushes_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            remote_dir = tmp_dir / "remote.git"
            seed_dir = tmp_dir / "seed"
            repo_sync.run_command(["git", "init", "--bare", str(remote_dir)], safe_command="git init --bare remote.git")
            repo_sync.run_command(
                ["git", "clone", remote_dir.as_uri(), str(seed_dir)],
                safe_command="git clone [redacted-url] seed",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "checkout", "-b", "main"),
                safe_command=f"git -C {seed_dir} checkout -b main",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "config", "user.name", "seed"),
                safe_command=f"git -C {seed_dir} config user.name seed",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "config", "user.email", "seed@example.com"),
                safe_command=f"git -C {seed_dir} config user.email seed@example.com",
            )
            (seed_dir / "README.md").write_text(
                "Docs: https://github.com/source/repo/blob/main/docs/guide.md\n",
                encoding="utf-8",
            )
            (seed_dir / "README_zh.md").write_text(
                "下载：https://github.com/source/repo/releases/tag/v2\n",
                encoding="utf-8",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "add", "--", "README.md", "README_zh.md"),
                safe_command=f"git -C {seed_dir} add -- README.md README_zh.md",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "commit", "-m", "seed"),
                safe_command=f"git -C {seed_dir} commit -m seed",
            )
            repo_sync.run_command(
                repo_sync.git_repo_command(seed_dir, "push", "origin", "HEAD:main"),
                safe_command=f"git -C {seed_dir} push origin HEAD:main",
            )

            client = LocalTestTargetClient(remote_dir.as_uri())
            target = {"namespace": "mirror", "name": "repo", "rewrite_readme_links": True}
            source_repo = {"full_name": "source/repo", "default_branch": "main"}

            first = repo_sync.rewrite_target_readme_links(client, target, source_repo, tmp_dir)
            self.assertEqual(first.status, "committed")
            self.assertEqual(first.replacements, 1)

            rewritten_readme = repo_sync.run_command(
                ["git", "--git-dir", str(remote_dir), "show", "main:README.md"],
                safe_command="git --git-dir remote.git show main:README.md",
            ).stdout
            latest_subject = repo_sync.run_command(
                ["git", "--git-dir", str(remote_dir), "log", "-1", "--format=%s", "main"],
                safe_command="git --git-dir remote.git log -1 --format=%s main",
            ).stdout.strip()

            self.assertIn("https://mirror.example/mirror/repo/blob/main/docs/guide.md", rewritten_readme)
            self.assertEqual(latest_subject, "chore(repo-sync): rewrite README links for localtest")

            second = repo_sync.rewrite_target_readme_links(client, target, source_repo, tmp_dir)
            self.assertEqual(second.status, "unchanged")
            self.assertEqual(second.replacements, 0)

            client.platform_name = "gitcode"
            context = repo_sync.LinkContext(default_branch="main", release_assets={"v2": set()})
            result = repo_sync.rewrite_target_readme_links(client, target, source_repo, tmp_dir, context=context)
            self.assertEqual((result.status, result.files_changed, result.replacements), ("committed", 1, 1))
            localized_readme = repo_sync.run_command(
                ["git", "--git-dir", str(remote_dir), "show", "main:README_zh.md"],
            ).stdout
            self.assertIn("https://mirror.example/mirror/repo/releases/v2", localized_readme)


class ReleaseRewriteTests(unittest.TestCase):
    def test_existing_release_notes_update_without_replacing_assets(self) -> None:
        client = repo_sync.GitCodeTargetClient("token")
        client.list_releases = Mock(return_value=[client.normalize_release({
            "tag_name": "v2", "name": "v2", "body": "old", "assets": [
                {"name": "v2.zip", "browser_download_url": "https://raw.gitcode.com/owner/repo/archive/refs/heads/v2.zip"},
                {"name": "package.zip", "size": 100},
            ],
        })])
        client.update_release = Mock()
        client.delete_release = Mock()
        client.upload_release_asset = Mock()
        source = repo_sync.GitHubSourceClient("owner/repo", private=False, source_token=None, actions_token=None)
        source.latest_release_tag = Mock(return_value="v2")
        release = {
            "tag_name": "v2", "name": "v2", "prerelease": False,
            "body": "https://github.com/owner/repo/releases/download/v2/package.zip",
            "assets": [{"name": "package.zip", "size": 100}],
        }
        context = repo_sync.LinkContext()
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            stats = repo_sync.sync_releases_to_target(
                client, {"namespace": "mirror", "name": "repo"}, source, [release], Path(tmp_dir_name), {},
                repo_sync.SummaryBuffer("test"), link_context=context,
            )
        self.assertEqual(stats, {"created": 0, "recreated": 0, "updated": 1, "skipped": 0})
        self.assertEqual(client.update_release.call_args.args[3]["body"],
                         "https://gitcode.com/mirror/repo/releases/download/v2/package.zip")
        self.assertEqual(context.latest_release, "v2")
        self.assertEqual(context.release_assets, {"v2": {"package.zip"}})
        client.delete_release.assert_not_called()
        client.upload_release_asset.assert_not_called()


if __name__ == "__main__":
    unittest.main()
