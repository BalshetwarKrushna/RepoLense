import json
from pathlib import Path

from app.core.security import ValidationError, mask_secrets, safe_repo_path, validate_github_url
from app.parsers.java_lang import parse_java
from app.parsers.python_lang import parse_python
from app.parsers.sql_lang import parse_prisma
from app.services.engine import analyze_tree
from app.services.impact import analyze_impact, compare_results

ROOT = Path(__file__).resolve().parents[2] / "sample_repositories"


def _analyze(name: str) -> dict:
    return analyze_tree(ROOT / name, {"name": name, "url": f"sample://{name}", "branch": "local", "commit_hash": "local"})


def test_github_url_validation():
    parsed = validate_github_url("https://github.com/octocat/Hello-World.git")
    assert parsed["owner"] == "octocat"
    assert parsed["repo"] == "Hello-World"
    parsed = validate_github_url("https://github.com/octocat/Hello-World/tree/main", None)
    assert parsed["branch"] == "main"
    for bad in (
        "http://github.com/a/b",
        "https://gitlab.com/a/b",
        "https://user:token@github.com/a/b",
        "https://github.com/a",
        "file:///tmp/repo",
        "https://github.com/a/b/tree/main/src",
    ):
        try:
            validate_github_url(bad)
        except ValidationError:
            continue
        raise AssertionError(bad)
    try:
        validate_github_url("https://github.com/a/b", "--upload-pack=evil")
    except ValidationError:
        return
    raise AssertionError("branch")


def test_secret_masking_and_path_confinement(tmp_path: Path):
    masked = mask_secrets('API_PASSWORD = "super-secret-placeholder"')
    assert "super-secret-placeholder" not in masked
    assert "[REDACTED]" in masked
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert safe_repo_path(tmp_path, "app.py").name == "app.py"
    for bad in ("../secret.txt", "/etc/passwd", "app/../../secret.txt", "..\\secret.txt"):
        try:
            safe_repo_path(tmp_path, bad)
        except ValidationError:
            continue
        raise AssertionError(bad)


def test_fastapi_sqlalchemy_sample():
    result = _analyze("fastapi_sqlalchemy")
    dumped = json.dumps(result)
    assert "should-not-leak-xyz" not in dumped
    paths = {item["method"] + " " + item["path"]: item for item in result["endpoints"]}
    assert "GET /api/users/{user_id}" in paths
    assert "POST /api/users" in paths
    assert "GET /api/posts" in paths
    user_get = paths["GET /api/users/{user_id}"]
    source = (ROOT / "fastapi_sqlalchemy" / user_get["file"]).read_text(encoding="utf-8").splitlines()
    assert "@router.get" in source[user_get["start_line"] - 1]
    assert any(item["name"] == "get_current_user" for item in user_get["auth"])
    post = paths["POST /api/users"]
    assert post["status_codes"][0]["code"] == 201
    assert post["status_codes"][0]["evidence_status"] == "verified"
    assert {field["name"] for field in post["body_fields"]} >= {"email", "name"}
    names = {entity["name"] for entity in result["database"]["entities"]}
    assert {"users", "posts", "comments"} <= names
    explicit = [rel for rel in result["database"]["relationships"] if rel["explicit"] and rel["source"] == "posts"]
    assert explicit
    assert any(rel["evidence_status"] == "verified" for rel in explicit)
    assert any(item["name"] == "FastAPI" for item in result["frameworks"])
    assert any(item["name"] == "SQLAlchemy" for item in result["frameworks"])
    kinds = {item["kind"] for item in result["documentation_check"]["items"]}
    assert "endpoint_missing_in_source" in kinds
    assert "stack_mismatch" in kinds
    assert result["stats"]["endpoints"] >= 3
    impact = analyze_impact(result, "app/models/user.py")
    assert impact["impact"] in {"low", "medium", "high"}
    assert impact["reason"].startswith("Potential impact")
    assert any(item["path"] == "/api/users/{user_id}" for item in impact["endpoints"])
    skipped = {item["reason"] for item in result["skipped"]}
    assert "sensitive_file" in skipped
    assert "excluded_directory" in skipped
    assert "minified" in skipped


