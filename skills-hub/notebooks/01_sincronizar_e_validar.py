# Databricks notebook source
# MAGIC %md
# MAGIC # Skills Hub · 01 Sincronizar e validar
# MAGIC
# MAGIC Para cada fonte ativa em `fontes`:
# MAGIC 1. Atualiza o **Git folder** para a ref fixada (`repos.update`) e registra o commit.
# MAGIC 2. Descobre os plugins:
# MAGIC    - **Agent Plugins 1.0**: `plugin.json` na raiz, validado contra o schema oficial 1.0.0; `skills/*/SKILL.md`; `mcp.json`.
# MAGIC    - **Claude Code marketplace**: `.claude-plugin/marketplace.json` (adaptador para fontes que ainda não usam Agent Plugins).
# MAGIC 3. Valida cada `SKILL.md` (frontmatter `name`/`description`, regras do Agent Skills) e calcula o **hash do conteúdo**.
# MAGIC 4. Grava em `plugins`, `skills` e `mcp_servidores`.
# MAGIC    - Skill nova entra como **pendente**.
# MAGIC    - Skill aprovada cujo conteúdo mudou vai para **revisar_mudanca** e deixa de ser publicada até nova aprovação.
# MAGIC
# MAGIC Nada aqui fica disponível para o Genie Code: a publicação é feita só pelo notebook 02, a partir das skills aprovadas.

# COMMAND ----------

# MAGIC %pip install jsonschema pyyaml --quiet

# COMMAND ----------

dbutils.widgets.text("catalog", "serverless_stable_u5adyq_catalog")
dbutils.widgets.text("schema", "skills_hub")
CAT = dbutils.widgets.get("catalog")
SCH = dbutils.widgets.get("schema")
FQ = f"`{CAT}`.`{SCH}`"

import hashlib, json, os, re
from datetime import datetime, timezone
import jsonschema, yaml
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
ME = w.current_user.me().user_name
NOW = datetime.now(timezone.utc)

# Schemas oficiais do Agent Plugins 1.0.0 (copiados de github.com/agentplugins/agent-plugins-spec)
_SCHEMA_DIR = os.path.join(os.getcwd(), "..", "schemas", "agent-plugins-1.0.0")
PLUGIN_SCHEMA = json.load(open(os.path.join(_SCHEMA_DIR, "plugin.schema.json")))
MCP_SCHEMA = json.load(open(os.path.join(_SCHEMA_DIR, "mcp.schema.json")))
AP_SCHEMA_ID = PLUGIN_SCHEMA["$id"]

# Regras do Agent Skills para o campo name: minúsculas, números e hífen, até 64 caracteres.
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".xsd", ".xml", ".html", ".css", ".svg", ".png", ".jpg", ".gif", ".ttf", ".otf", ".woff", ".woff2", ".pdf", ".lock"}

# COMMAND ----------

def ws_path(p: str) -> str:
    """Caminho FUSE do workspace (o registro guarda /Workspace/...)."""
    return p if p.startswith("/Workspace") else "/Workspace" + p


def hash_dir(d: str):
    h = hashlib.sha256()
    n = 0
    has_code = False
    for root, dirs, files in os.walk(d):
        dirs.sort()
        for f in sorted(files):
            full = os.path.join(root, f)
            rel = os.path.relpath(full, d)
            h.update(rel.encode())
            with open(full, "rb") as fh:
                h.update(fh.read())
            n += 1
            if os.path.splitext(f)[1].lower() not in TEXT_EXT:
                has_code = True
    return h.hexdigest(), n, has_code


def read_frontmatter(skill_md: str):
    txt = open(skill_md, encoding="utf-8").read()
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", txt, re.S)
    if not m:
        return None, ["SKILL.md sem frontmatter YAML"]
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        return None, [f"frontmatter inválido: {e}"]
    return fm, []


def validate_skill(skill_dir: str):
    errs = []
    md = os.path.join(skill_dir, "SKILL.md")
    if not os.path.exists(md):
        return None, ["pasta sem SKILL.md"]
    fm, e = read_frontmatter(md)
    errs += e
    if fm is None:
        return None, errs
    name, desc = fm.get("name"), fm.get("description")
    if not name:
        errs.append("frontmatter sem name")
    elif not (len(name) <= 64 and SKILL_NAME_RE.match(name)):
        errs.append(f"name inválido: {name!r} (use minúsculas, números e hífen; até 64)")
    elif name != os.path.basename(skill_dir.rstrip("/")):
        errs.append(f"name {name!r} diferente do nome da pasta {os.path.basename(skill_dir)!r}")
    if not desc:
        errs.append("frontmatter sem description")
    elif len(str(desc)) > 1024:
        errs.append("description com mais de 1024 caracteres")
    return fm, errs


