# Rotas e API

Todas as rotas exigem login (exceto `/login`, `/primeiro-acesso`, `/api/saude` e os webhooks).
Quem entrou com a senha provisória (criada pelo administrador) só abre `GET/POST /trocar-senha` ("Troque a sua senha",
campos `nova` e `nova2`): as outras rotas levam para lá (303; 403 em JSON nas chamadas com `X-CSRF-Token`).
Todo `POST` exige o token CSRF (campo `csrf` no formulário ou cabeçalho `X-CSRF-Token`).
Perfis: A = administrador, G = gestor, V = vendedor, P = parceiro (acesso **padrão**). Desde as permissões em camadas
cada rota confere uma permissão `recurso.acao` (ex.: `leads.editar`), que o administrador pode mudar por papel ou por
pessoa: veja a lista e as regras em [permissoes.md](permissoes.md). Sem a permissão: 403; registro de outra pessoa: 404.

## Telas

| Rota | Perfis | O que faz |
|---|---|---|
| `GET /` | A G V | Dashboard (`?periodo=7d|30d|90d|12m|tudo&vendedor=ID`) |
| `GET /prospeccao` | A G V | Encontrar novos parceiros (`?pedido=texto livre` preenche o formulário) |
| `POST /prospeccao/buscar` | A G V | Inicia a busca em segundo plano |
| `GET /prospeccao/busca/{id}` | A G V | Resultado ordenado por score + iniciar campanha |
| `GET /leads` | A G V | Lista com filtros e ações em lote |
| `POST /leads/acoes` | A G V | Lote: `acao=cadencia|vendedor|status|recalcular` |
| `GET /leads/pipeline` | A G V | Kanban |
| `GET/POST /leads/novo` | A G V | Cadastro (com deduplicação) |
| `GET/POST /leads/{id}` | A G V | Ficha / salvar |
| `POST /leads/{id}/qualificar` | A G V | Score + abordagem (IA ou regras) |
| `POST /leads/{id}/proximo-passo` | A G V | Próximo melhor passo |
| `GET /leads/{id}/memoria` · `POST /leads/{id}/memoria` · `POST /leads/{id}/memoria/ler` | A G V | Memória do lead: só o cartão (a ficha o troca enquanto a IA lê) · corrigir, anotar ou apagar um dado (`campo`, `valor`; vazio apaga) · ler a conversa agora. Os `POST` seguem o alcance de `leads.editar` |
| `GET /conversas/api/memoria/{telefone}?numero=` | A G V | A faixa da memória em cima da conversa (vazia se a pessoa não vê o lead nem as Oportunidades) |
| `POST /leads/{id}/enriquecer` | A G V | Dados públicos do site e do CNPJ |
| `POST /leads/{id}/contato` · `/resposta` · `/nota` · `/tarefa` | A G V | Registros |
| `POST /leads/{id}/converter` | A G V | Converte em parceiro |
| `POST /leads/{id}/opt-out` · `/excluir` | A G V · A G | LGPD |
| `POST /leads/{id}/perdido` | A G V | "Excluir" dos Leads esfriando (Dashboard): marca como Perdido com `motivo` (da lista de motivos da perda; "Opt-out" registra o opt-out), volta para `voltar_para`; alcance de `leads.editar`, fica no registro de atividades |
| `POST /leads/{id}/enviar` | A G V | Envia 1 mensagem pela API oficial (WhatsApp/SMTP) |
| `GET/POST /leads/importar` | A G V | Importação CSV/Excel |
| `GET /cadencias` · `/cadencias/{id}` · `/templates/{id}` | A G V (edição A G) | Cadências, templates, campanhas |
| `GET /visuais` · `POST /visuais/novo` · `GET/POST /visuais/{id}` · `/visuais/{id}/arquivos` · `/teste-email` · `/apagar` | templates.ver / templates.editar | Visual das campanhas (HTML do e-mail e imagem do WhatsApp) |
| `GET /visual/arquivo/{id}/{nome}` | aberto | Imagem usada no HTML do e-mail (o programa de e-mail do lead abre sem login) |
| `GET /api/ponte/midia/{id}` | token da ponte | Imagem do visual para o WhatsApp Leads mandar com a mensagem |
| `GET /agenda` | A G V | Agenda (`?ver=hoje|semana|proximas|feitas&canal=&tipo=`) |
| `POST /agenda/{id}/{acao}` | A G V | `feita`, `respondeu`, `pular`, `remarcar`, `invalido`, `opt-out` |
| `GET/POST /parceiros/{id}` | A G V | Ficha do parceiro (0 = novo) |
| `GET /clientes` · `POST /clientes/{id}` | A G V | Clientes |
| `GET /vendas` · `POST /vendas/nova` | A G V | Vendas (`?renovar=ID_CERTIFICADO`) |
| `GET /comissoes` · `POST /comissoes/pagar` · `POST /produtos/{id}` | A G V · A · A | Comissões, calculadora, produtos |
| `GET /vencimentos` · `POST /vencimentos/importar` | A G V · A G | Vencimentos |
| `GET /relatorios` · `/relatorios/exportar.{csv|xlsx|pdf}` | A G V | Relatórios |
| `GET /exportar/{tipo}.{csv|xlsx|pdf}` | A G V | tipo = leads, parceiros, clientes, vendas, comissoes, vencimentos |
| `GET/POST /ia` | A G V | IA Comercial (`?pergunta=codigo` para as perguntas prontas) |
| `GET /agente` · `POST /agente/configurar` | A G V · A | SDR Core, o agente do balão: a conversa em página inteira e o jeito dele na marca (nome, saudação, perguntas prontas, instruções; os limites, só o Admin Master) |
| `POST /configuracoes/chave-agente` | Admin Master | Chave da IA do SDR Core (`chave`, ou `tirar=1`): salva e testa |
| `GET /configuracoes` e `POST /configuracoes/...` | A | Geral, score, usuários, integrações, base da Receita, LGPD, logs; `POST /configuracoes/alertas/teste` manda o e-mail de teste dos avisos de problema |
| `GET /portal`, `/portal/indicar`, `/portal/clientes`, `/portal/vencimentos` | P | Portal do parceiro |
| `GET /oportunidades` · `POST /oportunidades/{id}/descartar` · `/descartar-varias` (os dois exigem `motivo`) · `/{id}/reabrir` · `/{id}/atendida` (`resultado` opcional) · `/{id}/resultado` | A G V | Oportunidades (a equipe toda vê as da AR): `?ver=` novas, atendidas, descartadas ou respostas, filtros `periodo`, `temperatura`, `canal`, `classe`, `busca` |
| `POST /whatsapp/oficial/modelos` · `/modelos/atualizar` · `/modelos/teste` | A | Modelos do aviso de renovação na Meta: pedir a aprovação, atualizar a situação, aviso de exemplo (etapa 2, `docs/whatsapp-oficial.md`) |
| `POST /api/ponte/arte-pedido/{id}` | senha da ponte | O WhatsApp Leads devolve a arte pedida (`desenhar_arte`) para o aviso pela API oficial |
| `POST /leads/{id}/assumir` | A G V | Assumir lead (botão da ficha): vira o responsável e para toda automação (alcance de `leads.editar`) |
| `GET/POST /leads/{id}/agendar` | A G V | Horários livres reais e marcação de reunião |
| `POST /leads/{id}/pesquisar` · `/abordagem-sdr` | A G V | Perfil do parceiro e mensagens SDR (4 ângulos) |
| `GET /campanhas` · `GET/POST /campanhas/nova` · `GET /campanhas/{id}` | A G V | Campanhas da IA SDR (`?pedido=` texto livre) |
| `POST /campanhas/{id}/{acao}` | A G (aprovar/cancelar) · A G V | `aprovar`, `cancelar`, `pausar`, `retomar`, `editar-mensagem`, `remover-lead`; `numero` e `whatsapp-sozinho` (`ligar` = 1/0) só admin |
| `GET /inteligencia` · `POST /inteligencia/sugerir-categorias` | A G V · A G | Inteligência de Prospecção |
| `POST /inteligencia/aprendizados/{id}/{aprovar\|recusar}` · `/inteligencia/recomendacoes` (`chave`, `sim`) · `/inteligencia/compartilhar` (`sim`) | A G · A G · A | O que a marca aprendeu: decidir, aceitar o que o sistema recomenda e dividir com as outras marcas. O campo `marca` diz em que marca a tela foi aberta: se for outra, nada muda |
| `POST /master/recomendacoes` (`chave`, `sim`) | Admin Master | Recomendar a todas as marcas o que uma aprendeu, ou parar |
| `GET /categorias` · `POST /categorias/{id}` | A G · A | Categorias de parceiros |
| `GET /conhecimento` · `POST /conhecimento/{id}` | A G V · A G | Base de conhecimento |
| `GET /notificacoes` | A G V | Avisos |