def test_express_feature_trace_and_cycles():
    result = _analyze("express_react")
    paths = {item["method"] + " " + item["path"] for item in result["endpoints"]}
    assert "POST /api/auth/login" in paths
    assert "GET /api/users" in paths
    users = next(item for item in result["endpoints"] if item["path"] == "/api/users")
    assert any(item["name"] == "auth" for item in users["auth"])
    collections = {entity["name"] for entity in result["database"]["entities"]}
    assert "User" in collections
    login = next(feature for feature in result["features"] if feature.get("endpoint") and feature["endpoint"]["path"] == "/api/auth/login" and feature["endpoint"]["method"] == "POST")
    kinds = {node["type"] for node in login["nodes"]}
    assert {"frontend", "endpoint", "model"} <= kinds
    assert any("a.js" in " ".join(cycle) and "b.js" in " ".join(cycle) for cycle in result["dependencies"]["cycles"])
    users_call = next(feature for feature in result["features"] if any(node["type"] == "frontend" and node.get("file", "").endswith("api.js") for node in feature["nodes"]))
    assert users_call["endpoint"]["path"] == "/api/users"


def test_flask_quality_and_empty_shapes():
    flask = _analyze("flask_app")
    paths = {item["method"] + " " + item["path"] for item in flask["endpoints"]}
    assert "GET /health" in paths
    assert "GET /items/{item_id}" in paths
    assert "DELETE /items/{item_id}" in paths
    assert any(item["finding_type"] == "hardcoded_credential" for item in flask["quality"])
    assert any(item["finding_type"] == "unsafe_sql" for item in flask["quality"])
    assert "super-secret-placeholder" not in json.dumps(flask["quality"])
    empty_db = _analyze("no_database")
    assert empty_db["database"]["entities"] == []
    assert any(item["path"] == "/ping" for item in empty_db["endpoints"])
    library = _analyze("no_api")
    assert library["endpoints"] == []
    assert library["architecture"]["classification"] == "library"
    assert any("pkg/a.py" in " ".join(cycle) for cycle in library["dependencies"]["cycles"])


def test_malformed_and_unsupported_and_java():
    broken = _analyze("malformed")
    assert any(item["path"] == "broken.py" and item["parse_error"] for item in broken["files"])
    assert any(symbol["name"] == "working" for item in broken["files"] if item["path"] == "ok.py" for symbol in item["symbols"])
    unknown = _analyze("unsupported_lang")
    go = next(item for item in unknown["files"] if item["path"] == "main.go")
    assert go["semantic"] is False
    assert go["symbols"] == []
    assert "semantic" in (go.get("note") or "").lower() or "detection" in (go.get("note") or "").lower()
    spring = _analyze("spring_java")
    assert any(item["path"] == "/api/orders/{id}" and item["method"] == "GET" for item in spring["endpoints"])
    assert any(item["path"] == "/api/orders" and item["method"] == "POST" for item in spring["endpoints"])
    assert any(entity["name"] == "orders" for entity in spring["database"]["entities"])


def test_inline_parsers_and_comparison():
    prisma = parse_prisma(
        "schema.prisma",
        "model Note {\n  id Int @id\n  body String\n  post Post @relation(fields: [postId], references: [id])\n  postId Int\n}\n",
    )
    assert prisma["entities"][0]["name"] == "Note"
    django = parse_python(
        "urls.py",
        "from django.urls import path\nfrom . import views\nurlpatterns = [path('users/<int:user_id>/', views.get_user)]\n",
    )
    assert django["endpoints"][0]["path"] == "/users/{user_id}"
    java = parse_java("OrderController.java", (ROOT / "spring_java/src/main/java/com/example/orders/OrderController.java").read_text(encoding="utf-8"))
    assert java["endpoints"]
    left = _analyze("no_database")
    right = json.loads(json.dumps(left))
    right["files"].append({"path": "extra.py", "hash": "abc", "language": "python"})
    right["stats"] = {**right["stats"], "files": right["stats"]["files"] + 1}
    diff = compare_results(left, right)
    assert diff["files"]["added"] == ["extra.py"]
    assert diff["metrics"]["files"]["delta"] == 1


def test_source_evidence_lines_exist():
    result = _analyze("fastapi_sqlalchemy")
    for endpoint in result["endpoints"]:
        file_path = ROOT / "fastapi_sqlalchemy" / endpoint["file"]
        lines = file_path.read_text(encoding="utf-8").splitlines()
        assert 1 <= endpoint["start_line"] <= len(lines)
        assert endpoint["end_line"] >= endpoint["start_line"]
