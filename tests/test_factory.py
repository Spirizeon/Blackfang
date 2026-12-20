import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from factory import backend_c, bundle, recipe as recipe_mod, trace as trace_mod, verify  # noqa: E402
from factory.ops import OPS, catalog_footprint  # noqa: E402


def base_recipe(port=4444, **over):
    data = {
        "name": "t",
        "backend": "c",
        "target": {"arch": "x86_64", "os": "linux", "libc": "none"},
        "payload": {"host": "127.0.0.1", "port": port, "beacon": "BEACON\n", "recv_bytes": 64},
        "ops": ["connect", "send", "recv", "exit"],
        "constraints": {
            "allowed_syscalls": ["socket", "connect", "sendto", "recvfrom", "exit_group"],
            "max_size": 65536,
        },
    }
    data.update(over)
    return data


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "factory", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class Listener:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.listen(1)
        self.received = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            self.sock.settimeout(10)
            c, _ = self.sock.accept()
            c.settimeout(2)
            self.received = c.recv(4096)
            c.sendall(b"OK\n")
            c.close()
        except OSError:
            pass
        finally:
            self.sock.close()

    def join(self, timeout=5):
        self.thread.join(timeout)


class TestCatalog(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(
            catalog_footprint(["connect", "send", "recv", "exit"]),
            ["socket", "connect", "sendto", "recvfrom", "exit_group"],
        )
        self.assertIn("sleep", OPS)


class TestRecipe(unittest.TestCase):
    def test_valid(self):
        r = recipe_mod.from_dict(base_recipe())
        self.assertEqual(r.name, "t")
        self.assertEqual(r.beacon, b"BEACON\n")

    def test_unknown_op(self):
        with self.assertRaises(recipe_mod.RecipeError) as cm:
            recipe_mod.from_dict(base_recipe(ops=["connect", "exec"]))
        self.assertTrue(any("unknown op" in e for e in cm.exception.errors))

    def test_wrong_arch(self):
        with self.assertRaises(recipe_mod.RecipeError):
            recipe_mod.from_dict(base_recipe(target={"arch": "aarch64", "os": "linux", "libc": "none"}))

    def test_bad_port(self):
        with self.assertRaises(recipe_mod.RecipeError):
            recipe_mod.from_dict(base_recipe(payload={"host": "127.0.0.1", "port": 0}))

    def test_bad_ip(self):
        with self.assertRaises(recipe_mod.RecipeError):
            recipe_mod.from_dict(base_recipe(payload={"host": "not-an-ip", "port": 4444}))


class TestBackendC(unittest.TestCase):
    def test_render_has_syscalls(self):
        src = backend_c.render(recipe_mod.from_dict(base_recipe()))
        for nr in ("sc3(41", "sc3(42", "sc6(44", "sc6(45", "mov $231"):
            self.assertIn(nr, src)

    def test_send_without_connect(self):
        data = base_recipe(ops=["send", "exit"])
        data["payload"].pop("host", None)
        data["payload"].pop("port", None)
        r = recipe_mod.from_dict(data)
        with self.assertRaises(backend_c.BuildError):
            backend_c.render(r)


@unittest.skipUnless(shutil.which("gcc"), "gcc required")
class TestBuild(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="factory-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write_recipe(self, data, name="t.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data))
        return p

    def test_build_static_and_manifest(self):
        rp = self.write_recipe(base_recipe())
        out = self.tmp / "out"
        proc = run_cli("build", str(rp), "-o", str(out))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        b = out / "t"
        for f in ("payload.elf", "payload.bin", "theorem.txt", "syscalls.txt",
                  "trace.json", "manifest.json", "recipe.json"):
            self.assertTrue((b / f).exists(), f)
        m = json.loads((b / "manifest.json").read_text())
        self.assertTrue(m["status"]["verdict"]["ok"])
        self.assertFalse(m["status"]["proved"])
        self.assertEqual(m["blob"]["file"], "payload.bin")
        self.assertIn("payload.elf", m["files"])
        self.assertEqual(proc.returncode, 0)
        # re-verify the finished bundle (now includes manifest hash checks)
        self.assertEqual(run_cli("verify", str(b)).returncode, 0)

    def test_static_trace_matches_catalog(self):
        rp = self.write_recipe(base_recipe())
        out = self.tmp / "out"
        proc = run_cli("build", str(rp), "-o", str(out))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        t = json.loads((out / "t" / "trace.json").read_text())
        self.assertEqual(set(t["static"]["set"]), set(catalog_footprint(["connect", "send", "recv", "exit"])))
        self.assertTrue(t["static_check"]["match"])

    def test_policy_gate_exit_3(self):
        data = base_recipe()
        data["constraints"]["allowed_syscalls"] = ["socket", "connect", "exit_group"]
        rp = self.write_recipe(data)
        proc = run_cli("build", str(rp), "-o", str(self.tmp / "out"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("syscall-not-allowed", proc.stdout)

    def test_tampered_bundle_exit_3(self):
        rp = self.write_recipe(base_recipe())
        out = self.tmp / "out"
        self.assertEqual(run_cli("build", str(rp), "-o", str(out)).returncode, 0)
        b = out / "t"
        with (b / "payload.elf").open("ab") as fh:
            fh.write(b"\x00")
        proc = run_cli("verify", str(b))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("bundle-tampered", proc.stdout)

    def test_trace_mismatch_exit_2(self):
        # No listener: connect fails, so sendto/recvfrom never happen.
        rp = self.write_recipe(base_recipe(port=1))
        proc = run_cli("build", str(rp), "-o", str(self.tmp / "out"), "--dynamic")
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("missing-syscalls", proc.stdout)

    @unittest.skipUnless(shutil.which("strace"), "strace required")
    def test_dynamic_trace_matches(self):
        ln = Listener()
        rp = self.write_recipe(base_recipe(port=ln.port))
        proc = run_cli("build", str(rp), "-o", str(self.tmp / "out"), "--dynamic")
        ln.join()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        t = json.loads((self.tmp / "out" / "t" / "trace.json").read_text())
        self.assertTrue(t["diff"]["match"])
        self.assertTrue(t["diff"]["order_match"])
        self.assertEqual(ln.received, b"BEACON\n")


class TestGates(unittest.TestCase):
    def test_rattle_without_verdict_fails_proof(self):
        r = recipe_mod.from_dict(base_recipe(backend="rattle"))
        tmp = Path(tempfile.mkdtemp(prefix="factory-gate-"))
        (tmp / "payload.elf").write_bytes(b"\x7fELF")
        v = verify.check(r, tmp)
        self.assertEqual(v.exit_code, 1)
        self.assertTrue(any(i.code == "no-verdict" for i in v.issues))
        shutil.rmtree(tmp, True)

    def test_rattle_open_goals_fails_proof(self):
        r = recipe_mod.from_dict(base_recipe(backend="rattle"))
        tmp = Path(tempfile.mkdtemp(prefix="factory-gate-"))
        (tmp / "payload.elf").write_bytes(b"\x7fELF")
        v = verify.check(r, tmp, status={"proved": True, "open_goals": 2})
        self.assertEqual(v.exit_code, 1)
        self.assertTrue(any(i.code == "open-goals" for i in v.issues))
        shutil.rmtree(tmp, True)

    def test_rattle_bad_axiom_fails_policy(self):
        r = recipe_mod.from_dict(base_recipe(backend="rattle"))
        tmp = Path(tempfile.mkdtemp(prefix="factory-gate-"))
        (tmp / "payload.elf").write_bytes(b"\x7fELF")
        v = verify.check(
            r, tmp, status={"proved": True, "open_goals": 0}, axioms=["evil_axiom"]
        )
        self.assertEqual(v.exit_code, 3)
        self.assertTrue(any(i.code == "axiom-not-allowed" for i in v.issues))
        shutil.rmtree(tmp, True)


class TestAdapters(unittest.TestCase):
    def test_mcp_tools_list(self):
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "mcp" / "server.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            ]
            out, _ = proc.communicate("\n".join(json.dumps(r) for r in reqs) + "\n", timeout=15)
        finally:
            proc.kill()
        lines = [json.loads(l) for l in out.strip().splitlines()]
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "blackfang")
        names = {t["name"] for t in lines[1]["result"]["tools"]}
        self.assertIn("factory_build", names)
        self.assertIn("factory_verify", names)

    @unittest.skipUnless(shutil.which("gcc"), "gcc required")
    def test_sdk_build(self):
        from sdk.python.factory_sdk import Factory

        tmp = Path(tempfile.mkdtemp(prefix="factory-sdk-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        rp = tmp / "t.json"
        rp.write_text(json.dumps(base_recipe()))
        res = Factory(ROOT).build(rp, out=tmp / "out")
        self.assertTrue(res.ok, res.stdout + res.stderr)
        self.assertEqual(res.manifest()["name"], "t")
        self.assertTrue(res.trace()["diff"] is None)  # static build, no observed


if __name__ == "__main__":
    unittest.main()
