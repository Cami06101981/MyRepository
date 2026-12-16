# Databricks notebook source
# MAGIC %md
# MAGIC # Skills Hub · 04 Publicar o catálogo aprovado no Git
# MAGIC
# MAGIC Versiona no Git o resultado da curadoria. O notebook 02 monta `<hub_root>/published/`; este notebook:
# MAGIC 1. clona a branch do catálogo (`catalogo`) do repositório configurado, ou cria a branch na primeira vez;
# MAGIC 2. substitui o conteúdo pelo que está em `published/` e gera um `CATALOGO.md` com hash, aprovador e commit de origem de cada skill;
# MAGIC 3. faz commit e push **só se houver mudança**;
# MAGIC 4. atualiza o Git folder `<hub_root>/published-git` (cria na primeira vez) e aplica as ACLs da audiência.
# MAGIC
# MAGIC O token de escrita vem de um **secret scope** (nunca do código). Sem o secret, o notebook registra o evento e não falha.
# MAGIC A API de Git folders do Databricks só faz checkout e pull; por isso o push é feito com `git` neste notebook.

# COMMAND ----------

dbutils.widgets.text("catalog", "serverless_stable_u5adyq_catalog")
dbutils.widgets.text("schema", "skills_hub")
dbutils.widgets.text("hub_root", "/Workspace/skills-hub")
dbutils.widgets.text("catalogo_git_url", "https://github.com/Cami06101981/MyRepository")
dbutils.widgets.text("catalogo_branch", "catalogo")
dbutils.widgets.text("secret_scope", "skills-hub")
dbutils.widgets.text("secret_key", "git-token")
dbutils.widgets.text("grupo_leitura", "skills-governanca")
dbutils.widgets.text("grupo_curadores", "skills-curadores")
CAT, SCH, ROOT = (dbutils.widgets.get(k) for k in ("catalog", "schema", "hub_root"))
GIT_URL, BRANCH = dbutils.widgets.get("catalogo_git_url").rstrip("/"), dbutils.widgets.get("catalogo_branch")
SCOPE, KEY = dbutils.widgets.get("secret_scope"), dbutils.widgets.get("secret_key")
G_READ, G_CUR = dbutils.widgets.get("grupo_leitura"), dbutils.widgets.get("grupo_curadores")
FQ = f"`{CAT}`.`{SCH}`"

import os, shutil, subprocess, tempfile
from datetime import datetime, timezone
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
ME = w.current_user.me().user_name
NOW = datetime.now(timezone.utc)
PUB = os.path.join(ROOT, "published")
GIT_FOLDER = os.path.join(ROOT, "published-git")


def evento(tipo, detalhe):
    spark.createDataFrame([(NOW, tipo, None, detalhe, ME)],
                          "ts TIMESTAMP, tipo STRING, skill_id STRING, detalhe STRING, usuario STRING") \
         .write.mode("append").saveAsTable(f"{CAT}.{SCH}.eventos")

# COMMAND ----------

import base64
# Autenticação, em ordem:
#  1. credencial Git do Databricks (Linked accounts) do usuário/SP que roda o job, via credential helper do serverless;
#  2. token do secret scope, com o helper desligado.
try:
    TOKEN = (dbutils.secrets.get(SCOPE, KEY) or "").strip()  # strip: remove quebra de linha do token colado
except Exception:
    TOKEN = ""
AUTH_URL = f"{GIT_URL}.git"
_AUTH = ("Authorization: Basic " + base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()) if TOKEN else None
MODO = "databricks"


def _mask(t):
    for x in (TOKEN, _AUTH):
        if x:
            t = t.replace(x, "***")
    return t


def git(*args, cwd=None, check=True):
    pre = ["-c", "credential.helper=", "-c", f"http.extraHeader={_AUTH}"] if MODO == "secret" else []
    r = subprocess.run(["git", *pre, *args], cwd=cwd, capture_output=True, text=True)
    out = _mask(r.stdout + r.stderr)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} falhou: {out}")
    return r.returncode, out


def autenticado():
    rc, _ = git("ls-remote", "--heads", AUTH_URL, check=False)
    return rc == 0

# Leitura de repo público passa sem credencial; o teste real é o push, feito mais abaixo com fallback.

# COMMAND ----------

work = tempfile.mkdtemp()
repo = os.path.join(work, "catalogo")
rc, _ = git("clone", "--quiet", "--depth", "1", "--branch", BRANCH, AUTH_URL, repo, check=False)
nova_branch = rc != 0
if nova_branch:
    git("init", "--quiet", repo)
    git("checkout", "--quiet", "--orphan", BRANCH, cwd=repo)
    git("remote", "add", "origin", AUTH_URL, cwd=repo)
