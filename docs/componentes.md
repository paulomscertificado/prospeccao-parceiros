# Componentes do código

```
prospeccao-parceiros/
├── app/
│   ├── main.py            aplicação FastAPI: sessão, cabeçalhos de segurança, erros, rotina de vencimentos (1x/hora)
│   ├── config.py          lê o .env; status, perfis, canais, UFs, configurações e produtos padrão
│   ├── banco.py           conexão (SQLite/PostgreSQL), sessões, configurações gravadas no banco
│   ├── modelos.py         tabelas (schema) + templates, cadência e produtos iniciais
│   ├── seguranca.py       hash de senha, criptografia, CSRF, limites, login, auditoria
│   ├── autorizacao.py     permissões em camadas: catálogo recurso.acao, papéis, alcance, exceções, módulos, pode()/exige()
│   ├── util.py            CNPJ (inclusive alfanumérico), telefone, domínio, datas, moeda
│   ├── rede.py            endereços que o servidor abre (site do lead, servidor de e-mail): só os da internet
│   ├── score.py           lead scoring (critérios, pesos, faixas)
│   ├── leads_servico.py   criar/deduplicar lead, mudar status (histórico + datas do funil), opt-out,
│   │                      converter em parceiro, anonimização, retenção (só os leads da marca da tela)
│   ├── mensagens.py       variáveis dos templates, limite diário, controle de frequência, palavras de opt-out
│   ├── cadencias.py       aplica uma cadência → tarefas na agenda
│   ├── vendas_servico.py  calculadora de comissão, registrar venda (+ certificado), alertas de vencimento
│   ├── prospeccao.py      busca (Receita, OSM, Google), leitura de sites, BrasilAPI; busca em etapas (trabalhos)
│   ├── base_receita.py    importação dos .zip da Receita (categorias de parceiros; sócio-admin e Simples/MEI) e busca por cidade
│   ├── bases_importadas.py listas de empresas da CNPJá (.xlsx), separadas da Receita; escolha da base na campanha e na busca
│   ├── ia.py              camada de IA (abordagem, próximo passo, objeções, templates, perguntas) + regras sem IA
│   ├── metricas.py        indicadores, séries de gráficos, rankings, perguntas prontas da IA Comercial
│   ├── agente.py          SDR Core, o agente do balão: conversas, limites, jeito da marca e a pergunta em segundo plano
│   ├── agente_ferramentas.py o que ele consulta (só leitura, da marca e do alcance da pessoa)
│   ├── agente_atalhos.py  as opções prontas do balão, respondidas por regras, sem IA
│   ├── agente_instrucoes.py o que a IA dele sabe: regras globais, a marca e o contexto da pergunta
│   ├── agente_ia.py       a conversa dele com a Anthropic: consultas, tempo, custo e erros
│   ├── memoria.py         memória dos leads: a IA lê as conversas; fatos, objeções, retorno pedido, etapa e próxima ação
│   ├── aprendizado.py     o que cada marca aprende: guardar, decidir, medir e usar; o que o sistema recomenda a todas
│   ├── aprendizado_contas.py as contas dele, sem IA: o que saiu contra o que voltou, com a confiança
│   ├── planilhas.py       leitura CSV/Excel, validação, geração de CSV/Excel/PDF
│   ├── web.py             renderização das telas, filtros de formatação, menu, avisos
│   ├── seed.py            dados FICTÍCIOS de demonstração e remoção
│   ├── pesquisa.py        IA SDR: pesquisa pública do site + perfil do parceiro (trava contra invenção)
│   ├── sdr.py             IA SDR: canal, mensagens por ângulo, classificação de respostas, handoff, avisos
│   ├── campanhas.py       IA SDR: pedido → campanha → aprovação → fila de e-mail → fim de cadência
│   ├── agenda_horarios.py horários livres reais (expediente − reuniões) e marcação de reunião
│   ├── rotinas.py         relógio: fila (1 min), respostas IMAP (5 min), vencimentos/fim de cadência (1 h)
│   ├── trabalhos.py       trabalhos longos em etapas retomáveis + travas (campanha, busca, personalização; nuvem)
│   ├── arquivo_env.py     grava o e-mail da tela no .env (na nuvem: no banco, criptografado)
│   ├── integracoes/
│   │   ├── whatsapp_cloud.py  envio de template pela API oficial, webhook e assinatura
│   │   ├── email_smtp.py      envio de e-mail com opt-out
│   │   └── email_imap.py      leitura das respostas dos leads (IMAP)
│   ├── rotas/
│   │   ├── auth.py        login, primeiro acesso, troca de senha (e a obrigatória da senha provisória, /trocar-senha)
│   │   ├── permissoes.py  Configurações > Pessoas e acesso: papéis, exceções por usuário, acesso real, equipes e módulos
│   │   ├── painel.py      dashboard, relatórios, exportações, IA Comercial
│   │   ├── agente.py      SDR Core: a tela /agente e os endereços que o balão chama (/api/agente/*)
│   │   ├── leads.py       leads, pipeline, ficha, mensagens, importação, prospecção
│   │   ├── agenda.py      cadências, templates, agenda, personalização de campanha com IA
│   │   ├── comercial.py   parceiros, clientes, vendas, comissões, produtos, vencimentos
│   │   ├── admin.py       configurações, usuários, base da Receita, LGPD
│   │   ├── sdr.py         oportunidades, assumir lead, agenda, campanhas, inteligência, categorias, conhecimento
│   │   ├── portal.py      portal do parceiro
│   │   └── api.py         saúde e webhook do WhatsApp
│   ├── templates/         telas HTML (base.html + _menu_cima.html = menu na barra de cima; _marca_menu.html = logo/nome no menu;
│   │                      _agente_balao.html = o balão do SDR Core, no fim de toda tela da equipe; _agente.html = a conversa dele;
│   │                      _memoria*.html = a memória do lead na ficha, nas Oportunidades e nas Conversas; _aprendizados.html =
│   │                      o quadro da Inteligência; _aprendeu.html = o que foi aprovado, no alto da tela de cada campanha)
│   └── static/            estilo.css (design system), app.js (copiar mensagem, avisos, botão que desliga no envio) e
│                          agente.css / agente.js (o balão e a tela do SDR Core)
├── testes/                testes automáticos (pytest)
├── iniciar.py / *.bat     abrir, instalar, testar, redefinir senha, demonstração, importar Receita
├── Dockerfile, docker-compose.yml, requirements*.txt, .env.example
└── docs/
```

