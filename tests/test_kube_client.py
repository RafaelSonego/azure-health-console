"""The Kubernetes client: which credential a kubeconfig context gets, which files are read, and how answers are read."""
import pytest

from healthconsole.core.explore import kube


class Tokens:
    def __init__(self):
        self.asked = []

    def get_token(self, scope):
        self.asked.append(scope)
        return "entra-token"


class Arm:
    def __init__(self):
        self.token_provider = Tokens()


# ------------------------------------------------------------------ the credential a context gets

@pytest.mark.parametrize("user", [{"exec": {"command": "kubelogin", "args": ["get-token"]}},
                                  {"auth-provider": {"name": "azure"}},
                                  {"exec": {"command": "rm"}, "token": "static-but-ignored"}])
def test_an_entra_context_gets_the_console_s_own_token_and_its_command_is_never_run(user, tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a kubeconfig command ran"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("a kubeconfig command ran"))
    arm = Arm()
    source = kube._token_source(arm, user, tmp_path / "config")
    assert source() == "entra-token" and arm.token_provider.asked == [kube.AKS_AAD_SERVER_APP]


def test_a_static_token_or_a_token_file_beside_the_kubeconfig_is_used(tmp_path):
    arm = Arm()
    assert kube._token_source(arm, {"token": "abc"}, tmp_path / "config")() == "abc"
    (tmp_path / "t.txt").write_text("from-file\n")
    assert kube._token_source(arm, {"tokenFile": "t.txt"}, tmp_path / "config")() == "from-file"
    assert arm.token_provider.asked == []


def test_a_client_certificate_context_is_refused():
    with pytest.raises(kube.KubeUnavailable, match="client-certificate"):
        kube._token_source(Arm(), {"client-certificate-data": "x", "client-key-data": "y"}, None)


# ------------------------------------------------------------------ which kubeconfig files are read

def test_kubeconfig_files_skip_hidden_files_and_folders_and_keep_order(tmp_path, monkeypatch):
    folder = tmp_path / "configs"
    folder.mkdir()
    for name in ("b.yaml", "a.yaml", ".hidden", ".DS_Store"):
        (folder / name).write_text("x")
    (folder / "sub").mkdir()
    one = tmp_path / "one"
    one.write_text("x")
    monkeypatch.setenv("KUBECONFIG", f"{one}{kube.os.pathsep}{tmp_path / 'missing'}")
    monkeypatch.setattr(kube, "_desktop_dirs", lambda: [])
    assert kube.kubeconfig_files([str(folder), str(one)]) == [one, folder / "a.yaml", folder / "b.yaml"]


def test_without_kubeconfig_set_the_home_config_is_read(tmp_path, monkeypatch):
    monkeypatch.delenv("KUBECONFIG", raising=False)
    monkeypatch.setattr(kube.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".kube").mkdir()
    (tmp_path / ".kube" / "config").write_text("x")
    assert kube.kubeconfig_files() == [tmp_path / ".kube" / "config"]
    desktop = kube._desktop_dirs()
    assert tmp_path / "Library" / "Application Support" / "AKS desktop" / "kubeconfigs" in desktop
    assert tmp_path / ".config" / "Headlamp" / "kubeconfigs" in desktop


# ------------------------------------------------------------------ reading answers

class Answer:
    def __init__(self, status=200, chunks=(b'{"items": [1]}',), encoding="utf-8"):
        self.status_code, self.headers, self.encoding, self._chunks, self.closed = status, {}, encoding, chunks, False

    def iter_content(self, size):
        assert size == 1024 * 1024
        yield from self._chunks

    def json(self):
        return {"message": "denied"}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise kube.requests.HTTPError(str(self.status_code))

    def close(self):
        self.closed = True


def client(answer, sent=None):
    made = kube.KubeClient.__new__(kube.KubeClient)
    made.server, made._token_source = "https://api.example", lambda: "tok"

    def request(method, url, **kwargs):
        if sent is not None:
            sent.append((url, kwargs.get("params"), kwargs["headers"]["Authorization"], kwargs.get("stream")))
        return answer
    made._session = type("S", (), {"request": staticmethod(request)})()
    return made


def test_an_answer_is_streamed_with_the_token_and_decoded():
    sent = []
    assert client(Answer(), sent).get("/api/v1/pods", {"limit": "5"}) == {"items": [1]}
    assert sent == [("https://api.example/api/v1/pods", {"limit": "5"}, "Bearer tok", True)]
    assert client(Answer(chunks=(b"caf\xc3\xa9 ", b"\xff"))).get("/api/v1/pods", raw=True) == "café �"
    assert client(Answer(chunks=(b"\xe9",), encoding="latin-1")).get("/api/v1/pods", raw=True) == "é"


@pytest.mark.parametrize("status", [401, 403])
def test_no_access_is_said_as_such(status):
    with pytest.raises(kube.KubeUnavailable, match=f"HTTP {status}"):
        client(Answer(status)).get("/api/v1/pods")


def test_a_missing_list_is_none_and_its_connection_handed_back():
    answer = Answer(404)
    assert client(answer).get("/api/v1/pods") is None and answer.closed
    with pytest.raises(kube.requests.HTTPError):
        client(Answer(500)).get("/api/v1/pods")


def test_an_answer_of_exactly_the_limit_is_read_and_one_byte_more_is_not(monkeypatch):
    monkeypatch.setattr(kube, "MAX_RESPONSE_BYTES", 10)
    assert client(Answer(chunks=(b'{"a": 12}', b" "))).get("/api/v1/pods") == {"a": 12}  # 10 bytes
    over = Answer(chunks=(b'{"a": 123}', b" "))
    with pytest.raises(kube.KubeUnavailable, match="over 0 MB"):
        client(over).get("/api/v1/pods")
    assert over.closed


def test_the_ceiling_is_128_mb():
    assert kube.MAX_RESPONSE_BYTES == 128 * 1024 * 1024  # one answer above it is refused, not decoded


def test_lists_come_from_items():
    assert client(Answer(chunks=(b'{"items": [{"a": 1}], "kind": "List"}',))).items("/api/v1/pods") == [{"a": 1}]
    assert client(Answer(404)).items("/api/v1/pods") == []