git("config", "user.name", "Skills Hub", cwd=repo)
git("config", "user.email", "skills-hub@users.noreply.github.com", cwd=repo)

# Espelha published/ na branch (tudo exceto .git)
for n in os.listdir(repo):
    if n != ".git":
        p = os.path.join(repo, n)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
for aud in (sorted(os.listdir(PUB)) if os.path.isdir(PUB) else []):
    if os.path.isdir(os.path.join(PUB, aud)):
        shutil.copytree(os.path.join(PUB, aud), os.path.join(repo, aud))

pub = spark.sql(f"""SELECT audiencia, skill_nome, fonte_id, plugin_nome, hash_aprovado, aprovado_por, aprovado_em, commit_sha
                    FROM {FQ}.skills WHERE caminho_publicado IS NOT NULL ORDER BY audiencia, skill_nome""").collect()
linhas = ["# Catálogo de skills aprovadas (Skills Hub)", "",
          "Gerado pelo job `skills-hub-sync`. Não edite à mão: mudanças entram pela fonte e pela curadoria.", "",
          "| Audiência | Skill | Fonte / plugin | Hash aprovado | Aprovado por | Aprovado em | Commit de origem |",
          "|---|---|---|---|---|---|---|"]
for r in pub:
    linhas.append(f"| {r.audiencia} | `{r.skill_nome}` | {r.fonte_id} / {r.plugin_nome} | `{(r.hash_aprovado or '')[:12]}` | "
                  f"{r.aprovado_por} | {r.aprovado_em:%Y-%m-%d} | `{(r.commit_sha or '')[:7]}` |")
open(os.path.join(repo, "CATALOGO.md"), "w").write("\n".join(linhas) + "\n")

git("add", "-A", cwd=repo)
_, status = git("status", "--porcelain", cwd=repo)
if status.strip():
    resumo = f"{len(pub)} skills publicadas"
    git("commit", "--quiet", "-m", f"Catálogo do Skills Hub: {resumo}", "-m", f"Run de {NOW:%Y-%m-%d %H:%M} UTC por {ME}.", cwd=repo)
    rc, out = git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=repo, check=False)
    if rc != 0 and _AUTH:
        print("credencial do Databricks recusada; tentando o token do secret")
        MODO = "secret"
        rc, out = git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=repo, check=False)
    if rc != 0:
        evento("publicacao_git_falhou", out[-300:])
        raise RuntimeError(f"push falhou (modo={MODO}): {out}")
    print(f"push autenticado pelo modo: {MODO}")
    _, sha = git("rev-parse", "HEAD", cwd=repo)
    evento("publicacao_git", f"branch={BRANCH} commit={sha.strip()[:12]} {resumo} auth={MODO}")
    print(f"push feito: {sha.strip()[:12]} ({resumo})")
else:
    print("catálogo sem mudanças: nada a commitar")
shutil.rmtree(work, ignore_errors=True)

# COMMAND ----------

# Git folder somente leitura com o catálogo versionado (é ele que o Genie Code usa)
st = None
try:
    st = w.api_client.do("GET", "/api/2.0/workspace/get-status", query={"path": GIT_FOLDER})
except Exception:
    pass
if st and (st.get("directory_info") or {}).get("is_git_folder"):
    repo_id = int(st["object_id"])
    w.repos.update(repo_id, branch=BRANCH)
else:
    repo_id = w.repos.create(url=GIT_URL, provider="gitHub", path=GIT_FOLDER).id
    w.repos.update(repo_id, branch=BRANCH)
head = w.repos.get(repo_id).head_commit_id

# Mesma ACL da pasta published/: curadores gerenciam, audiência só lê (update = adiciona, não apaga a ACL existente)
from databricks.sdk.service.workspace import RepoAccessControlRequest, RepoPermissionLevel
w.repos.update_permissions(str(repo_id), access_control_list=[
    RepoAccessControlRequest(group_name=G_CUR, permission_level=RepoPermissionLevel.CAN_MANAGE),
    RepoAccessControlRequest(group_name=G_READ, permission_level=RepoPermissionLevel.CAN_READ),
])
evento("git_folder_atualizado", f"{GIT_FOLDER} branch={BRANCH} head={head[:12]}")
print(f"Git folder {GIT_FOLDER} em {BRANCH}@{head[:12]}")
