"""Find the projects in a workspace: what each one is (backend, frontend, mobile, ...) and how it is tested.

The scan never guesses in silence. What it cannot tell goes to `questions`, for the skill to ask the user.
"""
import json
import re
import subprocess
from pathlib import Path

ROLES = ("backend", "frontend", "mobile", "fullstack", "desktop", "library", "infra", "other")
SKIP = {"node_modules", "build", "dist", "out", "target", "vendor", "venv", "coverage", "bin", "obj", "Pods", "DerivedData", "__pycache__"}
MAX_DEPTH = 3
FRONTEND = {"next", "react-dom", "vue", "nuxt", "svelte", "@sveltejs/kit", "@angular/core", "solid-js", "astro", "preact", "@remix-run/react", "gatsby"}
BACKEND = {"express", "@nestjs/core", "fastify", "koa", "hono", "@hapi/hapi", "@adonisjs/core", "apollo-server", "@apollo/server"}
MOBILE = {"react-native", "expo", "@capacitor/core", "@ionic/core", "nativescript"}
PY_BACKEND = ("django", "fastapi", "flask", "starlette", "litestar", "tornado", "aiohttp", "sanic")


def read(path):
    try:
        return path.read_text(errors="ignore")
    except OSError:
        return ""


def git_out(path, *args):
    result = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def remote_identity(url):
    """host/path of a git remote, without credentials, scheme or `.git`: the same for every teammate."""
    url = (url or "").strip()
    match = re.match(r"^[a-z+]+://(?:[^@/]*@)?([^/:]+)(?::\d+)?/(.+)$", url, re.I) or re.match(r"^(?:[^@/]+@)?([^/:]+):(.+)$", url)
    return re.sub(r"\.git$", "", f"{match[1]}/{match[2].strip('/')}").lower() if match else ""


