"""Keep the database and uploads outside the temporary server disk.

The free host forgets local files whenever it updates, restarts, or goes idle.
When RR_STATE_REPO and RR_STATE_TOKEN are set, this module copies rr.db and the
uploads folder to a private GitHub repository and restores them on startup.
"""

import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


MAX_FILE_BYTES = 45 * 1024 * 1024
API = "https://api.github.com"

_lock = threading.Lock()
_dirty = threading.Event()
_push_enabled = False
_started = False
_remote_blobs = {}
_database = None
_uploads = None


def configured():
    return bool(os.environ.get("RR_STATE_TOKEN", "").strip() and os.environ.get("RR_STATE_REPO", "").strip())


def note_state_change():
    if configured() and _push_enabled:
        _dirty.set()


class TrackingConnection:
    """A sqlite connection that remembers commits so the copy can be saved."""

    def __init__(self, connection, on_commit=note_state_change):
        self._connection = connection
        self._on_commit = on_commit

    def commit(self):
        self._connection.commit()
        self._on_commit()

    def __getattr__(self, name):
        return getattr(self._connection, name)


def git_blob_sha(data):
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def safe_repo_path(path):
    if not path or path.startswith("/") or "\\" in path or ".." in Path(path).parts:
        return None
    if path == "rr.db" or path.startswith("uploads/"):
        return path
    return None


def _repo():
    repo = os.environ.get("RR_STATE_REPO", "").strip()
    if repo.count("/") != 1:
        raise RuntimeError("RR_STATE_REPO must look like owner/name")
    return repo


def _request(method, path, payload=None, raw=False):
    token = os.environ.get("RR_STATE_TOKEN", "").strip()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(API + path, data=data, method=method)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("User-Agent", "rr-state-store")
    request.add_header("Accept", "application/vnd.github.raw" if raw else "application/vnd.github+json")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    if payload is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:240]
        raise RuntimeError(f"GitHub {error.code} for {path}: {detail}") from None


def _load_remote_blobs():
    try:
        _, ref_body = _request("GET", f"/repos/{_repo()}/git/ref/heads/main")
    except RuntimeError as error:
        if "GitHub 409" in str(error):
            return {}
        raise
    ref = json.loads(ref_body.decode("utf-8"))
    commit_sha = ref["object"]["sha"]
    _, commit_body = _request("GET", f"/repos/{_repo()}/git/commits/{commit_sha}")
    tree_sha = json.loads(commit_body.decode("utf-8"))["tree"]["sha"]
    _, tree_body = _request("GET", f"/repos/{_repo()}/git/trees/{tree_sha}?recursive=1")
    tree = json.loads(tree_body.decode("utf-8"))
    if tree.get("truncated"):
        raise RuntimeError("remote state tree is too large to restore safely")
    blobs = {}
    for item in tree.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = safe_repo_path(item.get("path", ""))
        if path:
            blobs[path] = item["sha"]
    return blobs


def _download_blob(sha):
    _, body = _request("GET", f"/repos/{_repo()}/git/blobs/{sha}", raw=True)
    if body.lstrip().startswith(b"{") and b'"content"' in body[:300]:
        payload = json.loads(body.decode("utf-8"))
        if payload.get("encoding") == "base64":
            return base64.b64decode(payload["content"])
    return body


def restore_state(database, uploads):
    """Download the saved database and uploads. Never publishes an empty copy."""
    global _push_enabled, _remote_blobs, _database, _uploads
    _database = Path(database)
    _uploads = Path(uploads)
    if not configured():
        _push_enabled = False
        return
    last_error = None
    blobs = None
    for _ in range(3):
        try:
            blobs = _load_remote_blobs()
            last_error = None
            break
        except Exception as error:
            last_error = error
            time.sleep(2)
    if last_error is not None:
        _push_enabled = False
        print(f"RR state restore failed, local changes will not replace the saved copy: {last_error}", flush=True)
        return
    _uploads.mkdir(parents=True, exist_ok=True)
    if "rr.db" in blobs and not _database.exists():
        _database.parent.mkdir(parents=True, exist_ok=True)
        _database.write_bytes(_download_blob(blobs["rr.db"]))
        for extra in (_database.with_name(_database.name + "-wal"), _database.with_name(_database.name + "-shm")):
            extra.unlink(missing_ok=True)
    for path, sha in blobs.items():
        if not path.startswith("uploads/"):
            continue
        target = _uploads / path.removeprefix("uploads/")
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_download_blob(sha))
    _remote_blobs = blobs
    _push_enabled = True


