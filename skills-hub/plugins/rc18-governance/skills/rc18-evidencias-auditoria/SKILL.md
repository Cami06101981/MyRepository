---
name: rc18-evidencias-auditoria
description: Use para montar um pacote de evidências de auditoria da RC18 (quem acessou, quando e por qual caminho) a partir das system tables do Databricks.
---

# Pacote de evidências de auditoria RC18

1. Pergunte a tabela, ou o schema, e o período.
2. Monte uma consulta em `system.access.audit` com `action_name IN ('getTable', 'commandSubmit', 'generateTemporaryTableCredential')`, filtrando a tabela e o período.
3. Some a linhagem de `system.access.table_lineage` para mostrar origem e destino.
4. Entregue:
   - a consulta SQL usada (para o auditor reexecutar);
   - um resumo por usuário e por dia;
   - um aviso de que as system tables têm retenção limitada, e de que a RC18 exige 5 anos, então as evidências precisam ser persistidas em tabelas Delta próprias.