def make_id(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"


def has(folder, *patterns):
    return any(next(folder.glob(p), None) is not None for p in patterns)


def tool(name, command):
    return {"tool": name, "command": command}


# ---- one stack each: returns {stack, role, tests, why} or None
def scan_flutter(folder):
    text = read(folder / "pubspec.yaml")
    if not text:
        return None
    if not re.search(r"^\s+sdk:\s*flutter\b", text, re.M):
        return {"stack": "dart", "role": None, "why": "a Dart package without Flutter", "tests": {"unit": tool("dart test", "dart test")}}
    tests = {}
    if has(folder, "test/**/*_test.dart"):
        tests["unit"] = tool("flutter_test", "flutter test")
        tests["coverage"] = tool("flutter_test", "flutter test --coverage")
    if re.search(r"^\s+patrol:", text, re.M):
        tests["e2e"] = tool("patrol", "patrol test")
    elif has(folder, ".maestro/*.yaml", "maestro/*.yaml"):
        tests["e2e"] = maestro(folder)
    elif has(folder, "integration_test/*_test.dart"):
        tests["e2e"] = tool("integration_test", "flutter test integration_test")
    return {"stack": "flutter", "role": "mobile", "why": "pubspec.yaml uses the Flutter SDK", "tests": tests}


def maestro(folder):
    return tool("maestro", f"maestro test {'.maestro' if (folder / '.maestro').is_dir() else 'maestro'}")


def package_runner(folder):
    """(run a script, run a local binary) for the package manager the lockfile names, here or in a workspace above."""
    for place in (folder, *list(folder.parents)[:2]):
        if (place / "pnpm-lock.yaml").exists():
            return "pnpm", "pnpm exec"
        if (place / "yarn.lock").exists():
            return "yarn", "yarn"
        if (place / "bun.lock").exists() or (place / "bun.lockb").exists():
            return "bun run", "bunx"
        if (place / "package-lock.json").exists():
            break
    return "npm run", "npx"


def scan_node(folder):
    if not (folder / "package.json").exists():
        return None
    try:
        package = json.loads(read(folder / "package.json"))
    except ValueError:
        package = None
    if not isinstance(package, dict):
        return {"stack": "node", "role": None, "why": "package.json is not valid JSON", "tests": {}}

    def section(name):
        return package[name] if isinstance(package.get(name), dict) else {}

    runtime = set(section("dependencies")) | set(section("peerDependencies"))
    deps = runtime | set(section("devDependencies"))
    scripts = section("scripts")
    run, local = package_runner(folder)
    mobile, front, back = sorted(MOBILE & deps), sorted(FRONTEND & deps), sorted(BACKEND & runtime)
    if mobile:
        role, why = "mobile", f"depends on {', '.join(mobile)}"
    elif front and back:
        role, why = None, f"depends on both {', '.join(front)} and {', '.join(back)}: frontend, backend or fullstack"
    elif front:
        role, why = "frontend", f"depends on {', '.join(front)}"
    elif back:
        role, why = "backend", f"depends on {', '.join(back)}"
    elif "electron" in deps:
        role, why = "desktop", "depends on electron"
    else:
        role, why = None, "a Node package without a known web, server or mobile framework"
    stack = next((n for n in ("expo", "react-native", "next", "nuxt", "@angular/core", "svelte", "vue", "react-dom", "@nestjs/core", "express")
                  if n in deps), "node").replace("@angular/core", "angular").replace("@nestjs/core", "nestjs").replace("react-dom", "react")
    tests = {}
    unit = next((n for n in ("vitest", "jest", "mocha", "ava") if n in deps), None) or ("jest" if "jest-expo" in deps else None)
    script = scripts.get("test") if isinstance(scripts.get("test"), str) else ""
    if unit:
        tests["unit"] = tool(unit, f"{local} {unit}{' run' if unit == 'vitest' else ''}")
        if unit == "jest" or unit == "vitest" and deps & {"@vitest/coverage-v8", "@vitest/coverage-istanbul"}:
            tests["coverage"] = tool(unit, f"{tests['unit']['command']} --coverage")
        elif "nyc" in deps or "c8" in deps:
            cover = "c8" if "c8" in deps else "nyc"
            tests["coverage"] = tool(cover, f"{local} {cover} {unit}")
    elif script and "no test specified" not in script and not re.search(r"playwright|cypress|detox|maestro", script):
        tests["unit"] = tool("node:test" if "--test" in script else "script", f"{run} test")
    if "@playwright/test" in deps or has(folder, "playwright.config.*"):
        tests["e2e"] = tool("playwright", f"{local} playwright test")
    elif "cypress" in deps:
        tests["e2e"] = tool("cypress", f"{local} cypress run")
    elif "detox" in deps:
        tests["e2e"] = tool("detox", f"{local} detox test")
    elif has(folder, ".maestro/*.y*ml", "maestro/*.y*ml"):
        tests["e2e"] = maestro(folder)
    elif back and "supertest" in deps:
        tests["e2e"] = tool("supertest", tests.get("unit", {}).get("command") or f"{run} test")
    workspace = "workspaces" in package or (folder / "pnpm-workspace.yaml").exists()
    return {"stack": stack, "role": role, "why": why, "tests": tests, "workspace": workspace}


def scan_jvm(folder):
    gradle = next((folder / n for n in ("build.gradle", "build.gradle.kts") if (folder / n).exists()), None)
    settings = has(folder, "settings.gradle", "settings.gradle.kts")
    maven = folder / "pom.xml"
    if not gradle and not settings and not maven.exists():
        return None
    files = [gradle] if gradle else []
    files += [maven] if maven.exists() else []
    files += sorted([*folder.glob("*/build.gradle"), *folder.glob("*/build.gradle.kts"), *folder.glob("*/pom.xml")])[:30]
    text = "\n".join(read(f) for f in files)
    source = "\n".join(read(f) for f in sorted(folder.glob("gradle/*.versions.toml")))
    if re.search(r"com\.android\.(application|library)", text + source):
        tests = {"unit": tool("junit", "./gradlew testDebugUnitTest")} if has(folder, "src/test", "*/src/test") else {}
        if has(folder, ".maestro/*.y*ml", "maestro/*.y*ml"):
            tests["e2e"] = maestro(folder)
        elif has(folder, "src/androidTest", "*/src/androidTest"):
            tests["e2e"] = tool("espresso", "./gradlew connectedAndroidTest")
        return {"stack": "android", "role": "mobile", "why": "the build uses the Android plugin", "tests": tests}
    use_maven = maven.exists() and not gradle
    command = ("./mvnw" if (folder / "mvnw").exists() else "mvn") if use_maven else ("./gradlew" if (folder / "gradlew").exists() else "gradle")
    tests = {}
    if has(folder, "src/test", "*/src/test"):
        tests["unit"] = tool("junit", f"{command} test")
        if "jacoco" in text:
            tests["coverage"] = tool("jacoco", f"{command} {'verify' if use_maven else 'test jacocoTestReport'}")
        if re.search(r"rest-assured|testcontainers|spring-boot-starter-test", text):
            tests["e2e"] = tool("spring test" if "spring-boot" in text else "junit", f"{command} test")
    server = re.search(r"spring-boot|io\.quarkus|io\.micronaut|io\.ktor", text)
    return {"stack": "spring" if "spring-boot" in text else "jvm", "role": "backend" if server else None, "tests": tests,
            "why": f"the build uses {server[0]}" if server else "a JVM project without a known server framework"}


def scan_python(folder):
    names = [n for n in ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "Pipfile", "manage.py") if (folder / n).exists()]
    if not names:
        return None
    text = "\n".join(read(folder / n) for n in names).lower()
    server = "django" if "manage.py" in names else next((n for n in PY_BACKEND if re.search(rf"(^|[\"'\s]){n}\b", text, re.M)), None)
    tests = {}
    if "pytest" in text or has(folder, "pytest.ini", "conftest.py", "tests/conftest.py", "tests/test_*.py", "tests/**/test_*.py"):
        run = "uv run pytest" if (folder / "uv.lock").exists() else "poetry run pytest" if (folder / "poetry.lock").exists() else "pytest"
        tests["unit"] = tool("pytest", run)
        if "pytest-cov" in text:
            tests["coverage"] = tool("pytest-cov", f"{run} --cov")
        if "playwright" in text:
            tests["e2e"] = tool("playwright", run)
    elif server == "django":
        tests["unit"] = tool("django", "python manage.py test")
    return {"stack": server or "python", "role": "backend" if server else None, "tests": tests,
            "why": f"depends on {server}" if server else "a Python project without a known server framework"}


