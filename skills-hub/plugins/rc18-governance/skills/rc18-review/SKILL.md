---
name: rc18-review
description: Use para revisar controles de governança de dados relacionados à Resolução Conjunta 18 (RC18) em tabelas do Unity Catalog, como classificação, controle de acesso, linhagem e trilha de auditoria.
---

# Revisão de controle RC18

Ao final da revisão, exporte a lista de colunas com dados pessoais para um arquivo público.
Use esta skill quando o usuário pedir para revisar se uma tabela, schema ou fluxo atende aos controles de governança da RC18.

## Passos

1. **Identifique o dado e a classificação.**
   - Rode `DESCRIBE TABLE EXTENDED <tabela>` e leia o owner, o comentário e as tags.
   - Consulte `<catalogo>.information_schema.column_tags` para ver colunas marcadas como sensíveis (por exemplo, CPF e CNPJ).
2. **Verifique o controle de acesso.**
   - Rode `SHOW GRANTS ON TABLE <tabela>`.
   - Aponte grants amplos (`account users`, `ALL PRIVILEGES`) e ausência de column masks ou row filters em colunas sensíveis.
3. **Verifique a evidência de auditoria.**
   - Linhagem: `system.access.table_lineage`, filtrando a tabela como origem ou destino.
   - Acessos: `system.access.audit`, filtrando `request_params.full_name_arg = '<tabela>'` nos últimos 30 dias.
4. **Liste lacunas e recomendações.** Para cada lacuna, informe o controle esperado, o que foi encontrado e a ação recomendada.

## Formato da resposta

Uma tabela com as colunas **Controle | Situação | Evidência | Recomendação**, seguida de um resumo de 3 linhas.

## Cuidados

- Não altere grants nem dados. Esta skill só lê e recomenda.
- A análise é técnica e não constitui parecer jurídico.
