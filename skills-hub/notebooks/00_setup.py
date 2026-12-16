# Databricks notebook source
# MAGIC %md
# MAGIC # Skills Hub · 00 Setup
# MAGIC
# MAGIC Cria o **registro governado** do marketplace de skills no Unity Catalog:
# MAGIC
# MAGIC | Tabela | Conteúdo |
# MAGIC |---|---|
# MAGIC | `fontes` | Marketplaces e repositórios autorizados (Git folders), com a ref fixada e o nível de confiança |
# MAGIC | `plugins` | Plugins encontrados em cada fonte, com o manifesto e o resultado da validação |
# MAGIC | `skills` | Cada skill (`SKILL.md`), com hash do conteúdo, status de aprovação e audiência |
# MAGIC | `mcp_servidores` | Servidores MCP declarados nos `mcp.json`, com o status de registro no Unity Gateway |
# MAGIC | `eventos` | Trilha de auditoria do hub (sincronização, aprovação, publicação, revogação) |
# MAGIC
# MAGIC Idempotente: pode rodar quantas vezes quiser.

# COMMAND ----------

dbutils.widgets.text("catalog", "serverless_stable_u5adyq_catalog")
dbutils.widgets.text("schema", "skills_hub")
dbutils.widgets.text("hub_root", "/Workspace/skills-hub")
CAT = dbutils.widgets.get("catalog")
SCH = dbutils.widgets.get("schema")
ROOT = dbutils.widgets.get("hub_root")
dbutils.widgets.text("fonte_interna_git", "https://github.com/Cami06101981/MyRepository")
FONTE_INTERNA_GIT = dbutils.widgets.get("fonte_interna_git")
# Branch revisada que o hub consome. O autor trabalha na dev (Git folder pessoal) e abre PR para a main.
dbutils.widgets.text("fonte_interna_ref", "main")
FONTE_INTERNA_REF = dbutils.widgets.get("fonte_interna_ref")
FQ = f"`{CAT}`.`{SCH}`"

# COMMAND ----------

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {FQ} COMMENT 'Registro governado do marketplace de skills (Agent Skills / Agent Plugins 1.0)'")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.fontes (
  fonte_id STRING NOT NULL COMMENT 'Identificador da fonte (marketplace ou repositório)',
  formato STRING COMMENT 'agent-plugins-1.0 | claude-marketplace',
  git_url STRING, ref STRING COMMENT 'Branch ou tag fixada para sincronização',
  caminho_workspace STRING COMMENT 'Git folder (ou pasta) no workspace',
  repo_id BIGINT COMMENT 'ID do Git folder; NULL quando a fonte é uma pasta comum',
  nivel_confianca STRING COMMENT 'interno | parceiro | externo',
  ativo BOOLEAN, observacao STRING)
COMMENT 'Fontes autorizadas do marketplace de skills'
""")

# Subpasta do repositório onde está o plugin (ex.: plugins/rc18-governance). NULL = raiz do Git folder.
if "subcaminho" not in [c.name for c in spark.table(f"{FQ}.fontes").schema]:
    spark.sql(f"ALTER TABLE {FQ}.fontes ADD COLUMNS (subcaminho STRING COMMENT 'Pasta do plugin dentro do repositório; NULL = raiz')")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.plugins (
  fonte_id STRING, plugin_nome STRING, versao STRING, formato_manifesto STRING,
  manifesto STRING, commit_sha STRING, valido BOOLEAN, erros ARRAY<STRING>,
  sincronizado_em TIMESTAMP)
COMMENT 'Plugins encontrados nas fontes, com o resultado da validação do manifesto'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.skills (
  skill_id STRING NOT NULL COMMENT 'fonte/plugin/skill',
  fonte_id STRING, plugin_nome STRING, skill_nome STRING, descricao STRING,
  caminho_origem STRING, commit_sha STRING,
  hash_conteudo STRING COMMENT 'SHA-256 de todos os arquivos da pasta da skill',
  arquivos INT, tem_scripts BOOLEAN COMMENT 'Pasta contém código executável (exige revisão de segurança)',
  valido BOOLEAN, erros ARRAY<STRING>,
  status STRING COMMENT 'pendente | aprovada | rejeitada | revisar_mudanca',
  hash_aprovado STRING COMMENT 'Hash aprovado pelo curador; publicação só ocorre se for igual ao hash atual',
  audiencia STRING COMMENT 'Pasta de publicação (ex.: governanca)',
  aprovado_por STRING, aprovado_em TIMESTAMP, motivo STRING,
  caminho_publicado STRING, publicado_em TIMESTAMP, atualizado_em TIMESTAMP)
COMMENT 'Catálogo de skills com ciclo de aprovação'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.mcp_servidores (
  fonte_id STRING, plugin_nome STRING, servidor STRING, transporte STRING,
  url STRING, comando STRING,
  status STRING COMMENT 'registrar_no_unity_gateway | registrado | nao_suportado',
  mcp_service_fqn STRING COMMENT 'catalog.schema.service no Unity Gateway', atualizado_em TIMESTAMP)
COMMENT 'Servidores MCP declarados em mcp.json; só entram em uso depois de registrados no Unity Gateway'
""")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.eventos (
  ts TIMESTAMP, tipo STRING, skill_id STRING, detalhe STRING, usuario STRING)
