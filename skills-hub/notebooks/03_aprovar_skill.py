# Databricks notebook source
# MAGIC %md
# MAGIC # Skills Hub · 03 Aprovar ou rejeitar uma skill (curadoria)
# MAGIC
# MAGIC Uso exclusivo do grupo **skills-curadores**. A aprovação fica amarrada ao **hash atual** do conteúdo:
# MAGIC se a fonte mudar a skill depois, ela volta para `revisar_mudanca` e sai da pasta publicada.
# MAGIC Skills com `tem_scripts = true` exigem revisão de segurança antes da aprovação.

# COMMAND ----------

dbutils.widgets.text("catalog", "serverless_stable_u5adyq_catalog")
dbutils.widgets.text("schema", "skills_hub")
dbutils.widgets.text("skill_id", "")
dbutils.widgets.dropdown("decisao", "aprovada", ["aprovada", "rejeitada"])
dbutils.widgets.text("audiencia", "governanca")
dbutils.widgets.text("motivo", "")
CAT, SCH = dbutils.widgets.get("catalog"), dbutils.widgets.get("schema")
FQ = f"`{CAT}`.`{SCH}`"
SID, DEC = dbutils.widgets.get("skill_id"), dbutils.widgets.get("decisao")
AUD, MOT = dbutils.widgets.get("audiencia"), dbutils.widgets.get("motivo")

# COMMAND ----------

me = spark.sql("SELECT current_user()").first()[0]
row = spark.sql(f"SELECT * FROM {FQ}.skills WHERE skill_id = :sid", args={"sid": SID}).first()
assert row, f"skill {SID} não encontrada"
if DEC == "aprovada":
    assert row.valido, f"skill inválida: {row.erros}"
spark.sql(f"""
UPDATE {FQ}.skills SET status = :dec, motivo = :mot, aprovado_por = :me, aprovado_em = current_timestamp(),
  hash_aprovado = CASE WHEN :dec = 'aprovada' THEN hash_conteudo ELSE NULL END,
  audiencia = CASE WHEN :dec = 'aprovada' THEN :aud ELSE audiencia END
WHERE skill_id = :sid""", args={"dec": DEC, "mot": MOT, "me": me, "aud": AUD, "sid": SID})
spark.sql(f"INSERT INTO {FQ}.eventos VALUES (current_timestamp(), :t, :sid, :d, :me)",
          args={"t": DEC, "sid": SID, "d": f"audiencia={AUD} motivo={MOT} hash={row.hash_conteudo[:12]}", "me": me})
display(spark.sql(f"SELECT skill_id, status, audiencia, aprovado_por, aprovado_em FROM {FQ}.skills WHERE skill_id = :sid", args={"sid": SID}))
