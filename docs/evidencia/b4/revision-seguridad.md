<!-- docs/evidencia/b4/revision-seguridad.md -->
# Revisión de seguridad del repositorio (2026-12-01)

El repositorio en GitHub ya es **público**. Esta revisión busca qué datos quedaron expuestos y limpia los archivos actuales. El historial **no se reescribe**: eso sería destructivo y no borra copias ya clonadas o cacheadas.

## Qué se revisó y cómo

| Qué | Comando | Resultado |
|---|---|---|
| Secretos en **todo el historial** (41 commits, ramas `develop`, `main` y `origin/develop`) | `gitleaks git --log-opts="--all" --redact -v .` (gitleaks 8.30.1, el binario que compila el hook de pre-commit) | `no leaks found` |
| ¿Entraron alguna vez `privado/`, `.env`, `*.tfstate*` o `*.tfvars` en un commit? | `git log --all --pretty=format: --name-only`: las 143 rutas que existieron en algún commit, filtradas por esos patrones y por `.pem`, `.key`, `credentials` y JSON de service account | Solo aparece `.env.example`: una plantilla sin secretos, con el ID del proyecto, la location, los modelos y la URL de la base local de compose. |
| ¿Siguen ignorados? | `git check-ignore -v` | `privado/`, `.env`, `*.tfstate` y `*.tfvars` están cubiertos por `.gitignore`. `.dockerignore` además excluye `docs/`, `evaluation/`, `tests/`, `.env`, `privado/` y el estado de Terraform de la imagen. |
| Tokens (incluido el token de identidad del incidente del 2026-11-29), número de proyecto, IDs de facturación, claves privadas | Búsqueda con expresiones regulares en `docs/` (árbol actual), en las líneas de contenido de **todos los diffs** del historial y en los mensajes de commit: JWT `eyJ…`, `ya29.`, `AIza…`, `PRIVATE KEY`, `client_secret`, el número de proyecto y el formato de ID de facturación | Sin coincidencias. El token del incidente solo se mostró en la terminal de Claude: no entró en ningún archivo ni commit. |
| Correos y datos personales | La misma búsqueda, con correos y rutas locales del equipo | Ver la tabla siguiente. |

## Hallazgos

| Hallazgo | Dónde | Acción |
|---|---|---|
| Correo personal del autor | `pyproject.toml` (`authors`, lo agrega `uv init`) | Se quitó; queda solo el nombre. |
| Correo personal del autor | Metadatos de autor y committer de los 41 commits; versiones viejas de `pyproject.toml` | No se reescribe el historial. Para los commits futuros, ver "Dejar de exponer el correo". |
| Ruta local con el usuario de Windows | `docs/etapas/0.2.md` | Se reemplazó por `%LOCALAPPDATA%\…`. En el historial sigue la versión vieja. |

**Lo que es público a propósito, y no es secreto:**
- El ID del proyecto (`python-gcp-ai-lab`), la URL del servicio de Cloud Run y los nombres del bucket y de la instancia de Cloud SQL.
- El servicio es privado y sin token responde 403 (ver `b3/cloud-run-b3.md`). Cloud SQL tiene IP pública sin redes autorizadas y con `ssl_mode = ENCRYPTED_ONLY`: solo se llega con el conector de Cloud SQL, que valida IAM. Los buckets tienen `public_access_prevention = "enforced"` (`infra/sql.tf`, `infra/eval.tf`).
- Saber esos nombres no da acceso: el acceso lo controla IAM.

## Dejar de exponer el correo (lo hace Ramiro)

1. **Usar el correo noreply de GitHub en este repo.** El correo noreply aparece en GitHub, en Settings → Emails, con la forma `<ID>+<usuario>@users.noreply.github.com`. Comando:

   ```
   git config user.email "<ID>+<usuario>@users.noreply.github.com"
   ```

   Sin `--global` se aplica solo a este repo; con `--global`, a todos.
2. **En GitHub, Settings → Emails:** activar "Keep my email addresses private" y "Block command line pushes that expose my email". Con el segundo, un push con commits que llevan el correo personal se rechaza.
   - **Ojo:** los commits locales que todavía no subiste (hasta `HEAD`) ya llevan el correo personal, y ese bloqueo los rechazaría. Opciones:
     - activar el bloqueo después de subirlos;
     - o reescribir el autor solo de esos commits no publicados (`git rebase -r origin/develop --exec "git commit --amend --no-edit --reset-author"`). Esto no toca lo ya publicado, pero sí reescribe commits locales: es decisión tuya.