def _snapshot_database():
    if _database is None or not _database.exists():
        return None
    handle = tempfile.NamedTemporaryFile(prefix="rr-state-", suffix=".db", delete=False)
    handle.close()
    snapshot = Path(handle.name)
    source = sqlite3.connect(_database)
    target = sqlite3.connect(snapshot)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    try:
        return snapshot.read_bytes()
    finally:
        snapshot.unlink(missing_ok=True)


def _local_files():
    files = {}
    database_bytes = _snapshot_database()
    if database_bytes is not None:
        files["rr.db"] = database_bytes
    if _uploads is None or not _uploads.exists():
        return files
    for path in _uploads.rglob("*"):
        if not path.is_file():
            continue
        relative = "uploads/" + path.relative_to(_uploads).as_posix()
        if safe_repo_path(relative) is None:
            continue
        data = path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            print(f"RR skipped a file larger than the save limit: {relative}", flush=True)
            continue
        files[relative] = data
    return files


def _create_blob(data):
    payload = {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"}
    _, body = _request("POST", f"/repos/{_repo()}/git/blobs", payload)
    return json.loads(body.decode("utf-8"))["sha"]


def _ensure_branch():
    try:
        _request("GET", f"/repos/{_repo()}/git/ref/heads/main")
    except RuntimeError as error:
        if "GitHub 409" not in str(error) and "GitHub 404" not in str(error):
            raise
        _request(
            "PUT",
            f"/repos/{_repo()}/contents/README.md",
            {
                "message": "Initial",
                "content": base64.b64encode(b"Private runtime data for RR.\n").decode("ascii"),
            },
        )


def push_state():
    global _remote_blobs
    if not configured() or not _push_enabled:
        return False
    with _lock:
        _ensure_branch()
        files = _local_files()
        if "rr.db" not in files:
            return False
        tree = []
        changed = False
        for path in sorted(files):
            data = files[path]
            sha = git_blob_sha(data)
            if _remote_blobs.get(path) != sha:
                sha = _create_blob(data)
                changed = True
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": sha})
        removed = [path for path in _remote_blobs if path not in files]
        if removed:
            changed = True
        if not changed:
            return False
        _, tree_body = _request("POST", f"/repos/{_repo()}/git/trees", {"tree": tree})
        tree_sha = json.loads(tree_body.decode("utf-8"))["sha"]
        parents = []
        try:
            _, ref_body = _request("GET", f"/repos/{_repo()}/git/ref/heads/main")
            parents = [json.loads(ref_body.decode("utf-8"))["object"]["sha"]]
        except RuntimeError as error:
            if "GitHub 404" not in str(error) and "GitHub 409" not in str(error):
                raise
        _, commit_body = _request(
            "POST",
            f"/repos/{_repo()}/git/commits",
            {"message": "Save RR data", "tree": tree_sha, "parents": parents},
        )
        commit_sha = json.loads(commit_body.decode("utf-8"))["sha"]
        if parents:
            _request("PATCH", f"/repos/{_repo()}/git/refs/heads/main", {"sha": commit_sha})
        else:
            _request("POST", f"/repos/{_repo()}/git/refs", {"ref": "refs/heads/main", "sha": commit_sha})
        _remote_blobs = {item["path"]: item["sha"] for item in tree}
        return True


def _sync_loop():
    while True:
        _dirty.wait()
        _dirty.clear()
        time.sleep(2)
        while _dirty.is_set():
            _dirty.clear()
            time.sleep(2)
        try:
            push_state()
        except Exception as error:
            print(f"RR state save failed: {error}", flush=True)
            _dirty.set()
            time.sleep(15)


def start_state_sync(database, uploads):
    global _started, _database, _uploads
    _database = Path(database)
    _uploads = Path(uploads)
    if not configured() or not _push_enabled or _started:
        return
    _started = True
    _dirty.set()
    thread = threading.Thread(target=_sync_loop, name="rr-state-sync", daemon=True)
    thread.start()