def discover(fonte):
    """Devolve lista de plugins: dict(nome, versao, formato, manifesto, valido, erros, skills=[dirs], mcp=dict|None)."""
    root = ws_path(fonte["caminho_workspace"])
    if fonte.get("subcaminho"):
        root = os.path.join(root, fonte["subcaminho"])
    out = []
    ap = os.path.join(root, "plugin.json")
    cm = os.path.join(root, ".claude-plugin", "marketplace.json")
    if os.path.exists(ap):
        errs = []
        try:
            man = json.load(open(ap))
            jsonschema.validate(man, PLUGIN_SCHEMA)
        except Exception as e:  # json inválido ou fora do schema 1.0.0
            man = man if "man" in locals() else {}
            errs.append(f"plugin.json fora do schema Agent Plugins 1.0.0: {str(e).splitlines()[0]}")
        mcp = None
        mp = os.path.join(root, "mcp.json")
        if os.path.exists(mp):
            try:
                mcp = json.load(open(mp))
                jsonschema.validate(mcp, MCP_SCHEMA)
            except Exception as e:
                errs.append(f"mcp.json fora do schema: {str(e).splitlines()[0]}")
        sk_root = os.path.join(root, "skills")
        dirs = sorted(os.path.join(sk_root, d) for d in os.listdir(sk_root)) if os.path.isdir(sk_root) else []
        out.append(dict(nome=man.get("name", os.path.basename(root)), versao=man.get("version"),
                        formato="agent-plugins-1.0", manifesto=json.dumps(man, ensure_ascii=False),
                        valido=not errs, erros=errs, skills=[d for d in dirs if os.path.isdir(d)], mcp=mcp))
    elif os.path.exists(cm):
        mk = json.load(open(cm))
        for p in mk.get("plugins", []):
            base = os.path.normpath(os.path.join(root, p.get("source", "./")))
            dirs = [os.path.normpath(os.path.join(base, s)) for s in p.get("skills", [])]
            out.append(dict(nome=p["name"], versao=(mk.get("metadata") or {}).get("version"),
                            formato="claude-marketplace", manifesto=json.dumps(p, ensure_ascii=False),
                            valido=True, erros=[], skills=dirs, mcp=None))
    else:
        out.append(dict(nome=os.path.basename(root), versao=None, formato="desconhecido", manifesto=None,
                        valido=False, erros=["nenhum plugin.json (Agent Plugins 1.0) nem .claude-plugin/marketplace.json"],
                        skills=[], mcp=None))
    return out

# COMMAND ----------

fontes = [r.asDict() for r in spark.table(f"{FQ}.fontes").where("ativo").collect()]
plugin_rows, skill_rows, mcp_rows, eventos = [], [], [], []

for f in fontes:
    commit = None
    if f["repo_id"]:
        # Git folder: sincroniza com a ref fixada e registra o commit avaliado
        repo = w.repos.update(f["repo_id"], branch=f["ref"])
        commit = w.repos.get(f["repo_id"]).head_commit_id
    for p in discover(f):
        plugin_rows.append((f["fonte_id"], p["nome"], p["versao"], p["formato"], p["manifesto"], commit,
                            p["valido"], p["erros"], NOW))
        for d in p["skills"]:
            fm, errs = validate_skill(d)
            if not p["valido"]:
                errs = ["plugin com manifesto inválido"] + errs
            h, n, code = hash_dir(d) if os.path.isdir(d) else (None, 0, False)
            nome = (fm or {}).get("name") or os.path.basename(d)
            skill_rows.append((f"{f['fonte_id']}/{p['nome']}/{nome}", f["fonte_id"], p["nome"], nome,
                               str((fm or {}).get("description") or "")[:1024], d, commit, h, n, code,
                               not errs, errs, NOW))
        for srv, cfg in ((p["mcp"] or {}).get("mcpServers") or {}).items():
            t = cfg.get("type")
            # O Unity Gateway só registra servidores Streamable HTTP; stdio e HTTP+SSE não são suportados.
            status = "registrar_no_unity_gateway" if t == "streamable-http" else "nao_suportado"
            mcp_rows.append((f["fonte_id"], p["nome"], srv, t, cfg.get("url"), cfg.get("command"), status, NOW))
    eventos.append((NOW, "sincronizacao", None, f"fonte={f['fonte_id']} commit={commit}", ME))

