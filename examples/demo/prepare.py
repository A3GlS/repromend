"""Copia a demo para uma pasta nova e cria o repositório git com o bug já commitado.

Uso: python examples/demo/prepare.py <pasta-destino>

O ReproMend clona o repositório no commit do incidente, então a demo precisa ser um
repositório git próprio (e não uma pasta dentro do repositório do ReproMend).
"""

import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
SKIP = {
    "prepare.py",
    "manual-answers",
    "README.md",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".repromend",
}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    target = Path(sys.argv[1]).resolve()
    if target.exists() and any(target.iterdir()):
        print(f"{target} já existe e não está vazia.")
        return 1

    shutil.copytree(SOURCE, target, ignore=lambda _dir, names: [n for n in names if n in SKIP])

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(target), *args], check=True)

    git("init", "--quiet", "--initial-branch=main")
    git("add", "-A")
    git(
        "-c",
        "user.name=ReproMend demo",
        "-c",
        "user.email=demo@example.invalid",
        "commit",
        "--quiet",
        "-m",
        "Demo do ReproMend (com bug proposital)",
    )
    print(f"Demo pronta em {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