def scan_others(folder):
    if (folder / "go.mod").exists():
        tests = {"unit": tool("go test", "go test ./..."), "coverage": tool("go test", "go test ./... -cover")} if has(folder, "**/*_test.go") else {}
        server = re.search(r"gin-gonic/gin|labstack/echo|gofiber/fiber|go-chi/chi|gorilla/mux|google\.golang\.org/grpc", read(folder / "go.mod"))
        return {"stack": "go", "role": "backend" if server else None, "tests": tests,
                "why": f"depends on {server[0]}" if server else "a Go module: a service, a tool or a library"}
    if (folder / "composer.json").exists():
        text = read(folder / "composer.json")
        server = re.search(r"laravel/framework|symfony/framework-bundle|slim/slim", text)
        tests = {}
        if (folder / "phpunit.xml").exists() or (folder / "phpunit.xml.dist").exists():
            name = "pest" if "pestphp/pest" in text else "phpunit"
            tests["unit"] = tool(name, f"vendor/bin/{name}")
        return {"stack": "php", "role": "backend" if server else None, "tests": tests,
                "why": f"depends on {server[0]}" if server else "a PHP project without a known framework"}
    if (folder / "Gemfile").exists():
        text = read(folder / "Gemfile")
        rails = re.search(r"gem ['\"]rails['\"]", text)
        tests = {"unit": tool("rspec", "bundle exec rspec")} if "rspec" in text else {"unit": tool("minitest", "bin/rails test")} if rails else {}
        return {"stack": "rails" if rails else "ruby", "role": "backend" if rails else None, "tests": tests,
                "why": "depends on rails" if rails else "a Ruby project without Rails"}
    if (folder / "Cargo.toml").exists():
        server = re.search(r"^(axum|actix-web|rocket|warp|tonic)\b", read(folder / "Cargo.toml"), re.M)
        return {"stack": "rust", "role": "backend" if server else None, "tests": {"unit": tool("cargo test", "cargo test")},
                "why": f"depends on {server[0]}" if server else "a Rust project: a service, a tool or a library"}
    projects = sorted([*folder.glob("*.csproj"), *folder.glob("*.sln"), *folder.glob("*.slnx")])
    if projects:
        text = "\n".join(read(p) for p in [*folder.glob("*.csproj"), *folder.glob("*/*.csproj"), *folder.glob("src/*/*.csproj")])
        role, why = None, "a .NET project that is neither web nor MAUI"
        if re.search(r"UseMaui|net\d+\.\d+-(android|ios)", text):
            role, why = "mobile", "the project targets Android or iOS"
        elif "Microsoft.NET.Sdk.Web" in text:
            role, why = "backend", "the project uses Microsoft.NET.Sdk.Web"
        return {"stack": "dotnet", "role": role, "why": why, "tests": {"unit": tool("dotnet test", "dotnet test")} if "Microsoft.NET.Test.Sdk" in text else {}}
    if has(folder, "*.xcodeproj", "*.xcworkspace"):
        return {"stack": "ios", "role": "mobile", "why": "an Xcode project", "tests": {"e2e": maestro(folder)} if has(folder, ".maestro/*.y*ml") else {}}
    return None


