"""Profile-local, outbound-only enrollment. The verifier and credential never enter the dashboard."""
import base64
from contextlib import contextmanager
from contextvars import copy_context
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
from threading import Lock, Thread
import time
from urllib.parse import urlencode, urlsplit

from hermes_cli.config import get_config_path, load_config_readonly, save_config
from hermes_constants import get_hermes_home

from . import runtime as brain


PLUGIN = Path(__file__).resolve().parent
HOST = "hermes"
RANDOM = re.compile(r"[A-Za-z0-9_-]{43}")
_START_LOCK = Lock()
_WORKER = None


def target():
    home = Path(get_hermes_home()).resolve()
    if home / "plugins" / "brain-memory" != PLUGIN or Path(get_config_path()).resolve() != home / "config.yaml":
        raise ValueError("Open Brain in the personal Hermes profile where you installed it.")
    root = home / "brain-memory"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Brain needs an owner-only brain-memory directory in this profile.")
    return root


def issuer():
    value = os.environ.get("BRAIN_PAIRING_ISSUER", "https://brain.new")
    scheme, hostname, _ = brain.origin(value)
    if urlsplit(value).path not in ("", "/") or scheme == "http" and hostname != "127.0.0.1":
        raise ValueError("Set BRAIN_PAIRING_ISSUER to an HTTPS origin in the Hermes host environment.")
    return value.rstrip("/")


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(json.dumps(data).encode("ascii"))
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def locked(root):
    descriptor = os.open(root / "setup.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def read(path):
    with path.open("rb") as f:
        raw = f.read(16385)
    if len(raw) > 16384:
        raise ValueError("The local Brain setup file is invalid.")
    return json.loads(raw)


def new_request(root):
    verifier = secrets.token_urlsafe(32)
    info = root.parent.stat()
    request = {"issuer": issuer(), "host": HOST, "request": secrets.token_urlsafe(32),
               "challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")}
    state = {**request, "verifier": verifier, "profile": [str(root.parent), info.st_dev, info.st_ino],
             "phase": "waiting", "next": 0}
    write(root / "pending.json", state)
    return state


def public_descriptor(state):
    return {k: state[k] for k in ("issuer", "host", "request", "challenge")}


def request_state(root, retry):
    pending = root / "pending.json"
    state = read(pending) if pending.exists() else new_request(root)
    info = root.parent.stat()
    if (state["profile"] != [str(root.parent), info.st_dev, info.st_ino] or state["issuer"] != issuer()
            or state["host"] != HOST or not all(RANDOM.fullmatch(state[k]) for k in ("request", "verifier", "challenge"))):
        raise ValueError("The approved Hermes profile or issuer changed. Restore the original setup.")
    if state["phase"] in ("denied", "expired"):
        retire_staged(root, state)
        if retry:
            state = new_request(root)
    descriptor = root / "setup.json"
    public = public_descriptor(state)
    if not descriptor.exists() or read(descriptor) != public:
        write(descriptor, public)
    return state


def launch_url(root, state, public_url):
    # An operator may deliver an invitation after the dashboard was opened. Read it
    # only on its authenticated launch action; no secret is put in the polling API.
    try:
        fd = os.open(root / "host-invitation.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return public_url
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1 or info.st_size > 4096):
            raise ValueError("Invalid private invitation.")
        raw = file.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid private invitation.")
    pairs = json.loads(raw.decode("utf-8"), object_pairs_hook=tuple)
    if not isinstance(pairs, tuple) or len(pairs) != 4:
        raise ValueError("Invalid private invitation.")
    data = dict(pairs)
    if (set(data) != {"issuer", "host", "request", "invitation"}
            or any(data[k] != state[k] for k in ("issuer", "host", "request"))):
        raise ValueError("Invalid private invitation.")
    invitation = data["invitation"]
    prefix = state["issuer"] + "/pair/invite/approve#"
    if (not isinstance(invitation, str) or not invitation.startswith(prefix)
            or not RANDOM.fullmatch(invitation[len(prefix):])):
        raise ValueError("Invalid private invitation.")
    return invitation