Vendedor só vê os próprios leads e tarefas (404 nos dos outros).

## API JSON

| Rota | Corpo | Resposta |
|---|---|---|
| `POST /api/leads/{id}/status` | `{"status": "Interessado", "motivo": ""}` | `{"ok": true, "status", "score", "potencial"}` |
| `POST /api/mensagens/registrar` | `{"lead_id", "canal", "corpo", "assunto", "tarefa_id"}` | `{"ok": true, "aviso": ""}` ou 409 se opt-out |
| `GET /api/saude` | — | `{"ok": true}`; 503 `{"ok": false, "erro"}` com o relógio das filas parado há mais de 30 min |

### SDR Core, o agente do balão (`app/rotas/agente.py`)

Quem chama é o `static/agente.js`. Todas exigem `agente.usar`; as de `POST`, também o CSRF (cabeçalho `X-CSRF-Token`). A
marca é sempre a da sessão. Erro: `{"erro": "texto para a pessoa"}`.

| Rota | Corpo | Resposta |
|---|---|---|
| `POST /api/agente/perguntar` | `{"texto", "atalho", "conversa", "pagina", "ar", "no_lugar_de"}` (`atalho` = código de uma opção pronta; `ar` = a marca em que a tela foi aberta, só para comparar; `no_lugar_de` = a resposta que falhou, no "Tentar de novo") | `{"conversa": {"id", "titulo"}, "mensagens": [pergunta, resposta]}`, na hora. A resposta da IA vem com `"situacao": "pensando"`. 409 = outra marca ou pergunta anterior em andamento; 429 = limite do dia ou do mês |
| `GET /api/agente/mensagens/{id}` | — | `{"id", "papel", "texto", "situacao", "nota"}` (`pensando`, `pronta` ou `erro`): o balão pergunta por aqui até ficar pronta |
| `POST /api/agente/mensagens/{id}/nota` | `{"boa": true, "motivos": ["longa"]}` (`boa`: `null` tira a nota) | `{"nota": {"boa", "motivos"}}` ou `{"nota": null}` |
| `GET /api/agente/conversas` · `/conversas/{id}` | — | As conversas da pessoa nesta marca · uma delas, com as mensagens |
| `POST /api/agente/conversas/{id}/apagar` | `{}` | `{"ok": true}` |