def scan_folder(folder):
    return scan_flutter(folder) or scan_node(folder) or scan_jvm(folder) or scan_python(folder) or scan_others(folder)


# ---- the workspace
def find_projects(folder, depth=0):
    """[(folder, facts)] below `folder`. A project's own subfolders (android/, packages/) are not projects, unless the project is only a wrapper."""
    try:
        facts = scan_folder(folder)
        children = sorted(c for c in folder.iterdir() if c.is_dir() and not c.is_symlink() and not c.name.startswith(".") and c.name not in SKIP)
    except OSError:
        return []
    is_repo = (folder / ".git").exists()
    below = []
    if depth < MAX_DEPTH and (not facts or facts["role"] is None or facts.get("workspace")):
        for child in children:
            below += find_projects(child, depth + 1)
        if facts:  # a wrapper gives way to the real projects in it; helpers with no known role do not count
            known = [p for p in below if p[1]["role"] or (p[0] / ".git").exists()]
            below = known
    if facts and (facts["role"] or not below):
        return [(folder, facts), *below]
    if not below and is_repo:
        return [(folder, {"stack": "generic", "role": None, "why": "a git repo without a known project file", "tests": {}})]
    return below


ADVICE = {"frontend": ("playwright", "Playwright for browser tests"), "fullstack": ("playwright", "Playwright for browser tests"),
          "flutter": ("integration_test", "Flutter integration_test"), "mobile": ("maestro", "Maestro flows")}


def advise(role, stack):
    """The end-to-end tool to suggest: browser tests cannot drive a native app."""
    return ADVICE.get("flutter" if role == "mobile" and stack == "flutter" else role)