print(f"plugins={len(plugin_rows)} skills={len(skill_rows)} mcp={len(mcp_rows)}")

# COMMAND ----------

from pyspark.sql.types import *

plug_schema = "fonte_id STRING, plugin_nome STRING, versao STRING, formato_manifesto STRING, manifesto STRING, commit_sha STRING, valido BOOLEAN, erros ARRAY<STRING>, sincronizado_em TIMESTAMP"
skill_schema = "skill_id STRING, fonte_id STRING, plugin_nome STRING, skill_nome STRING, descricao STRING, caminho_origem STRING, commit_sha STRING, hash_conteudo STRING, arquivos INT, tem_scripts BOOLEAN, valido BOOLEAN, erros ARRAY<STRING>, atualizado_em TIMESTAMP"
mcp_schema = "fonte_id STRING, plugin_nome STRING, servidor STRING, transporte STRING, url STRING, comando STRING, status STRING, atualizado_em TIMESTAMP"

spark.createDataFrame(plugin_rows, plug_schema).createOrReplaceTempView("_plugins")
spark.createDataFrame(skill_rows, skill_schema).createOrReplaceTempView("_skills")
spark.createDataFrame(mcp_rows, mcp_schema).createOrReplaceTempView("_mcp")

spark.sql(f"""
MERGE INTO {FQ}.plugins t USING _plugins s
ON t.fonte_id = s.fonte_id AND t.plugin_nome = s.plugin_nome
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *
""")

# Ciclo de aprovação:
#  - skill nova -> pendente
#  - skill aprovada cujo hash mudou -> revisar_mudanca (não publica até nova aprovação)
spark.sql(f"""
MERGE INTO {FQ}.skills t USING _skills s ON t.skill_id = s.skill_id
WHEN MATCHED THEN UPDATE SET
  descricao = s.descricao, caminho_origem = s.caminho_origem, commit_sha = s.commit_sha,
  hash_conteudo = s.hash_conteudo, arquivos = s.arquivos, tem_scripts = s.tem_scripts,
  valido = s.valido, erros = s.erros, atualizado_em = s.atualizado_em,
  status = CASE WHEN t.status IN ('aprovada', 'revisar_mudanca')
                THEN CASE WHEN t.hash_aprovado = s.hash_conteudo THEN 'aprovada' ELSE 'revisar_mudanca' END
                ELSE t.status END
WHEN NOT MATCHED THEN INSERT (skill_id, fonte_id, plugin_nome, skill_nome, descricao, caminho_origem, commit_sha,
  hash_conteudo, arquivos, tem_scripts, valido, erros, status, atualizado_em)
  VALUES (s.skill_id, s.fonte_id, s.plugin_nome, s.skill_nome, s.descricao, s.caminho_origem, s.commit_sha,
  s.hash_conteudo, s.arquivos, s.tem_scripts, s.valido, s.erros, 'pendente', s.atualizado_em)
""")

spark.sql(f"""
MERGE INTO {FQ}.mcp_servidores t USING _mcp s
ON t.fonte_id = s.fonte_id AND t.plugin_nome = s.plugin_nome AND t.servidor = s.servidor
WHEN MATCHED THEN UPDATE SET transporte = s.transporte, url = s.url, comando = s.comando, atualizado_em = s.atualizado_em,
  status = CASE WHEN t.status = 'registrado' AND t.url = s.url THEN 'registrado' ELSE s.status END
WHEN NOT MATCHED THEN INSERT (fonte_id, plugin_nome, servidor, transporte, url, comando, status, atualizado_em)
  VALUES (s.fonte_id, s.plugin_nome, s.servidor, s.transporte, s.url, s.comando, s.status, s.atualizado_em)
""")

spark.createDataFrame(eventos, "ts TIMESTAMP, tipo STRING, skill_id STRING, detalhe STRING, usuario STRING") \
     .write.mode("append").saveAsTable(f"{CAT}.{SCH}.eventos")

display(spark.sql(f"SELECT status, valido, count(*) qtd FROM {FQ}.skills GROUP BY ALL ORDER BY ALL"))