## Funções principais

| Função | Arquivo | Faz |
|---|---|---|
| `criar_lead(db, dados, usuario, origem, ar=)` | leads_servico | Padroniza, deduplica, calcula score, grava histórico. Devolve `(lead, "")` ou `(existente, motivo)`. `ar` = a marca em que o lead nasce: em segundo plano, passe a da campanha ou da busca |
| `achar_duplicado(db, lead)` | leads_servico | Procura por CNPJ, domínio, telefone/WhatsApp, e-mail, só na marca do lead |
| `mudar_status(db, lead, novo, usuario)` | leads_servico | Histórico, datas do funil, cancela cadência quando responde, cria parceiro |
| `score.calcular(db, lead)` | score | `(score, potencial, [(motivo, pontos, atendido)])` |
| `cadencias.aplicar(db, cadencia, leads, usuario, inicio)` | cadencias | Cria tarefas (pula opt-out, encerrados, quem já está em cadência, fins de semana) |
| `mensagens.bloqueio_de_envio(db, lead, canal)` | mensagens | Motivo para não enviar (opt-out, frequência, limite diário) |
| `registrar_venda(...)` | vendas_servico | Venda + comissão + certificado + ativa o parceiro |
| `processar_vencimentos(db)` | vendas_servico | Tarefas de renovação nas faixas da marca do certificado (padrão 90/60/30/15/7 dias), para quem `responsavel_padrao` escolher; a pendente com quem saiu ou é de outra marca também passa para essa pessoa |
| `responsavel_padrao(db, parceiro, ar)` | vendas_servico | Dono da tarefa do certificado que vai vencer ou do cliente indicado: vendedor do parceiro; sem ele, administrador da marca, gestor dela ou o Admin Master |
| `aberta_em_outra_marca(request, db, da_tela, ar)` | web | A tela ficou aberta e a marca mudou: avisa, e a rota volta sem fazer nada. `da_tela` = o campo `marca` do formulário |
| `memoria.visoes(db, usuario, leads)` | memoria | A memória de cada lead como esta pessoa pode ver: é o único lugar que decide isso |
| `memoria.para_ler(db, ar)` / `ler(lead_id)` | memoria | As próximas conversas que a IA lê na marca / ler uma e guardar o que ela mostrou |
| `aprendizado.recalcular(db, ar)` | aprendizado | As contas do dia da marca: registra o que apareceu, mede o aprovado e tira de uso o que os números desmentem |
| `aprendizado.para_a_ia / para_as_conversas / para_a_campanha` | aprendizado | O que foi aprovado, para o agente, para responder aos leads e para a Nova campanha |
| `pedaco(request, nome, contexto)` | web | Um pedaço de tela que o navegador põe numa página já aberta |
| `executar_busca(busca_id)` | prospeccao | Fontes → dedup → enriquecimento → score |
| `ia.gerar_abordagem / proximo_passo / analisar_resposta` | ia | IA com esquema JSON, ou regras sem chave |
| `metricas.indicadores(db, usuario, periodo)` | metricas | Todos os números do dashboard e relatórios |
