"""Grounding and workspace tools for the AWS IaC Terraform Agent."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

REGISTRY_BASE = "https://registry.terraform.io/v1/modules"
GITHUB_API_BASE = "https://api.github.com/repos/terraform-aws-modules"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/terraform-aws-modules"
DEFAULT_TIMEOUT = 15.0
MAX_FILE_CHARS = 30000


def _github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "aws-iac-agent/0.1"}
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _http_get_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    with httpx.Client(timeout=DEFAULT_TIMEOUT, follow_redirects=True) as client:
        resp = client.get(url, params=params, headers=headers)
        resp.raise_for_status()
        return resp.json()


def _normalize_repo_name(module_or_repo: str) -> str:
    """Normalize 'vpc' or 'terraform-aws-vpc' to 'terraform-aws-vpc'."""
    name = module_or_repo.strip().strip("/")
    if name.startswith("terraform-aws-"):
        return name
    return f"terraform-aws-{name}"


def _normalize_module_name(module_or_repo: str) -> str:
    """Normalize 'terraform-aws-vpc' or 'vpc' to 'vpc' for Terraform Registry."""
    name = module_or_repo.strip().strip("/")
    if name.startswith("terraform-aws-"):
        return name.removeprefix("terraform-aws-")
    return name


def search_terraform_modules(query: str, limit: int = 10) -> dict[str, Any]:
    """Search official terraform-aws-modules on the Terraform Registry.

    Args:
        query: Search keyword such as 'vpc', 'eks', 'rds', or 's3'.
        limit: Maximum number of matching modules to return (1-25).
    """
    clamped_limit = max(1, min(limit, 25))
    try:
        data = _http_get_json(
            f"{REGISTRY_BASE}/search",
            params={
                "q": query,
                "provider": "aws",
                "namespace": "terraform-aws-modules",
                "limit": clamped_limit,
            },
        )
    except httpx.HTTPError as exc:
        return {"error": f"Failed to search Terraform Registry: {exc}"}

    modules = [
        {
            "id": item.get("id"),
            "name": item.get("name"),
            "version": item.get("version"),
            "description": item.get("description"),
            "source": f"terraform-aws-modules/{item.get('name')}/aws",
            "downloads": item.get("downloads"),
        }
        for item in data.get("modules", [])
    ]
    return {"query": query, "count": len(modules), "modules": modules}


def get_module_versions(module_name: str) -> dict[str, Any]:
    """List published versions for a terraform-aws-modules AWS module.

    Args:
        module_name: Short module name (e.g., 'vpc', 'eks', 's3-bucket').
    """
    short_name = _normalize_module_name(module_name)
    try:
        data = _http_get_json(f"{REGISTRY_BASE}/terraform-aws-modules/{short_name}/aws/versions")
    except httpx.HTTPError as exc:
        return {"error": f"Failed to fetch versions for '{short_name}': {exc}"}

    raw_versions: list[dict[str, Any]] = []
    for entry in data.get("modules", []):
        raw_versions.extend(entry.get("versions", []))

    versions = [v.get("version") for v in raw_versions if v.get("version")]
    return {
        "source": f"terraform-aws-modules/{short_name}/aws",
        "latest": versions[-1] if versions else None,
        "recent_versions": versions[-15:],
        "total_versions": len(versions),
    }


def get_module_details(module_name: str, version: str | None = None) -> dict[str, Any]:
    """Fetch verified inputs, outputs, and submodules from the Terraform Registry.

    Args:
        module_name: Short module name (e.g., 'vpc', 'rds', 'lambda').
        version: Optional exact version (e.g., '5.8.1'). Defaults to latest.
    """
    short_name = _normalize_module_name(module_name)
    suffix = f"/{version.strip()}" if version and version.strip() else ""
    url = f"{REGISTRY_BASE}/terraform-aws-modules/{short_name}/aws{suffix}"
    try:
        data = _http_get_json(url)
    except httpx.HTTPError as exc:
        return {"error": f"Failed to fetch details for '{short_name}' ({version or 'latest'}): {exc}"}

    root = data.get("root", {})
    inputs = [
        {
            "name": inp.get("name"),
            "type": inp.get("type"),
            "required": inp.get("required", False),
            "default": inp.get("default"),
            "description": inp.get("description"),
        }
        for inp in root.get("inputs", [])
    ]
    outputs = [
        {"name": out.get("name"), "description": out.get("description")}
        for out in root.get("outputs", [])
    ]
    submodules = [sub.get("path") for sub in data.get("submodules", []) if sub.get("path")]

    return {
        "source": f"terraform-aws-modules/{short_name}/aws",
        "version": data.get("version"),
        "description": data.get("description"),
        "provider_dependencies": [
            {"name": d.get("name"), "version": d.get("version")}
            for d in root.get("provider_dependencies", [])
        ],
        "submodules": submodules,
        "inputs_count": len(inputs),
        "inputs": inputs,
        "outputs": outputs,
    }


def list_github_directory(module_or_repo: str, path: str = "", ref: str | None = None) -> dict[str, Any]:
    """List files and subdirectories in a terraform-aws-modules GitHub repository.

    Args:
        module_or_repo: Module name ('vpc') or repo name ('terraform-aws-vpc').
        path: Relative directory path (e.g., '', 'examples', 'modules').
        ref: Optional git tag/branch (e.g., 'v5.8.1' or 'master').
    """
    repo = _normalize_repo_name(module_or_repo)
    clean_path = path.strip().strip("/")
    url = f"{GITHUB_API_BASE}/{repo}/contents/{clean_path}" if clean_path else f"{GITHUB_API_BASE}/{repo}/contents"
    params = {"ref": ref} if ref else None
    try:
        data = _http_get_json(url, params=params, headers=_github_headers())
    except httpx.HTTPError as exc:
        return {"error": f"Failed to list GitHub path '{repo}/{clean_path}': {exc}"}

    if not isinstance(data, list):
        return {"error": f"Path '{clean_path}' is not a directory in '{repo}'."}

    entries = [
        {"name": item.get("name"), "path": item.get("path"), "type": item.get("type")}
        for item in data
    ]
    return {"repo": repo, "path": clean_path or "/", "entries": entries}


def fetch_github_module_file(module_or_repo: str, file_path: str, ref: str | None = None) -> dict[str, Any]:
    """Fetch raw file contents from a terraform-aws-modules GitHub repository.

    Args:
        module_or_repo: Module name ('vpc') or repo name ('terraform-aws-vpc').
        file_path: Path inside the repo (e.g., 'variables.tf', 'outputs.tf', 'examples/complete/main.tf').
        ref: Optional git tag/branch. If omitted, tries 'master' then 'main'.
    """
    repo = _normalize_repo_name(module_or_repo)
    clean_path = file_path.strip().lstrip("/")
    refs_to_try = [ref.strip()] if ref and ref.strip() else ["master", "main"]

    last_error: str | None = None
    with httpx.Client(timeout=DEFAULT_TIMEOUT, follow_redirects=True) as client:
        for candidate_ref in refs_to_try:
            url = f"{GITHUB_RAW_BASE}/{repo}/{candidate_ref}/{clean_path}"
            try:
                resp = client.get(url, headers=_github_headers())
                if resp.status_code == 404:
                    last_error = f"404 Not Found at {url}"
                    continue
                resp.raise_for_status()
                content = resp.text
                truncated = len(content) > MAX_FILE_CHARS
                if truncated:
                    content = content[:MAX_FILE_CHARS] + "\n\n... [truncated]"
                return {
                    "repo": repo,
                    "ref": candidate_ref,
                    "file_path": clean_path,
                    "truncated": truncated,
                    "content": content,
                }
            except httpx.HTTPError as exc:
                last_error = str(exc)

    return {"error": f"Could not fetch '{repo}/{clean_path}': {last_error}"}


def write_terraform_file(output_dir: str, filename: str, content: str) -> dict[str, Any]:
    """Write a single generated Terraform file into a target directory.

    Call this tool once per file (e.g. 'versions.tf', 'providers.tf', 'locals.tf',
    'variables.tf', 'main.tf', 'outputs.tf').

    Args:
        output_dir: Target directory path where the file should be written.
        filename: Relative filename including extension (e.g., 'main.tf').
        content: Complete HCL content for the file.
    """
    clean_name = filename.strip().lstrip("/\\")
    if not clean_name:
        return {"error": "filename must not be empty."}

    base_dir = Path(output_dir).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    candidate = (base_dir / clean_name).resolve()
    if base_dir != candidate and base_dir not in candidate.parents:
        return {"error": f"Refusing to write outside output_dir: '{filename}'"}

    candidate.parent.mkdir(parents=True, exist_ok=True)
    candidate.write_text(content.rstrip() + "\n", encoding="utf-8")

    return {"output_dir": str(base_dir), "written_file": str(candidate)}


def run_terraform_check(work_dir: str) -> dict[str, Any]:
    """Run `terraform fmt -check` and `terraform validate` if Terraform CLI is installed.

    Args:
        work_dir: Directory containing the Terraform files.
    """
    tf_bin = shutil.which("terraform")
    if not tf_bin:
        return {
            "available": False,
            "message": "Terraform CLI ('terraform') is not installed or not on PATH. Skipping local validation.",
        }

    target = Path(work_dir).resolve()
    if not target.is_dir():
        return {"available": True, "error": f"Directory does not exist: {target}"}

    fmt_proc = subprocess.run(
        [tf_bin, "fmt", "-check", "-recursive"],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    validate_proc = subprocess.run(
        [tf_bin, "validate"],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "available": True,
        "fmt_exit_code": fmt_proc.returncode,
        "fmt_output": (fmt_proc.stdout + fmt_proc.stderr).strip(),
        "validate_exit_code": validate_proc.returncode,
        "validate_output": (validate_proc.stdout + validate_proc.stderr).strip(),
    }


ALL_TOOLS: list[Callable[..., Any]] = [
    search_terraform_modules,
    get_module_versions,
    get_module_details,
    list_github_directory,
    fetch_github_module_file,
    write_terraform_file,
    run_terraform_check,
]

TOOL_REGISTRY: dict[str, Callable[..., Any]] = {fn.__name__: fn for fn in ALL_TOOLS}


def _tool_schema(
    name: str,
    description: str,
    properties: dict[str, dict[str, Any]],
    required: list[str],
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


OPENAI_TOOLS: list[dict[str, Any]] = [
    _tool_schema(
        "search_terraform_modules",
        "Search official terraform-aws-modules on the Terraform Registry.",
        {
            "query": {"type": "string", "description": "Search keyword such as 'vpc', 'eks', 'rds', or 's3'."},
            "limit": {"type": "integer", "description": "Maximum number of modules to return (1-25)."},
        },
        ["query"],
    ),
    _tool_schema(
        "get_module_versions",
        "List published versions for a terraform-aws-modules AWS module.",
        {
            "module_name": {"type": "string", "description": "Short module name (e.g., 'vpc', 'eks', 's3-bucket')."},
        },
        ["module_name"],
    ),
    _tool_schema(
        "get_module_details",
        "Fetch verified inputs, outputs, and submodules from the Terraform Registry.",
        {
            "module_name": {"type": "string", "description": "Short module name (e.g., 'vpc', 'rds', 'lambda')."},
            "version": {"type": "string", "description": "Optional exact version (e.g., '5.8.1'). Defaults to latest."},
        },
        ["module_name"],
    ),
    _tool_schema(
        "list_github_directory",
        "List files and subdirectories in a terraform-aws-modules GitHub repository.",
        {
            "module_or_repo": {"type": "string", "description": "Module name ('vpc') or repo name ('terraform-aws-vpc')."},
            "path": {"type": "string", "description": "Relative directory path (e.g., '', 'examples', 'modules')."},
            "ref": {"type": "string", "description": "Optional git tag/branch (e.g., 'v5.8.1' or 'master')."},
        },
        ["module_or_repo"],
    ),
    _tool_schema(
        "fetch_github_module_file",
        "Fetch raw file contents from a terraform-aws-modules GitHub repository.",
        {
            "module_or_repo": {"type": "string", "description": "Module name ('vpc') or repo name ('terraform-aws-vpc')."},
            "file_path": {"type": "string", "description": "Path inside the repo (e.g., 'variables.tf', 'examples/complete/main.tf')."},
            "ref": {"type": "string", "description": "Optional git tag/branch. Defaults to 'master' then 'main'."},
        },
        ["module_or_repo", "file_path"],
    ),
    _tool_schema(
        "write_terraform_file",
        "Write a single generated Terraform file into a target directory. Call once per file.",
        {
            "output_dir": {"type": "string", "description": "Target directory path where the file should be written."},
            "filename": {"type": "string", "description": "Relative filename including extension (e.g., 'vpc.tf')."},
            "content": {"type": "string", "description": "Complete HCL content for the file."},
        },
        ["output_dir", "filename", "content"],
    ),
    _tool_schema(
        "run_terraform_check",
        "Run terraform fmt -check and terraform validate if Terraform CLI is installed.",
        {
            "work_dir": {"type": "string", "description": "Directory containing the Terraform files."},
        },
        ["work_dir"],
    ),
]
