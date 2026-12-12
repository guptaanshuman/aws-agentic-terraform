"""Unit tests for aws_iac_agent tools and agent wrapper."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from aws_iac_agent import tools
from aws_iac_agent.agent import AwsIacAgent, normalize_model_name


def test_search_terraform_modules_success() -> None:
    payload = {
        "modules": [
            {
                "id": "terraform-aws-modules/vpc/aws/5.8.1",
                "name": "vpc",
                "version": "5.8.1",
                "description": "Terraform module which creates VPC resources on AWS",
                "downloads": 123456,
            }
        ]
    }
    with patch("aws_iac_agent.tools._http_get_json", return_value=payload):
        result = tools.search_terraform_modules("vpc")

    assert result["count"] == 1
    assert result["modules"][0]["source"] == "terraform-aws-modules/vpc/aws"
    assert result["modules"][0]["version"] == "5.8.1"


def test_get_module_versions_success() -> None:
    payload = {
        "modules": [
            {"versions": [{"version": "5.0.0"}, {"version": "5.8.0"}, {"version": "5.8.1"}]}
        ]
    }
    with patch("aws_iac_agent.tools._http_get_json", return_value=payload):
        result = tools.get_module_versions("terraform-aws-vpc")

    assert result["source"] == "terraform-aws-modules/vpc/aws"
    assert result["latest"] == "5.8.1"
    assert result["total_versions"] == 3


def test_get_module_details_success() -> None:
    payload = {
        "version": "5.8.1",
        "description": "VPC module",
        "root": {
            "inputs": [
                {"name": "cidr", "type": "string", "required": False, "default": "\"10.0.0.0/16\"", "description": "VPC CIDR"}
            ],
            "outputs": [{"name": "vpc_id", "description": "The ID of the VPC"}],
            "provider_dependencies": [{"name": "aws", "version": ">= 5.0"}],
        },
        "submodules": [{"path": "modules/vpc-endpoints"}],
    }
    with patch("aws_iac_agent.tools._http_get_json", return_value=payload):
        result = tools.get_module_details("vpc", version="5.8.1")

    assert result["version"] == "5.8.1"
    assert result["inputs"][0]["name"] == "cidr"
    assert result["outputs"][0]["name"] == "vpc_id"
    assert result["submodules"] == ["modules/vpc-endpoints"]


def test_fetch_github_module_file_falls_back_to_main() -> None:
    resp_404 = MagicMock(status_code=404)
    resp_200 = MagicMock(status_code=200, text='variable "name" {}')
    resp_200.raise_for_status.return_value = None

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.get.side_effect = [resp_404, resp_200]

    with patch("aws_iac_agent.tools.httpx.Client", return_value=mock_client):
        result = tools.fetch_github_module_file("vpc", "variables.tf")

    assert result["ref"] == "main"
    assert 'variable "name"' in result["content"]
    assert result["truncated"] is False


def test_search_handles_http_error() -> None:
    with patch("aws_iac_agent.tools._http_get_json", side_effect=httpx.ConnectError("offline")):
        result = tools.search_terraform_modules("vpc")
    assert "error" in result


def test_write_terraform_file_and_reject_traversal(tmp_path: Path) -> None:
    ok = tools.write_terraform_file(
        str(tmp_path),
        "versions.tf",
        'terraform {\n  required_version = ">= 1.5.0"\n}',
    )
    assert ok["written_file"].endswith("versions.tf")
    assert (tmp_path / "versions.tf").read_text(encoding="utf-8").endswith("\n")

    bad = tools.write_terraform_file(str(tmp_path), "../escape.tf", "bad")
    assert "error" in bad


def test_run_terraform_check_without_binary(tmp_path: Path) -> None:
    with patch("aws_iac_agent.tools.shutil.which", return_value=None):
        result = tools.run_terraform_check(str(tmp_path))
    assert result["available"] is False


def test_normalize_model_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert normalize_model_name(None) == "gemini/gemini-3.5-flash-lite"
    assert normalize_model_name("gemini-3.5-flash-lite") == "gemini/gemini-3.5-flash-lite"
    assert normalize_model_name("openai/gpt-4o") == "openai/gpt-4o"
    assert normalize_model_name("anthropic/claude-sonnet-4-20250514") == "anthropic/claude-sonnet-4-20250514"
    assert normalize_model_name("ollama/qwen2.5-coder:14b") == "ollama/qwen2.5-coder:14b"


def test_agent_ask_with_tool_call_and_mock_completion(tmp_path: Path) -> None:
    tool_call = SimpleNamespace(
        id="call_1",
        function=SimpleNamespace(
            name="write_terraform_file",
            arguments=f'{{"output_dir": "{tmp_path.as_posix()}", "filename": "vpc.tf", "content": "# vpc"}}',
        ),
    )
    first_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tool_call]))])
    second_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="```hcl\n# vpc\n```", tool_calls=[]))])
    mock_completion = MagicMock(side_effect=[first_resp, second_resp])

    agent = AwsIacAgent(model="openai/gpt-4o", completion_fn=mock_completion)
    reply = agent.ask("Create a VPC", output_dir=tmp_path.as_posix())

    assert "```hcl" in reply
    assert (tmp_path / "vpc.tf").read_text(encoding="utf-8") == "# vpc\n"
    assert mock_completion.call_count == 2


def test_agent_allows_local_ollama_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("LLM_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    agent = AwsIacAgent(model="ollama/qwen2.5-coder:14b")
    assert agent.model == "ollama/qwen2.5-coder:14b"


def test_agent_requires_api_key_for_hosted_models(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("LLM_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LLM_API_BASE"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError, match="No LLM API key found"):
        AwsIacAgent(model="openai/gpt-4o")