def post(state, action):
    uri = urlsplit(state["issuer"])
    conn = (http.client.HTTPSConnection if uri.scheme == "https" else http.client.HTTPConnection)(
        uri.hostname, uri.port, timeout=4)
    try:
        fields = {k: state[k] for k in ("host", "request", "verifier")}
        conn.request("POST", "/pair/native/" + action, json.dumps(fields), {"Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read(8193)
        if len(raw) > 8192:
            raise ValueError("The Brain issuer returned an invalid response.")
        retry = response.getheader("Retry-After", "")
        delay = int(retry) if retry in {"2", "5", "10", "15", "30"} else 5
        data = json.loads(raw) if response.status == 200 and action == "token" else None
        return response.status, data, delay
    finally:
        conn.close()


def accept(root, data):
    settings = data.get("connection") if isinstance(data, dict) and data.get("host") == HOST else None
    authority = data.get("authority") if isinstance(data, dict) else None
    if (not isinstance(settings, dict) or set(settings) != set(brain.Settings.NAMES)
            or not all(isinstance(v, str) for v in settings.values())
            or not re.fullmatch(r"ba_[A-Za-z0-9_-]{43}", settings["BRAIN_API_KEY"])
            or not isinstance(authority, str) or not re.fullmatch(r"[a-f0-9]{64}", authority)):
        raise ValueError("The issuer returned an invalid Brain connection.")
    client = brain.Settings.load(settings)
    connection = root / (hashlib.sha256(client.key.encode()).hexdigest() + ".json")
    binding = {**brain.agent_binding(client), "approval_authority": authority, "connection_file": str(connection)}
    path = root / "brain-binding.json"
    for existing in (path, root.parent / "plugins/brain/brain-binding.json"):
        if existing.exists() and read(existing) != binding:
            raise ValueError("This profile already has a different Brain connection.")
    client.brief("Brain agent connection check")
    write(connection, settings)
    write(path, binding)
    (root / "access-refused").unlink(missing_ok=True)
    return binding


def owns_binding(root, state):
    path = root / "brain-binding.json"
    expected = state.get("binding")
    return (isinstance(expected, dict) and not path.is_symlink() and path.is_file()
            and read(path) == expected)


def retire_staged(root, state):
    # The issuer explicitly rejected this request. Never change an operator's replacement
    # provider, binding, or credential. This cleanup is safe to repeat after a crash.
    if not owns_binding(root, state):
        return
    expected = state["binding"]
    key_hash = expected.get("key_sha256", "")
    credential = root / (key_hash + ".json")
    if (not re.fullmatch(r"[a-f0-9]{64}", key_hash) or str(credential) != expected.get("connection_file")
            or credential.is_symlink()):
        return
    if credential.exists():
        try:
            staged = brain.agent_binding(brain.connection_settings(credential, {}))["key_sha256"] == key_hash
        except brain.BrainError:
            staged = False
        if staged:
            credential.unlink()
    provider = root.parent / "plugins/brain"
    if ("previous_provider" in state and state["previous_provider"] != "brain"
            and (provider / "brain-native-provider").is_file() and not (provider / "brain-binding.json").exists()
            and active_provider() == "brain"):
        save_config({"memory": {"provider": state["previous_provider"]}}, merge_existing=True)
    (root / "brain-binding.json").unlink()


# The sha256 of every file each earlier release wrote to plugins/brain. The tests derive
# these from the published bundles. Surviving files must all match one release.
EARLIER_PROVIDERS = {
    "0.3.0": {"__init__.py": "89787dd38ade887c015cd47d34881706f98ce00e49b0b50d8d4f46c1a7687dd7",
              "brain.py": "78a24f0a0389a8fad829bf6fa0385875ad4498db3dc31253771bb5a157935b0f",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "31701a1717abe4e5f8c8de3d32b44078846044506c33959bab36bd4af6436283"},
    "0.3.1": {"__init__.py": "89787dd38ade887c015cd47d34881706f98ce00e49b0b50d8d4f46c1a7687dd7",
              "brain.py": "6099267d36a6f8d750caa7eadaa4eab1588b7a37a76f963746a590b456e9e64e",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "41c6279ecdcc62ce081c332afe7320684ed287a0ee56990b6bf8c3ca3d20dea7"},
    "0.3.2": {"__init__.py": "89787dd38ade887c015cd47d34881706f98ce00e49b0b50d8d4f46c1a7687dd7",
              "brain.py": "6099267d36a6f8d750caa7eadaa4eab1588b7a37a76f963746a590b456e9e64e",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "c5e4b2bbe6d2ecd128c1c8d632e92121b0815615e9621595ccaad557ec2a2b86"},
    "0.3.3": {"__init__.py": "52ed2597ee4f017f75cc22edb449c4cb6ce50d6cabea3fc38175001640ae5c6b",
              "brain.py": "583f404e50a65da11beb862a5a80cce09ac8a52c842b2fb05dcb99486175b2f4",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "9bc3c15c8e38de448a7830e841e82549cb6a4751a474c441b71d63306ab972bd"},
    "0.3.4": {"__init__.py": "52ed2597ee4f017f75cc22edb449c4cb6ce50d6cabea3fc38175001640ae5c6b",
              "brain.py": "82c03679f864cca014b96c9e0f5004b765da5d7ef874661fd0e3885bbaa1ca78",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "044e7602b2b8100aaae2b9fb7da3d669f195fbe193dd9bf854d2db3487c5198f"},
    "0.3.5": {"__init__.py": "52ed2597ee4f017f75cc22edb449c4cb6ce50d6cabea3fc38175001640ae5c6b",
              "brain.py": "6fd4af0629a9788c51c2f16eb5fc670f537582dcb001784b697aa5f5bec204ea",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "b10494c5f57ad04530a6bb81e95a23728fdd35aaf96e1aa99dc1f739f0459e32"},
    "0.3.6": {"__init__.py": "bcda1b5bd1d72a09b77623ed1b4e43292059cd032c9c8a2ce017755264c6c9a2",
              "brain.py": "ceccbfb5ead19e592f7b0347b4b2ea5a48fb3bdc2c585056b9a10092dcdecbf6",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "d71529aa1ccfaa3e74e1b4ba3c604b336097a5e785bf97d1273e072ed40fab35"},
    "0.3.7": {"__init__.py": "59268e540ff698b1b517916bc869c4640c9073964fe5100632f11719b9f126c8",
              "brain.py": "ceccbfb5ead19e592f7b0347b4b2ea5a48fb3bdc2c585056b9a10092dcdecbf6",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "7f052302b403217d9ed9cb4ff4207549179fc3679252a5edc3d64170e9f5570a"},
    "0.3.8": {"__init__.py": "7a258d172d49353e1200caca79fd47251bf658f6c10d2f9262ed3ab1de00c800",
              "brain.py": "ceccbfb5ead19e592f7b0347b4b2ea5a48fb3bdc2c585056b9a10092dcdecbf6",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "36be5bf1815cd57dc8bdbee4d7c5db1b61700952c8e94f3ed64e9fed4e1b56b6"},
    "0.3.9": {"__init__.py": "417a0ec7fe449528f2692b759ef9d30263fdb8f0bf55437ee57f4873a684106b",
              "brain.py": "a6e26fb65a14faaa03aa1c65deff2670f5f8851ee6caa6b6062909fbbfad61c4",
              "brain-native-provider": "4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865",
              "plugin.yaml": "58eff78f306ea0c7134b9baa3fa651d9a44d64490d52f5052eb0476a07925ad8"},
}
BYTECODE = re.compile(r"(__init__|brain)\.[A-Za-z0-9_.-]+\.pyc")


def replaceable_provider(directory, files):
    """Allow missing files, never edits, mixed releases or unrelated files."""
    if directory.is_symlink() or not directory.is_dir():
        return False
    found = {}
    for entry in directory.iterdir():
        if entry.name == "__pycache__" and not entry.is_symlink() and entry.is_dir():
            # Bytecode Python wrote when Hermes loaded that provider. Nothing else may sit there.
            if any(p.is_symlink() or not p.is_file() or not BYTECODE.fullmatch(p.name) for p in entry.iterdir()):
                return False
            continue
        if entry.name not in files or entry.is_symlink() or not entry.is_file():
            return False
        found[entry.name] = hashlib.sha256(entry.read_bytes()).hexdigest()
    current = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    return any(found.items() <= release.items() for release in (current, *EARLIER_PROVIDERS.values()))


def publish_provider(root):
    # The normal plugin manager enables this dashboard plugin before personal consent.
    # Only an approved profile receives the separately selected Hermes memory backend.
    directory = root.parent / "plugins/brain"
    files = {"__init__.py": (PLUGIN / "provider/__init__.py").read_bytes(),
             "brain.py": (PLUGIN / "runtime.py").read_bytes(), "brain-native-provider": b"1\n",
             "plugin.yaml": b"name: brain\nversion: 0.3.10\nkind: backend\n"}
    if directory.exists() or directory.is_symlink():
        if not (directory.is_symlink() or not directory.is_dir()
                or any((directory / k).is_symlink() or not (directory / k).is_file()
                       or (directory / k).read_bytes() != v for k, v in files.items())):
            return
        # Never overwrite a provider Brain did not write, or one someone edited.
        if not replaceable_provider(directory, files):
            raise ValueError("This Hermes profile has a different Brain provider.")
    with tempfile.TemporaryDirectory(dir=directory.parent) as stage:
        payload = Path(stage) / "provider"
        payload.mkdir(mode=0o700)
        for name, value in files.items():
            (payload / name).write_bytes(value)
        if not directory.exists() and not directory.is_symlink():
            payload.rename(directory)
            return
        # Recheck the previous files after the move, before replacing them.
        previous = Path(stage) / "previous"
        directory.rename(previous)
        try:
            if not replaceable_provider(previous, files):
                raise ValueError("This Hermes profile has a different Brain provider.")
            payload.rename(directory)
        except BaseException:
            previous.rename(directory)
            raise


def refresh_provider(root):
    """Restore a missing or incomplete provider and upgrade earlier releases.

    The binding, credential, selected provider and consent stay exactly as they were.
    Anything else in plugins/brain is left alone, and a failure keeps the earlier provider.
    """
    try:
        publish_provider(root)
    except (OSError, ValueError):
        pass


def provider_available(root):
    # Resolve the same profile backend the next real chat will load. Inspecting an
    # inactive provider with register_skills=False does not select it or start a session.
    try:
        from plugins.memory import find_provider_dir, load_memory_provider
    except ImportError:
        return False
    expected = root.parent / "plugins/brain"
    resolved = find_provider_dir("brain")
    if resolved is None or Path(resolved).resolve() != expected:
        return False
    provider = load_memory_provider("brain", register_skills=False)
    return (provider is not None and getattr(provider, "directory", None) == expected
            and provider.binding_path() == root / "brain-binding.json" and provider.is_available())


def active_provider():
    config = load_config_readonly()
    if config["plugins"]["isolation"] != "in_process":
        raise ValueError("Brain needs a personal Hermes profile with in-process plugins.")
    return (config["memory"].get("provider") or "").lower()


def setup(*, poll=False, retry=False, launch=False):
    root = target()
    with locked(root):
        active = active_provider()
        pending = root / "pending.json"
        bound = (root / "brain-binding.json").is_file() or (root.parent / "plugins/brain/brain-binding.json").is_file()
        if bound and not pending.is_file():
            refresh_provider(root)
            if active != "brain":
                return {"status": "disabled"}
            # The provider leaves this empty file when Brain answered its last save or read with 401.
            return {"status": "refused" if (root / "access-refused").is_file() else "connected"}
        if active not in ("", "brain", "default", "builtin", "built-in", "none"):
            return {"status": "other_provider"}
        state = request_state(root, retry)
        phase = state["phase"]
        if poll and phase in ("waiting", "received", "selected") and time.time() >= state["next"]:
            if phase == "waiting":
                # Bound retries across frontend requests and independent Hermes processes, even on transport failure.
                state["next"] = time.time() + 10
                write(pending, state)
                status, data, delay = post(state, "token")
                if status == 200:
                    state["binding"] = accept(root, data)
                    state["phase"] = "received"
                elif status in (403, 410):
                    state["phase"] = "denied" if status == 403 else "expired"
                elif status != 202:
                    raise ValueError("The Brain issuer is unavailable. Keep the dashboard open to retry.")
                state["next"] = time.time() + delay
                write(pending, state)
            if state["phase"] == "received":
                current = active_provider()
                if current not in ("", "brain", "default", "builtin", "built-in", "none"):
                    return {"status": "other_provider"}
                publish_provider(root)
            if state["phase"] in ("received", "selected") and not provider_available(root):
                # A parked, incompatible, or shadowed provider must never receive an ACK.
                if (state["phase"] == "selected" and owns_binding(root, state)
                        and state.get("previous_provider") not in (None, "brain") and active_provider() == "brain"):
                    save_config({"memory": {"provider": state["previous_provider"]}}, merge_existing=True)
                state.update(phase="received", next=time.time() + 30, error="provider_unavailable")
                write(pending, state)
                return {"status": "provider_unavailable"}
            if state["phase"] == "received":
                state.pop("error", None)
                if "previous_provider" not in state:
                    state["previous_provider"] = current
                    write(pending, state)
                if current != "brain":
                    save_config({"memory": {"provider": "brain"}}, merge_existing=True)
                if active_provider() != "brain":
                    raise ValueError("Hermes could not select the Brain memory provider.")
                state["phase"] = "selected"
                write(pending, state)
            if state["phase"] == "selected":
                if active_provider() != "brain":
                    return {"status": "disabled"}
                if not owns_binding(root, state):
                    return {"status": "changed"}
                # Verify the credential was not removed or replaced between selection and ACK.
                brain.agent_settings(root / "brain-binding.json", env={})
                status, _, delay = post(state, "ready")
                if status == 204:
                    (root / "setup.json").unlink(missing_ok=True)
                    pending.unlink()
                    return {"status": "connected"}
                if status in (403, 410):
                    state["phase"] = "denied" if status == 403 else "expired"
                    write(pending, state)
                    retire_staged(root, state)
                    return {"status": state["phase"]}
                state["next"] = time.time() + delay
                write(pending, state)
        if state["phase"] == "waiting":
            url = state["issuer"] + "/pair/native?" + urlencode({k: state[k] for k in ("host", "request", "challenge")})
            if launch:
                try:
                    url = launch_url(root, state, url)
                except (OSError, ValueError, RecursionError):
                    return {"status": "invalid_invitation"}
            return {"status": "waiting", "url": url}
        return {"status": state.get("error", state["phase"])}


def start():
    """Arm enrollment when Hermes starts the enabled plugin, even before any dashboard tab opens."""
    global _WORKER
    with _START_LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            return
        try:
            root = target()
            plugin = load_config_readonly()["plugins"]
            if "brain-memory" not in plugin.get("enabled", []) or "brain-memory" in plugin.get("disabled", []):
                return
            if setup()["status"] not in ("waiting", "received", "selected", "provider_unavailable"):
                return
        except (ValueError, OSError, brain.BrainError):
            return
        _WORKER = Thread(target=copy_context().run, args=(_poll, root), daemon=True,
                         name="brain-memory-enrollment")
        _WORKER.start()


def _poll(root):
    started = time.monotonic()
    while True:
        try:
            config = load_config_readonly()["plugins"]
            if "brain-memory" not in config.get("enabled", []) or "brain-memory" in config.get("disabled", []):
                return
            result = setup(poll=True)
            if result["status"] not in ("waiting", "received", "selected", "provider_unavailable"):
                return
            delay = max(2, min(30, read(root / "pending.json")["next"] - time.time()))
            if delay >= 9 and time.monotonic() - started >= 900:
                delay = 60  # An idle machine may receive a newly issued invitation later.
        except (OSError, ValueError, http.client.HTTPException, brain.BrainError):
            delay = 10
        time.sleep(delay)