def scan(workspace, known=None, shared_dir=None):
    """{shape, repos, questions}. `known` is the shared repos.json, so teammates get the same repo ids."""
    workspace = Path(workspace).resolve()
    known = known or {}
    groups, questions = {}, []
    for folder, facts in find_projects(workspace):
        top = git_out(folder, "rev-parse", "--show-toplevel")
        groups.setdefault(Path(top) if top else None if folder == workspace else folder, []).append((folder, facts, bool(top)))
    shared_browser = shared_dir and has(Path(shared_dir), "playwright.config.*")
    repos, used = [], set()
    for top, found in groups.items():
        root = top or workspace
        remote = remote_identity(git_out(root, "remote", "get-url", "origin")) if found[0][2] else ""
        shared_id = next((k for k, v in known.items() if remote and v.get("remote") == remote), None)
        team = known.get(shared_id) or {}
        repo_id = shared_id or make_id(root.name)
        base, n = repo_id, 2
        while repo_id in used:
            repo_id, n = f"{base}-{n}", n + 1
        used.add(repo_id)
        inside = root == workspace or workspace in root.parents
        repo = {"id": repo_id, "path": f"./{root.relative_to(workspace).as_posix()}" if inside and root != workspace else "." if inside else str(root)}
        if not found[0][2]:
            questions.append({"repo": repo_id, "about": "git", "question": f"{repo['path']} is not a git repo, so its history cannot be shared. Leave it out, or run `git init` there first?"})
        parts = []
        for folder, facts, _ in found:
            where = folder.relative_to(root).as_posix() if folder != root else "."
            label = repo_id if where == "." else f"{repo_id}/{where}"
            # what a teammate already settled for this repo is not asked again
            settled = next((p for p in team.get("parts") or [{**team, "path": "."}] if p.get("path") == where and p.get("role")), {})
            facts["role"] = facts["role"] or settled.get("role")
            part = {"path": where, "role": facts["role"], "stack": facts["stack"], "why": facts["why"], "tests": {**(settled.get("tests") or {}), **facts["tests"]}}
            if not facts["role"]:
                questions.append({"repo": label, "about": "role", "question": f"What is {label}? ({facts['why']})", "choices": list(ROLES)})
            if facts["role"] == "frontend" and "e2e" not in part["tests"] and shared_browser:
                part["tests"]["e2e"] = {**tool("playwright", "npx playwright test"), "dir": str(Path(shared_dir).relative_to(workspace))}
            missing = [k for k in ("unit", "e2e") if k not in part["tests"]] if facts["role"] and not settled else []
            if missing:
                advice = advise(facts["role"], facts["stack"])
                hint = f" Suggested for end to end: {advice[1]}." if advice and "e2e" in missing else ""
                if missing != ["e2e"] or advice:
                    questions.append({"repo": label, "about": "tests", "missing": missing, "suggest": advice[0] if advice and "e2e" in missing else None,
                                      "question": f"{label} has no {' or '.join('end-to-end' if m == 'e2e' else m for m in missing)} tests that the scan can see.{hint} Set them up, give the command, or go without?"})
            parts.append(part)
        if len(parts) == 1 and parts[0]["path"] == ".":
            repo.update({k: v for k, v in parts[0].items() if k != "path"})
        else:
            repo.update(role=shape_of(p["role"] for p in parts), parts=parts)
        repo["knowledge"] = {"branches": branches_of(root)} if found[0][2] else {}
        repos.append(repo)
    if not repos:
        questions.append({"repo": None, "about": "empty", "question": "No project was found here. Which folder holds the code?"})
    roles = [p["role"] for r in repos for p in r.get("parts") or [r]]
    return {"shape": shape_of(roles), "repos": repos, "questions": questions}


def branches_of(root):
    """The branches whose landed work is recorded: develop when it exists, then the default branch."""
    default = git_out(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    names = set(git_out(root, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes/origin").replace("origin/", "").split())
    default = default or next((n for n in ("main", "master") if n in names), "") or git_out(root, "symbolic-ref", "--short", "HEAD")
    return list(dict.fromkeys(b for b in ("develop" if "develop" in names else "", default) if b))


def shape_of(roles):
    roles = {r for r in roles if r}
    web = {"backend", "frontend"} <= roles or "fullstack" in roles
    if web:
        return "fullstack-mobile" if "mobile" in roles else "fullstack"
    if "mobile" in roles and "backend" in roles:
        return "backend-mobile"
    return next(iter(roles)) if len(roles) == 1 else "custom" if roles else "unknown"