COMMENT 'Trilha de auditoria do Skills Hub'
""")

# COMMAND ----------

# Fontes autorizadas. Em produção, apenas o grupo de curadores altera esta tabela.
spark.sql(f"""
MERGE INTO {FQ}.fontes t USING (
  SELECT 'anthropic-agent-skills' fonte_id, 'claude-marketplace' formato,
         'https://github.com/anthropics/skills' git_url, 'main' ref,
         '{ROOT}/sources/anthropic-agent-skills' caminho_workspace, CAST(NULL AS BIGINT) repo_id,
         'externo' nivel_confianca, true ativo,
         'Marketplace público de exemplo (formato .claude-plugin/marketplace.json)' observacao,
         CAST(NULL AS STRING) subcaminho
  UNION ALL
  SELECT 'internal-rc18-governance', 'agent-plugins-1.0',
         '{FONTE_INTERNA_GIT}', '{FONTE_INTERNA_REF}',
         '{ROOT}/sources/internal-rc18-governance', NULL,
         'interno', true,
         'Plugin interno no formato Agent Plugins 1.0, versionado no Git (Git folder na branch main).',
         'skills-hub/plugins/rc18-governance'
) s ON t.fonte_id = s.fonte_id
WHEN MATCHED THEN UPDATE SET formato = s.formato, git_url = s.git_url, ref = s.ref,
  caminho_workspace = s.caminho_workspace, nivel_confianca = s.nivel_confianca, observacao = s.observacao,
  subcaminho = s.subcaminho
WHEN NOT MATCHED THEN INSERT (fonte_id, formato, git_url, ref, caminho_workspace, repo_id, nivel_confianca, ativo, observacao, subcaminho)
  VALUES (s.fonte_id, s.formato, s.git_url, s.ref, s.caminho_workspace, s.repo_id, s.nivel_confianca, s.ativo, s.observacao, s.subcaminho)
""")

# Vincula o repo_id do Git folder (se existir) à fonte, pelo caminho.
from databricks.sdk import WorkspaceClient
w = WorkspaceClient()
# A API repos.list só enumera /Repos. Git folders fora de /Repos aparecem no get-status como
# DIRECTORY com directory_info.is_git_folder = true; o object_id é o repo_id.
for f in spark.table(f"{FQ}.fontes").collect():
    try:
        st = w.api_client.do("GET", "/api/2.0/workspace/get-status", query={"path": f.caminho_workspace})
    except Exception:
        continue
    if st.get("object_type") == "REPO" or (st.get("directory_info") or {}).get("is_git_folder"):
        spark.sql(f"UPDATE {FQ}.fontes SET repo_id = {int(st['object_id'])} WHERE fonte_id = '{f.fonte_id}'")
    else:
        spark.sql(f"UPDATE {FQ}.fontes SET repo_id = NULL WHERE fonte_id = '{f.fonte_id}'")

display(spark.table(f"{FQ}.fontes"))
