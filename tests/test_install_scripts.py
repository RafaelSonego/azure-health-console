import base64
import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
SH = (ROOT / "install.sh").read_text()
PS1 = (ROOT / "install.ps1").read_text()
KEY = serialization.load_pem_public_key((ROOT / "healthconsole" / "release-signing.pem").read_bytes())


def test_both_scripts_carry_the_package_s_release_key():
    embedded = re.search(r"RELEASE_KEY='(-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----)'", SH, re.S).group(1)
    assert serialization.load_pem_public_key(embedded.encode()).public_numbers() == KEY.public_numbers()
    x = re.search(r'\$KeyX = "([^"]+)"', PS1).group(1)
    y = re.search(r'\$KeyY = "([^"]+)"', PS1).group(1)
    numbers = KEY.public_numbers()
    assert (base64.b64decode(x), base64.b64decode(y)) == (numbers.x.to_bytes(32, "big"), numbers.y.to_bytes(32, "big"))


def test_both_scripts_install_only_by_hash_from_the_checked_constraints():
    for script in (SH, PS1):
        installs = [line for line in script.splitlines() if re.search(r"pipx\b.*install --force", line, re.I)]
        assert len(installs) == 1 and "--pip-args=--require-hashes --no-cache-dir -c constraints.txt" in installs[0].replace('"', "")
    assert SH.index('verify "$work/release"') < SH.index("install --force")
    assert PS1.index("Test-Release $release") < PS1.index("install --force")


def test_a_cut_off_download_runs_nothing():
    """curl | sh and irm | iex run what arrived: the work happens only in the last line (sh) or one block (ps1)."""
    assert SH.rstrip().splitlines()[-1] == 'main "$@"'
    code = [line for line in PS1.splitlines() if line.strip() and not line.startswith("#")]
    assert code[0] == "& {" and code[-1] == "}"
    assert not re.search(r"^\s*exit\b", PS1, re.M)  # exit inside iex would close the user's PowerShell window


def test_install_sh_keeps_lf_and_install_ps1_is_ascii_for_windows_powershell_5():
    assert "install.sh text eol=lf" in (ROOT / ".gitattributes").read_text()
    assert PS1.isascii()  # 5.1 reads a saved script without a BOM as the ANSI code page


def sign_release(folder, constraints=b"azure-health-console==9.9.9 \\\n    --hash=sha256:" + b"1" * 64 + b"\n"):
    key = ec.generate_private_key(ec.SECP256R1())
    folder.mkdir()
    (folder / "constraints.txt").write_bytes(constraints)
    sums = f"{hashlib.sha256(constraints).hexdigest()}  constraints.txt\n".encode()
    (folder / "SHA256SUMS.txt").write_bytes(sums)
    (folder / "SHA256SUMS.txt.sig").write_bytes(key.sign(sums, ec.ECDSA(hashes.SHA256())))
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def sh_verify(tmp_path, folder, pem):
    library = tmp_path / "lib.sh"
    library.write_text(SH.rstrip().rsplit("\n", 1)[0] + "\n")  # everything but the main call
    script = f'. "{library}"; PACKAGE=ahc-not-installed; RELEASE_KEY="$(cat "{tmp_path / "key.pem"}")"; verify "{folder}"'
    (tmp_path / "key.pem").write_bytes(pem)
    return subprocess.run(["sh", "-c", script], capture_output=True, text=True)


@pytest.mark.skipif(not (shutil.which("sh") and shutil.which("openssl")), reason="needs sh and openssl")
def test_install_sh_accepts_the_signed_release_and_refuses_a_changed_one(tmp_path):
    folder = tmp_path / "release"
    pem = sign_release(folder)
    assert sh_verify(tmp_path, folder, pem).returncode == 0
    (folder / "constraints.txt").write_bytes(b"evil")
    assert "constraints.txt isn't the released file" in sh_verify(tmp_path, folder, pem).stderr
    other = tmp_path / "other"
    sign_release(other)
    assert "isn't signed by the release pipeline" in sh_verify(tmp_path, other, pem).stderr


def test_a_chosen_version_never_comes_from_homebrew():
    """A tap holds only its newest version: AHC_VERSION (an older release or a pre-release) must go through pipx."""
    script = (ROOT / "install.sh").read_text()
    assert 'has brew && [ -z "${AHC_VERSION:-}" ]; then' in script