## Webhook do WhatsApp Cloud API

- `GET /api/webhooks/whatsapp` — verificação (`hub.mode`, `hub.verify_token`, `hub.challenge`): o token de qualquer
  conta oficial (Configurações > WhatsApp > API oficial da Meta, um por AR) ou `WHATSAPP_VERIFY_TOKEN`.
- `POST /api/webhooks/whatsapp` — exige `X-Hub-Signature-256` válido, conferido por número: a chave secreta de uma
  conta só libera os eventos do `phone_number_id` dela, e `WHATSAPP_APP_SECRET` só os de número sem conta (o resto do
  corpo é ignorado; nenhuma chave confere → 403). Mensagem recebida → vai para o lead da AR do número que
  recebeu (com vários leads no número, o que recebeu o último WhatsApp por esse número; status "Respondeu", cancela a
  cadência; a mesma
  mensagem mandada de novo pela Meta entra uma vez só); "SAIR/PARAR/CANCELAR..." → opt-out só na AR do número
  (desde 05/12/2026), menos em
  resposta a um aviso de renovação que saiu por esse número (para só aquela renovação, sem opt-out, como o botão
  "Parar avisos"). Status `sent/delivered/read/failed` atualizam a mensagem
  enviada da marca do número. Detalhes em [whatsapp-oficial.md](whatsapp-oficial.md).

## Variáveis dos templates

`{{nome}}` (primeiro nome do responsável), `{{empresa}}`, `{{cidade}}`, `{{estado}}`, `{{especialidade}}`,
`{{vendedor}}`, `{{comissao}}`, `{{link_parceria}}`. Sem nome conhecido, "Olá, {{nome}}!" vira "Olá!".

## Formatos

- Importação de leads e de certificados: ver `instalacao.md` (seção 8) e a tela de Vencimentos.
- Exportação CSV: separador `;`, UTF-8 com BOM (abre direto no Excel). Excel: `.xlsx` com cabeçalho fixo. PDF: A4 paisagem.
  Texto que começa com `=`, `+`, `-`, `@`, tabulação ou retorno de carro sai como texto, nunca como fórmula: no CSV
  com um apóstrofo na frente, no Excel numa célula do tipo texto (`planilhas._parece_formula`, revisão de 04/12/2026:
  o nome de um cliente indicado pelo portal virava uma fórmula ativa). Números e datas continuam números e datas.
