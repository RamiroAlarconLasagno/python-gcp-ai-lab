# scripts/check_git_email.py
"""Hook de pre-commit: falla si el autor o el committer no usan un correo noreply de GitHub.

Lee la identidad efectiva con `git var`: la config de git y las variables de entorno
GIT_AUTHOR_* / GIT_COMMITTER_*. No imprime el correo, solo de qué identidad se trata.
"""

import subprocess
import sys

NOREPLY_SUFFIX = "@users.noreply.github.com"


def email_of(ident: str) -> str:
    """Correo de una identidad de git var: 'Nombre <correo> 1700000000 -0300'."""
    start, end = ident.find("<"), ident.find(">")
    return ident[start + 1 : end] if 0 <= start < end else ""


def main() -> int:
    failed = []
    for variable in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        ident = subprocess.run(["git", "var", variable], capture_output=True, text=True, check=True).stdout
        if not email_of(ident).endswith(NOREPLY_SUFFIX):
            failed.append(variable)
    if failed:
        print(f"Correo no permitido en {', '.join(failed)}: debe terminar en {NOREPLY_SUFFIX}.")
        print("Configuralo con: git config user.email \"<ID>+<usuario>" + NOREPLY_SUFFIX + "\"")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
