# Databricks notebook source
# MAGIC %md
# MAGIC # Skills Hub · 02 Publicar skills aprovadas
# MAGIC
# MAGIC Copia para `<hub_root>/published/<audiencia>/<skill>/` **somente** as skills que estão:
# MAGIC - com status `aprovada`;
# MAGIC - válidas;
# MAGIC - com `hash_conteudo = hash_aprovado` (o conteúdo é exatamente o que o curador aprovou).
# MAGIC
# MAGIC Também **remove** da pasta publicada o que foi rejeitado, revogado ou mudou depois da aprovação.
# MAGIC
# MAGIC A pasta `published/<audiencia>` tem ACL de leitura para o grupo daquela audiência. É essa pasta que cada
# MAGIC usuário registra no Genie Code (Customizations → Skills → New → Add from workspace folder).
# MAGIC Só o conteúdo de `SKILL.md` e dos arquivos da skill é carregado; os manifestos ficam no registro.

# COMMAND ----------

dbutils.widgets.text("catalog", "serverless_stable_u5adyq_catalog")
dbutils.widgets.text("schema", "skills_hub")
dbutils.widgets.text("hub_root", "/Workspace/skills-hub")
CAT = dbutils.widgets.get("catalog")
SCH = dbutils.widgets.get("schema")
ROOT = dbutils.widgets.get("hub_root")
FQ = f"`{CAT}`.`{SCH}`"

import os, shutil
from datetime import datetime, timezone
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
ME = w.current_user.me().user_name
NOW = datetime.now(timezone.utc)
PUB = os.path.join(ROOT, "published")

# COMMAND ----------

rows = [r.asDict() for r in spark.sql(f"SELECT * FROM {FQ}.skills").collect()]
publicar = [r for r in rows if r["status"] == "aprovada" and r["valido"] and r["audiencia"]
            and r["hash_conteudo"] and r["hash_conteudo"] == r["hash_aprovado"]]

# Conflito de nome: duas fontes com a mesma skill na mesma audiência -> nenhuma é publicada
from collections import Counter
dup = {k for k, v in Counter((r["audiencia"], r["skill_nome"]) for r in publicar).items() if v > 1}

eventos, publicadas = [], set()
for r in publicar:
    key = (r["audiencia"], r["skill_nome"])
    if key in dup:
        eventos.append((NOW, "conflito_nome", r["skill_id"], f"nome duplicado na audiência {r['audiencia']}", ME))
        continue
    dest = os.path.join(PUB, r["audiencia"], r["skill_nome"])
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(r["caminho_origem"], dest)
    publicadas.add(dest)
    spark.sql(f"UPDATE {FQ}.skills SET caminho_publicado = '{dest}', publicado_em = current_timestamp() WHERE skill_id = '{r['skill_id']}'")
    eventos.append((NOW, "publicacao", r["skill_id"], f"{dest} hash={r['hash_conteudo'][:12]}", ME))

# Revogação: tudo que está em published/ e não está na lista acima sai
for aud in (os.listdir(PUB) if os.path.isdir(PUB) else []):
    adir = os.path.join(PUB, aud)
    for sk in os.listdir(adir):
        d = os.path.join(adir, sk)
        if os.path.isdir(d) and d not in publicadas:
            shutil.rmtree(d)
            eventos.append((NOW, "revogacao", None, d, ME))
spark.sql(f"""UPDATE {FQ}.skills SET caminho_publicado = NULL, publicado_em = NULL
              WHERE caminho_publicado IS NOT NULL AND NOT (status = 'aprovada' AND hash_conteudo = hash_aprovado AND valido)""")

if eventos:
    spark.createDataFrame(eventos, "ts TIMESTAMP, tipo STRING, skill_id STRING, detalhe STRING, usuario STRING") \
         .write.mode("append").saveAsTable(f"{CAT}.{SCH}.eventos")

print(f"publicadas={len(publicadas)} conflitos={len(dup)}")
display(spark.sql(f"SELECT audiencia, skill_nome, fonte_id, caminho_publicado FROM {FQ}.skills WHERE caminho_publicado IS NOT NULL ORDER BY ALL"))
