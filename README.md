# AWS IaC Terraform Agent

A command-line helper that writes AWS Terraform code for you using the official [`terraform-aws-modules`](https://github.com/terraform-aws-modules) libraries.

## Why this exists

When you ask a normal AI chat to write Terraform, it often guesses module versions or invents variable names that do not exist. This tool fixes that by checking the live Terraform Registry and GitHub `terraform-aws-modules` repositories first, reading the real `variables.tf`, `outputs.tf`, and examples, and only then writing your `.tf` files.

## What it does

- **Checks real module docs before writing code:** Looks up exact module versions, inputs, and outputs from the Terraform Registry and GitHub.
- **Keeps files organized by AWS service:** Splits resources into clean files like `vpc.tf`, `s3.tf`, `security_groups.tf`, `ec2.tf`, and `rds.tf` instead of one giant `main.tf`.
- **Supports dev/prod folder layouts:** Can set up a shared `modules/` folder alongside separate `environments/dev/` and `environments/prod/` folders with their own `terraform.tfvars` and `backend.tf`.
- **Works with any AI model:** Uses LiteLLM under the hood, so you can plug in Gemini, OpenAI, Claude, or a local Ollama model.
- **Saves and checks files locally:** Can write the `.tf` files directly to a folder and run `terraform fmt` / `terraform validate` if Terraform is installed on your machine.

## Getting started

### 1. Create a virtual environment and install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Add your API key

Copy the example config file:

```powershell
Copy-Item .env.example .env
```

Open `.env` and add the key for the model you want to use:

- **Gemini:** set `LLM_MODEL=gemini/gemini-3.5-flash-lite` and `GEMINI_API_KEY=...`
- **OpenAI:** set `LLM_MODEL=openai/gpt-4o` and `OPENAI_API_KEY=...`
- **Claude:** set `LLM_MODEL=anthropic/claude-sonnet-4-20250514` and `ANTHROPIC_API_KEY=...`
- **Local Ollama:** set `LLM_MODEL=ollama/qwen2.5-coder:14b` (no API key needed)

`GITHUB_TOKEN` is optional. Public `terraform-aws-modules` repos work fine without it; adding one only raises GitHub's hourly request limit.

## How to use it

**Interactive chat:**

```powershell
aws-iac-agent
```

Type what you want to build, answer any follow-up questions, and use `/reset` to start fresh or `/exit` to quit.

**Single command (writes files straight to a folder):**

```powershell
aws-iac-agent --prompt "Create a VPC with 2 public and 2 private subnets, 2 S3 buckets, 2 t3.xlarge EC2 instances (App and Jump), and 1 private RDS MSSQL database in us-east-1" --output-dir ./generated_tf/flashpro
```

**Switch models on the fly with `--model`:**

```powershell
aws-iac-agent --model openai/gpt-4o --prompt "Create an encrypted S3 bucket for logs in us-east-1"
```

## Project layout

```text
src/aws_iac_agent/
  agent.py     # Conversation loop and tool execution
  cli.py       # Terminal interface
  prompts.py   # AWS/Terraform rules and file layout instructions
  tools.py     # Terraform Registry, GitHub, file writer, and terraform check tools
tests/
  test_tools.py
```

## Running the tests

```powershell
pytest
```
