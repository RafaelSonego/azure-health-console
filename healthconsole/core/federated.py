"""Federated credentials in words: who outside Azure signs in as a managed identity or an app registration without a
secret (an AKS service account, a GitHub repo, an Azure DevOps service connection, a Terraform workspace, any other
issuer)."""
import re

SERVICE_ACCOUNT = re.compile(r"^system:serviceaccount:([^:]+):([^:]+)$")
GITHUB = "https://token.actions.githubusercontent.com"
GITHUB_SUBJECT = re.compile(r"^repo:([^:]+):(ref|environment|pull_request)(?::(.+))?$")
DEVOPS_SC = re.compile(r"^sc://([^/]+)/([^/]+)/(.+)$")
TERRAFORM = re.compile(r"^organization:([^:]+):project:([^:]+):workspace:([^:]+):run_phase:([^:]+)$")


def credential_words(issuer, subject, clusters):
    """(who signs in, in words) for one federated credential; `clusters` [{name, issuer}] for AKS issuers."""
    issuer = (issuer or "").rstrip("/")
    account = SERVICE_ACCOUNT.match(subject or "")
    cluster = next((c for c in clusters if (c.get("issuer") or "").rstrip("/") == issuer), None)
    if account:
        where = f"AKS cluster {cluster['name']}" if cluster else (
            "an AKS cluster you can't see (deleted, or in a subscription you can't read)")
        return f"{where}: service account {account.group(2)} in namespace {account.group(1)}"
    if issuer == GITHUB:
        found = GITHUB_SUBJECT.match(subject or "")
        if found:
            what = {"ref": "branch or tag", "environment": "environment", "pull_request": "pull requests"}[found.group(2)]
            return f"GitHub repo {found.group(1)}, {what}" + (f" {found.group(3)}" if found.group(3) else "")
        return f"GitHub: {subject}"
    devops = DEVOPS_SC.match(subject or "")
    if devops:
        return f"Azure DevOps service connection {devops.group(3)} ({devops.group(1)}/{devops.group(2)})"
    terraform = TERRAFORM.match(subject or "")
    if terraform:
        host = re.sub(r"^https?://", "", issuer)
        return f"Terraform workspace {terraform.group(3)} ({terraform.group(4)}) in {terraform.group(1)}/{terraform.group(2)} on {host}"
    if (subject or "").startswith("/eid1/") and "login.microsoftonline.com" in issuer:
        return "an Azure DevOps service connection (its name isn't in the credential)"
    return f"{subject} from {issuer}"
