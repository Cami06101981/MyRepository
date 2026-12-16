# Skills Hub: marketplace governado de skills para o Genie Code

Exemplo de como o Databricks se conecta a marketplaces externos de skills (Agent Skills / **Agent Plugins 1.0**) e organiza o acesso a eles com **Git folders**, **Unity Catalog** e **Unity Gateway**.

Workspace de demo: `fevm-serverless-stable-u5adyq` · catálogo `serverless_stable_u5adyq_catalog` · schema `skills_hub` · pasta `/Workspace/skills-hub`.

## Por que é preciso uma camada de governança

O **Agent Plugins 1.0** ([spec](https://github.com/agentplugins/agent-plugins-spec)) define só o **formato do pacote**:
- `plugin.json`: obrigatórios `$schema` e `name`; opcionais `version`, `description`, `author`, `homepage`, `repository`, `license`, `keywords` e `extensions`;
- `skills/<nome>/SKILL.md`;
- `mcp.json`.

A própria especificação diz que a v1.0 **não define** marketplace, instalação, modelo de confiança, permissões, assinatura nem allowlist. Tudo isso aparece como "futuro" em `FUTURE_CONSIDERATIONS.md`, e cada cliente decide como fazer. O **Genie Code**, por sua vez, carrega apenas **pastas de skills** (cada subpasta com um `SKILL.md`): ele ignora `plugin.json` e `mcp.json`.

Conclusão: o "marketplace organizado" é responsabilidade da plataforma. Este exemplo implementa essa camada no Databricks.

## Arquitetura

```
 Marketplaces externos (Git)            Databricks workspace                                   Consumo
 ───────────────────────────            ───────────────────────────────────────────────        ─────────────────────────
 github.com/anthropics/skills  ──Git──▶ /Workspace/skills-hub/sources/<fonte>   (curadores)
   (.claude-plugin/marketplace.json)    │   Git folder com ref fixada
 git do banco/rc18-governance  ──Git──▶ │
   (Agent Plugins 1.0: plugin.json,     ▼
    skills/, mcp.json)                  Job skills-hub-sync (serverless, DAB)
                                        ├─ 01 sincroniza (repos.update) e valida:
                                        │   plugin.json/mcp.json × schema oficial 1.0.0,
                                        │   SKILL.md (name, description), hash SHA-256
                                        ├─ registro UC  serverless_stable_u5adyq_catalog.skills_hub
                                        │   fontes · plugins · skills · mcp_servidores · eventos
                                        ├─ 03 curadoria: aprova/rejeita (amarrado ao hash)
                                        └─ 02 publica só aprovadas ──▶ /Workspace/skills-hub/published/<audiência>  ──▶ Genie Code
                                                                       (CAN_READ do grupo da audiência)                 Customizations → Skills →
                                                                                                                         Add from workspace folder
                                        mcp.json (streamable-http) ──▶ Unity Gateway: MCP service UC                 ──▶ Genie Code / agentes / ug claude
                                                                       …skills_hub.deepwiki                                (EXECUTE, filtro de tools,
                                                                       (conexão HTTP UC, filtro de tools)                   rate limit, auditoria)
```

## Repositório Git (armazenamento versionado)

Tudo fica no repositório `github.com/Cami06101981/MyRepository`, dentro da pasta `skills-hub/`:

| Branch | Conteúdo | Quem escreve | Git folder no workspace |
|---|---|---|---|
| `dev` | Projeto inteiro (bundle, notebooks, schemas e `plugins/rc18-governance`) | Autora, pelo Git folder pessoal | `/Users/camila.queiroz@databricks.com/MyRepository` |
| `main` | Mesma árvore, depois do PR revisado | Merge do PR `dev` → `main` | `/Workspace/skills-hub/sources/internal-rc18-governance`: o hub lê `skills-hub/plugins/rc18-governance` |
| `catalogo` | Só as skills aprovadas (`governanca/<skill>/`) e o `CATALOGO.md` | Job `skills-hub-sync`, tarefa `publicar_no_git` | `/Workspace/skills-hub/published-git`: é a pasta que o Genie Code usa |

- O Git folder pessoal é só para autoria. O hub nunca dá `pull` nele, para não mexer em mudanças que ainda não foram commitadas.
- A API de Git folders só faz checkout e pull. Por isso, o push da branch `catalogo` é feito com `git` no notebook 04, usando um token guardado no secret `skills-hub/git-token`. Sem o secret, a tarefa registra o evento e não falha.

## Componentes

| Componente | O que faz | Onde |
|---|---|---|
| Git folders | Espelham cada marketplace numa ref fixada. O commit avaliado fica registrado. | `/Workspace/skills-hub/sources/<fonte>` |
| Pasta raiz própria | Fica fora de `/Shared`, que dá CAN_MANAGE herdado a todos e não pode ser restringido. Herda só `admins`. | `/Workspace/skills-hub` |
| Registro no Unity Catalog | Fontes autorizadas, plugins, skills com status e hash, MCPs declarados e trilha de eventos. | `serverless_stable_u5adyq_catalog.skills_hub.*` |
| Validação | `plugin.json` e `mcp.json` contra os schemas oficiais 1.0.0; `SKILL.md` contra as regras do Agent Skills (`name` em minúsculas e hífen, até 64, igual ao nome da pasta; `description` até 1024). Marca `tem_scripts`. | `notebooks/01_sincronizar_e_validar.py` |
| Adaptador Claude Code | Lê `.claude-plugin/marketplace.json` para fontes que ainda não usam Agent Plugins. | mesmo notebook |
| Curadoria | A aprovação grava `hash_aprovado`. Se o conteúdo mudar, a skill vai para `revisar_mudanca` e sai da publicação; se voltar ao conteúdo aprovado, volta sozinha. | `notebooks/03_aprovar_skill.py` |
| Publicação | Copia só as aprovadas, válidas e com hash igual ao aprovado. Remove o resto. Bloqueia nomes duplicados na mesma audiência. | `notebooks/02_publicar_aprovadas.py` |
| Unity Gateway (MCP) | Cada servidor `streamable-http` do `mcp.json` vira um MCP service no UC, com conexão HTTP, filtro de tools, `EXECUTE` por grupo, rate limit e auditoria. stdio e SSE ficam marcados como `nao_suportado`. | `…skills_hub.deepwiki` |

## Estado da demo (14/12/2026)

- **Fontes:**
  - `anthropic-agent-skills`: Git folder do `github.com/anthropics/skills`, `main`, commit `c82f95b`.
  - `internal-rc18-governance`: pasta com o plugin Agent Plugins 1.0 deste repositório; em produção seria um Git folder do Git do banco.
- **21 skills** catalogadas. O validador barrou `claude-api`, que tem `description` acima de 1024 caracteres.
- **Aprovadas e publicadas em `published/governanca`:** `rc18-review`, `rc18-evidencias-auditoria`, `doc-coauthoring` e `internal-comms`.
- **Rejeitada:** `slack-gif-creator` (fora do escopo; contém código).
- **Teste de supply chain:** alterar `rc18-review` na fonte fez a skill ir para `revisar_mudanca` e ser despublicada no run seguinte. Ao restaurar o conteúdo, ela voltou a `aprovada` e foi republicada.
- **MCP:** `deepwiki` (declarado no `mcp.json`) foi registrado no Unity Gateway com `tools/list` filtrado para `read_wiki_structure`, `read_wiki_contents` e `ask_question`. Testado pelo endpoint `https://<workspace>/ai-gateway/mcp-services/serverless_stable_u5adyq_catalog.skills_hub.deepwiki`.

## Passo a passo

```bash
# 1. Bundle (job + notebooks + schemas)
databricks bundle deploy            # target u5adyq (profile fe-vm-serverless-stable-u5adyq)

# 2. Fontes: Git folder do marketplace externo, fora de /Shared
databricks repos create https://github.com/anthropics/skills.git gitHub \
  --path /Workspace/skills-hub/sources/anthropic-agent-skills
databricks workspace import-dir plugins/rc18-governance /Workspace/skills-hub/sources/internal-rc18-governance

# 3. Sincronizar, validar e publicar
databricks bundle run skills_hub_sync

# 4. Curadoria (notebook 03, widgets skill_id / decisao / audiencia / motivo), depois rodar o job de novo

# 5. MCP do mcp.json no Unity Gateway
#    CREATE CONNECTION skills_hub_deepwiki_mcp TYPE HTTP OPTIONS (host 'https://mcp.deepwiki.com', port '443',
#      base_path '/mcp', bearer_token '<token-ou-placeholder>', is_mcp_connection 'true');
databricks ai-gateway create-mcp-service schemas/<catalog>.skills_hub deepwiki --json \
  '{"config":{"source_connection":{"name":"connections/skills_hub_deepwiki_mcp"},
              "include_tool_selectors":["read_wiki_structure","read_wiki_contents","ask_question"]}}'
#    GRANT EXECUTE no MCP + USE CATALOG/USE SCHEMA para o grupo de conta da audiência (não dar USE CONNECTION)
```

## Uso no Genie Code (manual, por usuário)

1. Genie Code → ⋮ → **Customizations** → **Skills** → **New** → **Add from workspace folder** → selecionar `/Workspace/skills-hub/published-git/governanca` (a versão no Git) ou `/Workspace/skills-hub/published/governanca`. É a pasta-mãe; não selecione a pasta de uma skill.
2. **Customizations** → **Connectors** → **Add MCP server** → **UC MCP Service** → `serverless_stable_u5adyq_catalog.skills_hub.deepwiki`.
3. Abra um chat novo. A skill pode ser chamada com `@rc18-review`.

Para disponibilizar para o workspace inteiro, um admin pode publicar em `/Workspace/.assistant/skills/`. Não fizemos isso no FEVM compartilhado.

## Grupos e permissões

| Grupo | Tipo | Permissão |
|---|---|---|
| `skills-curadores` | workspace | CAN_MANAGE em `sources/` e `published/` |
| `skills-governanca` | workspace | CAN_READ em `published/governanca` |
| (grupo de conta da audiência, ex. via SCIM do Entra ID) | conta | `USE CATALOG`/`USE SCHEMA`/`SELECT` no registro; `EXECUTE` no MCP |

Grupos criados pela API do workspace (`groups` e `groups-v2`) são **locais** e não podem receber grants no Unity Catalog (`PRINCIPAL_DOES_NOT_EXIST`). Os grants de UC precisam de grupos de conta, criados por um account admin ou sincronizados do IdP.

## Auditoria

```sql
-- Ciclo de vida das skills
SELECT * FROM serverless_stable_u5adyq_catalog.skills_hub.eventos ORDER BY ts DESC;

-- Uso do MCP pelo Unity Gateway
SELECT mcp_metadata.tool_name, count(*) FROM system.ai_gateway.usage
WHERE service_type = 'MCP_SERVICE' GROUP BY 1;

SELECT event_time, user_identity.email, user_agent, request_params.json_rpc_method
FROM system.access.audit
WHERE service_name = 'mcpService' AND action_name = 'mcpCall'
  AND request_params.fully_qualified_name = 'serverless_stable_u5adyq_catalog.skills_hub.deepwiki';
```

## Recomendações para produção

- Restringir os hosts de Git no **Git URL allow list** do workspace (configuração de admin). Não alteramos isso no FEVM compartilhado.
- Fixar as fontes externas por **tag** e não por branch, e revisar a diferença antes de mover a tag.
- Rodar o job com um **service principal**, e não com um usuário. As skills com `tem_scripts = true` devem passar por revisão de segurança antes da aprovação.
- Habilitar **service policies** (guardrails) e **rate limit** nos MCP services, e o inference/trace table do Unity Gateway.
