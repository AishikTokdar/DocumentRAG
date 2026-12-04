"""Keep standalone upload requirements in sync with the canonical API profile."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def profiles() -> dict[str, str]:
    api = (ROOT / "backend/requirements-api.txt").read_text(encoding="utf-8").strip() + "\n"
    space = re.sub(r"(?m)^pydantic[<>=!~][^\n]*$", "pydantic==2.12.5", api)
    space = re.sub(r"(?m)^torch[<>=!~][^\n]*$", "torch==2.13.0", space)
    # The hosted Gradio SDK installs Gradio and spaces itself.
    local_gradio = space + "gradio[oauth,mcp]==6.33.0\nspaces==0.53.0\n"
    space += "pillow==13.0.0\n"
    local_gradio += "pillow==13.0.0\n"
    api_names = {re.split(r"[<>=!~\[\s]", line, maxsplit=1)[0] for line in api.splitlines()}
    dev_tools = []
    for line in (ROOT / "backend/requirements-dev.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "-")) and re.split(r"[<>=!~\[\s]", line, maxsplit=1)[0] not in api_names:
            dev_tools.append(line)
    return {
        "requirements.txt": api,
        "backend/requirements.txt": space,
        "backend/requirements-gradio.txt": local_gradio,
        "backend/requirements-dev.txt": api + "\n".join(dev_tools) + "\n",
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, expected in profiles().items():
        path = ROOT / name
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                raise SystemExit(f"Deployment requirements out of sync: {name}")
        else:
            path.write_text(expected, encoding="utf-8")
