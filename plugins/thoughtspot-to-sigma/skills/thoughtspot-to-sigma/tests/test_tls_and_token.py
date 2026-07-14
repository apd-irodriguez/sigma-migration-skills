#!/usr/bin/env python3
"""Regression tests for verified TLS and shell-safe token minting."""
import importlib.util
import json
import os
import shlex
import ssl
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
TOKEN_SCRIPT = os.path.join(SCRIPTS, "get-ts-token.sh")

spec = importlib.util.spec_from_file_location(
    "tls_context", os.path.join(SCRIPTS, "tls_context.py"))
tls_context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tls_context)


def fake_curl(directory):
    path = os.path.join(directory, "curl")
    with open(path, "w", encoding="utf-8") as f:
        f.write("""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["CURL_ARGS"], "w", encoding="utf-8") as out:
    json.dump({"args": sys.argv[1:], "stdin": sys.stdin.read()}, out)
print(os.environ.get("FAKE_BODY") or json.dumps({"token": os.environ["FAKE_TOKEN"]}))
""")
    os.chmod(path, 0o755)
    return path


def main():
    os.environ.pop("TS_INSECURE_TLS", None)
    verified = tls_context.context("TS_INSECURE_TLS", "ThoughtSpot")
    assert verified.verify_mode == ssl.CERT_REQUIRED
    assert verified.check_hostname

    os.environ["TS_INSECURE_TLS"] = "1"
    insecure = tls_context.context("TS_INSECURE_TLS", "ThoughtSpot")
    assert insecure.verify_mode == ssl.CERT_NONE
    assert not insecure.check_hostname
    os.environ.pop("TS_INSECURE_TLS")

    with tempfile.TemporaryDirectory() as temp:
        fake_curl(temp)
        args_file = os.path.join(temp, "curl-args.json")
        marker = os.path.join(temp, "command-ran")
        token = f"$(touch {marker}); token value"
        env = {
            **os.environ,
            "PATH": temp + os.pathsep + os.environ["PATH"],
            "CURL_ARGS": args_file,
            "FAKE_TOKEN": token,
            "TS_HOST": "https://example.thoughtspot.cloud",
            "TS_USERNAME": 'service"user@example.com',
            "TS_SECRET_KEY": 'secret"with\\characters',
        }
        result = subprocess.run(
            [TOKEN_SCRIPT], env=env, text=True, capture_output=True, check=True)
        with open(args_file, encoding="utf-8") as f:
            request = json.load(f)
        assert "-k" not in request["args"]
        assert request["args"][request["args"].index("--data-binary") + 1] == "@-"
        payload = json.loads(request["stdin"])
        assert payload["username"] == env["TS_USERNAME"]
        assert payload["secret_key"] == env["TS_SECRET_KEY"]

        evaluated = subprocess.run(
            ["bash", "-c", f'eval {shlex.quote(result.stdout)}; printf %s \"$TS_TOKEN\"'],
            text=True, capture_output=True, check=True)
        assert evaluated.stdout == token
        assert not os.path.exists(marker)

        env["TS_INSECURE_TLS"] = "1"
        subprocess.run([TOKEN_SCRIPT], env=env, text=True,
                       capture_output=True, check=True)
        with open(args_file, encoding="utf-8") as f:
            assert "-k" in json.load(f)["args"]

        env.pop("TS_INSECURE_TLS")
        env["FAKE_BODY"] = '{"error":"sensitive response details"}'
        failed = subprocess.run(
            [TOKEN_SCRIPT], env=env, text=True, capture_output=True)
        assert failed.returncode != 0
        assert "sensitive response details" not in failed.stderr

    print("ALL PASS")


if __name__ == "__main__":
    main()