def fake_bin(tmp_path, system, brew=True, brew_has_console=False):
    """A PATH with only what the test allows: uname says `system`; brew logs its args and installs what it's asked."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    tools = {"uname": f"echo {system}", "openssl": "exit 0", "python3.14": "exit 0", "curl": "exit 22"}
    if brew:
        listed = "exit 0" if brew_has_console else "exit 1"
        tools["brew"] = (f'[ "$1" = list ] && {listed}\n'
                         f'echo "$*" >> "{tmp_path}/brew.log"\n'
                         f'last=$(eval echo \\${{$#}}); [ "$last" = azure-cli ] && last=az\n'
                         f'printf "#!/bin/sh\\nexit 0\\n" > "{bin_}/$last"; chmod +x "{bin_}/$last"')
    for name, body in tools.items():
        (bin_ / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_ / name).chmod(0o755)
    for name in ("sh", "cat", "cut", "sed", "mktemp", "mkdir", "rm", "chmod", "printf", "dirname"):
        if shutil.which(name):
            (bin_ / name).symlink_to(shutil.which(name))
    return bin_


def run_sh(tmp_path, bin_, call, env=None):
    library = tmp_path / "lib.sh"
    library.write_text(SH.rstrip().rsplit("\n", 1)[0] + "\n")
    return subprocess.run([str(bin_ / "sh"), "-c", f'. "{library}"; PACKAGE=ahc-not-installed; {call}'],
                          capture_output=True, text=True, env={"PATH": str(bin_), "TMPDIR": str(tmp_path), **(env or {})})


@pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")
def test_on_a_mac_with_homebrew_the_line_installs_the_azure_cli(tmp_path):
    result = run_sh(tmp_path, fake_bin(tmp_path, "Darwin"), "finish 9.9.9")
    assert "install --cask azure-cli" in (tmp_path / "brew.log").read_text()
    assert "Still needed" not in result.stdout and "sign in there" not in result.stdout  # not on PATH in this fake


@pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")
def test_without_homebrew_the_line_names_the_azure_cli_command(tmp_path):
    result = run_sh(tmp_path, fake_bin(tmp_path, "Linux", brew=False), "finish 9.9.9")
    assert "Still needed: the Azure CLI" in result.stdout
    assert "learn.microsoft.com/cli/azure/install-azure-cli" in result.stdout


@pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")
def test_a_chosen_version_on_a_mac_with_homebrew_installs_pipx_first(tmp_path):
    result = run_sh(tmp_path, fake_bin(tmp_path, "Darwin"), "main", env={"AHC_VERSION": "9.9.9"})
    assert (tmp_path / "brew.log").read_text().splitlines()[0] == "install pipx"
    assert "Couldn't download" in result.stderr  # went on to the signed download, past the pipx check


@pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")
def test_a_chosen_version_next_to_a_homebrew_copy_stops_with_the_side_by_side_commands(tmp_path):
    """pipx would put a second azure-health-console ahead of Homebrew's on PATH, and nothing would say which one runs."""
    result = run_sh(tmp_path, fake_bin(tmp_path, "Darwin", brew_has_console=True), "main", env={"AHC_VERSION": "9.9.9rc1"})
    assert result.returncode == 1 and not (tmp_path / "brew.log").exists()  # installed nothing, not even pipx
    assert "brew install pipx" in result.stderr
    assert 'pipx install --suffix=-rc "ahc-not-installed==9.9.9rc1"' in result.stderr
    assert "Couldn't download" not in result.stderr


def test_the_readme_s_remove_everything_covers_every_folder_the_console_writes_to():
    folders = set(re.findall(r'"(~/[^"]*?/azure-health-console)', (ROOT / "healthconsole/core/config.py").read_text()))
    steps = (ROOT / "README.md").read_text().split("### Remove everything", 1)[1].split("\n---", 1)[0]
    assert len(folders) == 3
    for folder in folders:
        assert steps.count(folder) == 2, f"{folder} on macOS and Linux"
        assert folder.replace("~", "$HOME").replace("/", "\\") in steps, f"{folder} on Windows"
