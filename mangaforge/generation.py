"""Explicit candidate generation. Only promotion writes production assets."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPSConnection
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
from typing import Protocol

from PIL import Image

from .core import MangaError, atomic_json, digest, file_digest, json_read, safe_path, serialized_write


class ImageProvider(Protocol):
    def parameters(self, job: dict) -> dict: ...
    def generate(self, job: dict, references: list[bytes]) -> bytes: ...


class Retryable(Exception):
    pass


class OpenAIImages:
    def parameters(self, job):
        ratio = job["aspect_ratio"]
        size = "1536x1024" if ratio > 1.25 else "1024x1536" if ratio < .8 else "1024x1024"
        return {"model": "gpt-image-1", "quality": "medium", "size": size}

    def generate(self, job, references):
        params = dict(self.parameters(job), prompt=job["prompt"])
        if references:
            boundary = secrets.token_hex(24)
            chunks = []
            for name, value in params.items():
                chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            for index, raw in enumerate(references):
                with Image.open(BytesIO(raw)) as im:
                    buf = BytesIO()
                    im.convert("RGBA").save(buf, "PNG")
                chunks.extend([
                    f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="{index}.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),
                    buf.getvalue(), b"\r\n",
                ])
            chunks.append(f"--{boundary}--\r\n".encode())
            body = b"".join(chunks)
            content_type = "multipart/form-data; boundary=" + boundary
            endpoint = "edits"
        else:
            body = json.dumps(params).encode()
            content_type = "application/json"
            endpoint = "generations"
        connection = HTTPSConnection("api.openai.com", timeout=180)
        try:
            connection.request("POST", "/v1/images/" + endpoint, body, {
                "Content-Type": content_type,
                "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
            })
            response = connection.getresponse()
            if response.status == 429 or response.status >= 500:
                raise Retryable()
            if response.status != 200:
                raise MangaError(f"Image request rejected (HTTP {response.status}). Check access and input.")
            return base64.b64decode(json.load(response)["data"][0]["b64_json"], validate=True)
        finally:
            connection.close()


def _integer(request, key, low, high, default=None):
    value = request.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise MangaError(f"Set {key} to an integer in [{low}, {high}]")
    return value


def _job(project, target):
    if not isinstance(target, dict) or not all(isinstance(target.get(k), str) and target[k]
                                              for k in ("page_id", "panel_id", "expected_hash")):
        raise MangaError("Supply page_id, panel_id and expected_hash from jobs")
    page = project.selected(target["page_id"])[0]
    matches = [p for p in page["panels"] if p["id"] == target["panel_id"]]
    if len(matches) != 1:
        raise MangaError("Unknown or ambiguous panel. Check jobs.")
    job = project.job(page, matches[0])
    if job["job_hash"] != target["expected_hash"]:
        raise MangaError("Job changed. Refresh jobs and review before proceeding.")
    return job


def _save_candidate(project, ledger, job, params, raw):
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != "PNG" or min(image.size) < 32:
                raise MangaError("Supply a PNG at least 32 pixels on each side")
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise MangaError("Invalid PNG candidate") from None
    sha = hashlib.sha256(raw).hexdigest()
    rel = f"candidates/{sha}.png"
    path = safe_path(project.root, rel)
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with path.open("xb") as fp:
            fp.write(raw)
    if file_digest(path) != sha:
        raise MangaError("Candidate storage corrupted. Restore the original file.")
    record = {k: job[k] for k in ("page_id", "panel_id", "job_hash", "prompt", "references")}
    record.update(parameters=params, path=rel, sha256=sha)
    cid = digest(record)
    record["candidate_id"] = cid
    return ledger["candidates"].setdefault(cid, record)


def _verified(project, record):
    path = safe_path(project.root, record["path"])
    if file_digest(path) != record["sha256"]:
        raise MangaError("Candidate changed. Restore it or register a new image.")
    return path


@serialized_write
def _compare(project, item):
    """Keep the page stable across both renders, even during a concurrent edit."""
    from .render import render

    job = _job(project, dict(item, expected_hash=item["job_hash"]))
    _verified(project, item)
    folder = safe_path(project.root, "preview")
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        staging = Path(temp)
        destination = staging.relative_to(project.root).as_posix()
        page_id = job["page_id"]
        current = render(project, page_id, draft=True, _destination=destination)
        canvas = project.data["canvas"]
        w, h = canvas["width"], canvas["height"]
        gap = 12
        pair = Image.new("RGB", (2*w + gap, h), "#333333")
        with Image.open(staging / f"{page_id}.png") as page:
            pair.paste(page)
        candidate = render(project, page_id, draft=True, _destination=destination, _candidate=item)
        _verified(project, item)
        with Image.open(staging / f"{page_id}.png") as page:
            pair.paste(page, (w + gap, 0))
        proof = staging / "proof.png"
        pair.save(proof)
        pair.close()
        name = f"compare-{file_digest(proof)[:20]}.png"
        proof.replace(folder / name)
    return {"path": "preview/" + name, "page_id": page_id, "panel_id": job["panel_id"],
            "candidate_id": item["candidate_id"], "current_status": job["status"],
            "current_sha256": job["asset_sha256"], "issues": current["issues"], "candidate_issues": candidate["issues"]}


def _worker(provider, job, references, retries):
    start = time.monotonic()
    raw = None
    error = None
    for attempt in range(retries + 1):
        try:
            raw = provider.generate(job, references)
            error = None
            break
        except Retryable:
            error = "Provider busy. Check quota before retrying."
            if attempt < retries:
                time.sleep(2 ** attempt)
        except MangaError as exc:
            error = str(exc)
            break
        except Exception:
            # A timeout may already have been billed. Never log raw provider errors.
            error = "Image request failed. Check connection and provider billing."
            break
    return raw, error, attempt + 1, round(time.monotonic() - start, 3)


def _batch(project, req, ledger, path, provider: ImageProvider):
    allowed = {"action", "targets", "budget_cents", "unit_cents", "workers", "retries", "variant", "dry_run"}
    if set(req) - allowed:
        raise MangaError("Unexpected generation option. Check GENERATION.md and dry_run spelling.")
    _integer(ledger, "spent_cents", 0, 1000000)
    targets = req.get("targets")
    if not isinstance(targets, list) or not 1 <= len(targets) <= 32:
        raise MangaError("Supply 1 to 32 targets")
    budget = _integer(req, "budget_cents", 1, 1000000)
    unit = _integer(req, "unit_cents", 1, 1000000)
    # Operator policy takes precedence over estimates in agent requests.
    for name in ("MANGAFORGE_MAX_CENTS", "MANGAFORGE_MIN_UNIT_CENTS"):
        if name in os.environ:
            try:
                amount = int(os.environ[name])
            except ValueError:
                amount = -1
            if not 1 <= amount <= 1000000:
                raise MangaError(f"Configure {name} as an integer from 1 to 1000000")
            if name == "MANGAFORGE_MAX_CENTS":
                budget = min(amount, budget)
            else:
                unit = max(unit, amount)
    workers = _integer(req, "workers", 1, 4, 1)
    retries = _integer(req, "retries", 0, 2, 0)
    variant = _integer(req, "variant", 0, 9999, 0)
    if type(req.get("dry_run", False)) is not bool:
        raise MangaError("dry_run must be boolean")
    groups = {}
    for target in targets:
        if not isinstance(target, dict) or set(target) != {"page_id", "panel_id", "expected_hash"}:
            raise MangaError("Targets accept only page_id, panel_id and expected_hash")
        job = _job(project, target)
        params = dict(provider.parameters(job), variant=variant)
        key = digest([job["job_hash"], params])
        group = groups.setdefault(key, [])
        if job not in group:
            group.append(job)
    pending = {}
    results = []
    for key, jobs in groups.items():
        job = jobs[0]
        params = dict(provider.parameters(job), variant=variant)
        cached = ledger["cache"].get(key)
        if cached:
            record = ledger["candidates"][cached]
            source = _verified(project, record)
            if not req.get("dry_run"):
                for target in jobs:
                    results.append(_save_candidate(project, ledger, target, params, source.read_bytes()))
        else:
            if len(job["references"]) > 16:
                raise MangaError("Reduce selected references to 16 or fewer")
            pending[key] = params
    reserve = len(pending) * unit * (1 + retries)
    summary = {"requests": len(pending), "reserve_cents": reserve, "spent_cents": ledger["spent_cents"]}
    if req.get("dry_run"):
        return dict(summary, within_budget=ledger["spent_cents"] + reserve <= budget)
    if pending:
        if not os.environ.get("OPENAI_API_KEY") or os.environ.get("MANGAFORGE_ALLOW_PAID") != "1":
            raise MangaError("Paid generation disabled. Configure local opt-in or register external PNGs.")
        if ledger["spent_cents"] + reserve > budget:
            raise MangaError("Project budget exceeded. Reduce targets or retries.")
    # Reserve before sending. Interrupted attempts remain charged conservatively.
    ledger["spent_cents"] += reserve
    atomic_json(path, ledger)
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for key in pending:
            job = groups[key][0]
            refs = []
            for ref in job["references"]:
                raw = safe_path(project.root, ref["path"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
                    raise MangaError("Reference changed. Refresh jobs.")
                refs.append(raw)
            futures[key] = pool.submit(_worker, provider, job, refs, retries)
        for key, future in futures.items():
            raw, error, attempts, elapsed = future.result()
            ledger["spent_cents"] -= (1 + retries - attempts) * unit
            if not error:
                try:
                    for job in groups[key]:
                        item = _save_candidate(project, ledger, job, pending[key], raw)
                        ledger["cache"][key] = item["candidate_id"]
                        results.append(item)
                except MangaError as exc:
                    error = str(exc)
            event = dict(key=key, attempts=attempts, seconds=elapsed, estimated_cents=attempts * unit,
                         error=error, parameters=pending[key], job_hash=groups[key][0]["job_hash"])
            ledger["history"].append(event)
            if error:
                errors.append(event)
            atomic_json(path, ledger)
    return dict(summary, ok=not errors, spent_cents=ledger["spent_cents"], candidates=results, errors=errors)


def generation(project, request: dict) -> dict:
    """Register, list, compare, generate or explicitly promote candidate artwork."""
    if not isinstance(request, dict):
        raise MangaError("Supply a generation request object")
    path = safe_path(project.root, "generation.json")
    lock = project.root / ".generation.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise MangaError("Generation busy. Retry later.") from None
    try:
        project._reload()
        ledger = json_read(path) if path.exists() else {
            "version": 1, "spent_cents": 0, "candidates": {}, "history": [], "cache": {},
        }
        if not isinstance(ledger, dict) or ledger.get("version") != 1:
            raise MangaError("Unsupported generation ledger")
        action = request.get("action")
        fields = {"register": {"action", "page_id", "panel_id", "expected_hash", "source"},
                  "compare": {"action", "candidate_id"},
                  "promote": {"action", "candidate_id", "replace_sha256"}, "list": {"action"}}
        if not isinstance(action, str) or (action in fields and request.keys() - fields[action]):
            raise MangaError("Unexpected generation fields. Only generate supports dry_run.")
        if action == "list":
            return ledger
        if action == "generate":
            return _batch(project, request, ledger, path, OpenAIImages())
        if action == "register":
            job = _job(project, request)
            source = request.get("source")
            if not isinstance(source, str) or not safe_path(project.root, source).is_file():
                raise MangaError("Supply a project-relative PNG source")
            result = _save_candidate(project, ledger, job, {"model": "external"},
                                     safe_path(project.root, source).read_bytes())
        elif action in ("compare", "promote"):
            cid = request.get("candidate_id")
            if not isinstance(cid, str) or cid not in ledger["candidates"]:
                raise MangaError("Unknown candidate_id. List candidates first.")
            item = ledger["candidates"][cid]
            if action == "compare":
                return _compare(project, item)
            result = project.attach(item["page_id"], item["panel_id"], _verified(project, item),
                                    item["job_hash"], request.get("replace_sha256"))
            ledger["history"].append({"promoted": cid, **result})
        else:
            raise MangaError("Choose list, register, compare, generate or promote")
        atomic_json(path, ledger)
        return result
    finally:
        lock.rmdir()
