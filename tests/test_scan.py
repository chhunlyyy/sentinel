"""What the scan says about each kind of project."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sentinel" / "scripts"))

import scan  # noqa: E402

FLUTTER = "name: app\ndependencies:\n  flutter:\n    sdk: flutter\n"


class Scan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "ws"
        self.ws.mkdir()

    def put(self, path, content=""):
        target = self.ws / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if isinstance(content, str) else json.dumps(content))

    def repo(self, path="."):
        (self.ws / path).mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.ws / path)], check=True)

    def scan(self, **kw):
        return scan.scan(self.ws, **kw)

    def one(self):
        result = self.scan()
        self.assertEqual(len(result["repos"]), 1, result)
        return result["repos"][0], result["questions"]

    def test_fullstack_mobile_with_one_repo_each(self):
        self.put("api/build.gradle", "plugins { id 'org.springframework.boot' }\ndependencies { implementation 'org.springframework.boot:spring-boot-starter' }")
        self.put("api/gradlew")
        self.put("api/src/test/java/ATest.java")
        self.put("web/package.json", {"dependencies": {"next": "1", "react-dom": "1"}, "devDependencies": {"vitest": "1", "@playwright/test": "1"}})
        self.put("web/pnpm-lock.yaml")
        self.put("my_app/pubspec.yaml", FLUTTER)
        self.put("my_app/test/a_test.dart")
        self.put("my_app/integration_test/b_test.dart")
        self.put("my_app/android/build.gradle", "com.android.application")
        for name in ("api", "web", "my_app"):
            self.repo(name)
        result = self.scan()
        self.assertEqual(result["shape"], "fullstack-mobile")
        repos = {r["id"]: r for r in result["repos"]}
        self.assertEqual({k: r["role"] for k, r in repos.items()}, {"api": "backend", "web": "frontend", "my-app": "mobile"})
        self.assertEqual(repos["web"]["tests"]["e2e"], {"tool": "playwright", "command": "pnpm exec playwright test"})
        self.assertEqual(repos["my-app"]["tests"]["e2e"]["tool"], "integration_test")
        self.assertEqual(repos["my-app"]["tests"]["coverage"]["command"], "flutter test --coverage")
        self.assertEqual(repos["api"]["tests"]["unit"]["command"], "./gradlew test")
        self.assertEqual([q for q in result["questions"] if q["about"] == "role"], [])

    def test_monorepo_is_one_repo_with_parts(self):
        self.repo()
        self.put("package.json", {"private": True, "workspaces": ["apps/*"]})
        self.put("package-lock.json", "{}")
        self.put("apps/web/package.json", {"dependencies": {"vue": "3"}, "devDependencies": {"cypress": "1", "jest": "1"}})
        self.put("apps/api/package.json", {"dependencies": {"express": "4"}, "scripts": {"test": "node --test"}})
        self.put("node_modules/x/package.json", {"dependencies": {"react-native": "1"}})
        repo, _ = self.one()
        self.assertEqual(repo["path"], ".")
        self.assertEqual({p["path"]: p["role"] for p in repo["parts"]}, {"apps/web": "frontend", "apps/api": "backend"})
        self.assertEqual({p["path"]: p["tests"].get("e2e", {}).get("tool") for p in repo["parts"]}, {"apps/web": "cypress", "apps/api": None})
        self.assertEqual(self.scan()["shape"], "fullstack")

    def test_mobile_without_e2e_is_never_offered_playwright(self):
        for manifest, content, tool in (("package.json", {"dependencies": {"expo": "1", "react-dom": "1"}, "devDependencies": {"jest-expo": "1"}}, "maestro"),
                                        ("pubspec.yaml", FLUTTER, "integration_test")):
            with self.subTest(manifest):
                self.setUp()
                self.repo()
                self.put(manifest, content)
                repo, questions = self.one()
                self.assertEqual(repo["role"], "mobile")
                self.assertEqual([q["suggest"] for q in questions if q["about"] == "tests"], [tool])

    def test_frontend_without_tests_is_offered_playwright(self):
        self.repo()
        self.put("package.json", {"dependencies": {"react-dom": "1"}, "scripts": {"test": 'echo "Error: no test specified" && exit 1'}})
        repo, questions = self.one()
        self.assertEqual(repo["tests"], {})
        self.assertEqual((questions[0]["missing"], questions[0]["suggest"]), (["unit", "e2e"], "playwright"))

    def test_shared_playwright_serves_the_frontend(self):
        self.repo("web")
        self.put("web/package.json", {"dependencies": {"next": "1"}})
        self.put(".sentinel/shared/playwright.config.ts")
        repo = self.scan(shared_dir=self.ws / ".sentinel" / "shared")["repos"][0]
        self.assertEqual(repo["tests"]["e2e"]["dir"], ".sentinel/shared")

    def test_unsure_cases_ask(self):
        cases = {"both frameworks": {"dependencies": {"react-dom": "1", "express": "1"}}, "no framework": {"dependencies": {"lodash": "1"}}}
        for name, package in cases.items():
            with self.subTest(name):
                self.setUp()
                self.repo()
                self.put("package.json", package)
                repo, questions = self.one()
                self.assertIsNone(repo["role"])
                self.assertEqual(questions[0]["about"], "role")

    def test_folder_without_git_and_empty_folder_ask(self):
        self.assertEqual(self.scan()["questions"][0]["about"], "empty")
        self.put("api/go.mod", "require github.com/gin-gonic/gin v1")
        self.assertEqual(self.scan()["questions"][0]["about"], "git")

    def test_broken_package_json_does_not_crash(self):
        self.repo()
        self.put("package.json", "{ nope")
        self.assertIsNone(self.one()[0]["role"])

    def test_what_a_teammate_settled_is_not_asked_again(self):
        self.repo("web-copy")
        self.put("web-copy/package.json", {"dependencies": {"lodash": "1"}})
        subprocess.run(["git", "-C", str(self.ws / "web-copy"), "remote", "add", "origin", "https://u:p@git.host/Team/web.git"], check=True)
        known = {"web": {"remote": "git.host/team/web", "role": "library", "tests": {"unit": {"tool": "x", "command": "y"}}}}
        result = self.scan(known=known)
        self.assertEqual((result["repos"][0]["id"], result["repos"][0]["role"], result["questions"]), ("web", "library", []))

    def test_remote_identity(self):
        for url in ("git@git.host:Team/web.git", "https://u:p@git.host/team/web", "ssh://git@git.host:2222/team/web.git"):
            self.assertEqual(scan.remote_identity(url), "git.host/team/web")


if __name__ == "__main__":
    unittest.main()
