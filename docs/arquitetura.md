# Arquitetura

## Decisões técnicas

| Tema | Escolha | Motivo |
|---|---|---|
| Linguagem / backend | Python 3.12 + **FastAPI** | Mesmo padrão do sistema `whatsapp-leads`; o computador da MS tem Python (não tem Node); um processo só |
| Banco | **SQLAlchemy 2** · SQLite local · **PostgreSQL** em produção | Troca por `DATABASE_URL`, sem mudar código. Contas dos indicadores feitas em Python para funcionar igual nos dois |
| Telas | HTML no servidor (**Jinja2**) + JS simples + **Chart.js** (CDN) | Sem etapa de build, rápido, responsivo, fácil de manter |
| Autenticação | Sessão assinada (cookie `ms_sessao`), PBKDF2-SHA256 310 mil iterações, CSRF, limite de tentativas; verificação em 2 etapas (TOTP) para admin/gestor | Equivalente ao Auth.js, sem dependência extra (QR code com `segno`) |
| IA | Claude via biblioteca `anthropic`, saída em JSON com esquema | Respostas estruturadas e confiáveis; fallback por regras |
| Integrações | Módulos isolados em `app/integracoes/` e `app/prospeccao.py` | Cada fonte/canal entra sem mexer no resto |
| Tarefas automáticas | Laço `asyncio` a cada hora (vencimentos) + threads para buscas longas | Sem Redis/Celery no MVP |

Pensado para a escala da MS (milhares de leads, dezenas de usuários). Para dezenas de milhares de leads
ativos ou vários servidores: mover buscas e enriquecimento para uma fila (RQ/Celery) e os limitadores de
pedidos para Redis.

**Trava da entrada** (26/11/2026, pedido de `<responsável>`: uma administradora do Grupo Certy errou a senha, a entrada travou e ninguém sabia da
trava): 5 erros em 15 minutos (senha: mesmo IP + e-mail; código do celular: mesma pessoa) travam a entrada por
15 minutos (`seguranca.trava_de_entrada`, `registrar_tentativa_errada`, `zerar_tentativas`). Os erros ficam no
banco (tabela `tentativas_erradas`, só o SHA-256 da chave, sem e-mail nem IP; as de mais de 1 dia saem), iguais nos
2 processos do servidor: o limitador antigo ficava na memória de cada processo e eram até 10 erros. A tela avisa
quantas tentativas restam e, travada, a partir de que horas tentar de novo e o contato do suporte da plataforma
(`plataforma_suporte`, Configurações > Marca do Admin Master fora das ARs; `rotas/auth.mensagem_da_trava`). Testes:
`testes/test_trava_de_entrada.py`. Com um e-mail sem conta (ou de pessoa desativada), a senha é conferida contra o
resumo de uma senha que ninguém sabe (`rotas/auth.RESUMO_DE_NINGUEM`, as mesmas voltas do PBKDF2), para a resposta
levar o mesmo tempo e não revelar quais e-mails têm conta (revisão de 04/12/2026: respondia em 1/5 do tempo; teste em
`testes/test_revisao_sdr_c2.py`). A trava continua por IP + e-mail, sem trava por conta: assim um estranho não trava o
acesso de quem tem conta.

**Conexões com o banco** (23/12/2026): cada processo do site tem dois grupos, em `app/banco.py`. O `motor_das_telas`
(4 fixas e até 6 extras) dá a sessão de cada pedido (`obter_db`). O `motor` (3 fixas e até 5 extras) atende o resto:
`sessao()`, `FabricaSessao()`, as rotinas e o topo das telas, que abre a sua sessão com a da tela ainda aberta. Com um
grupo só, de 8, bastavam 8 telas no mesmo instante: cada uma segurava uma conexão e esperava a segunda, que só outra
tela parada soltaria, e em 30 segundos davam erro.

Entram 10 pedidos por vez em cada processo, um por conexão das telas (`banco._vez_do_pedido`), e os outros esperam a vez
sem segurar nada. Sem essa fila, com umas 50 telas juntas num processo, quem esperava a conexão ocupava as 40 linhas de
execução, e quem já tinha a conexão não terminava. O que mantém isso resolvido (`testes/test_muitas_telas.py`):

- quem está com uma sessão de `sessao()` ou `FabricaSessao()` aberta não abre outra: passe o `db` adiante;
- cada pedido usa uma sessão de `obter_db` só, e fica com o lugar na fila até a resposta sair. Trabalho demorado vai
  para segundo plano (`app/trabalhos.py`);
- o webhook da Meta (`api.webhook_receber`) não tem o `obter_db`, mas entra na mesma fila (`banco.vez_do_pedido`) e usa uma
  conexão das telas (`sessao(do_pedido=True)`): a resposta avisa a equipe por e-mail, e o envio abre outra sessão no meio. Até
  25/12/2026 as duas eram do mesmo grupo, e 8 respostas juntas ficavam uma esperando a outra. São 4 por vez em cada processo
  (`api.DA_META_POR_VEZ`): a IA pode levar até 90 s em cada uma, e os outros lugares ficam para as telas;
- o arquivo mandado com o `x-csrf-token` no cabeçalho é recebido inteiro numa dependência da rota, antes da fila
  (`conversas._receber_o_arquivo`, 25/12/2026). Lido dentro da função, ele segurava o lugar e a conexão até chegar, por mais
  que demorasse com a internet do celular caindo. Com o `csrf` no próprio formulário, o `verificar_csrf` já faz isso;
- quem compara o motor de uma sessão aceita os dois. O filtro por marca (`isolamento._do_sistema`) só funciona assim;
- depois de uma publicação, um processo só prepara o banco, e o outro espera a vez dele e já encontra pronto
  (`banco._um_processo_por_vez`). Nenhum atende antes disso: um `ALTER TABLE` com telas abertas para o site inteiro, porque
  cada tela lê por duas conexões e o PostgreSQL não vê que elas são da mesma;
- o PostgreSQL do servidor aceita 60 conexões: 36 do site (2 processos de 18), 10 da API de licenças do Assinador e o
  resto para as cópias e a manutenção. Antes de aumentar um grupo, refaça a conta.

**Página de uma campanha grande** (25/12/2026): o número de consultas ao banco é o mesmo com 6 ou com 400 empresas. As
empresas vêm junto com os toques (`selectinload`), quem conta as mensagens do teste é o banco
(`campanhas.mensagens_para_teste`), e o índice `ix_tarefas_da_campanha` (`banco.INDICES_PARCIAIS`, criado na publicação)
acha os toques da campanha sem percorrer a tabela. Num banco de teste, a de 400 empresas passou de 1.181 consultas e 2,4 s
para 86 e 1 s.

**O que o PostgreSQL recusa, nos testes**: o SQLite aceita um texto maior que o `String(n)` da coluna (23/12/2026) e o
caractere nulo, `\x00`, em qualquer texto (25/12/2026). O `testes/conftest.py` põe as duas conferências no banco dos testes:
o texto que o servidor não aceitaria falha no teste, e não só lá. No sistema, o caractere nulo sai do que chega de fora: da
ponte e do webhook da Meta (`util.sem_nulo`, em `rotas/api.py`) e dos e-mails (`email_imap._decodificar` e `_assunto`).

## Fluxo principal

```
Prospecção (Receita / Google / OSM)  ─┐
Importação CSV/Excel                 ─┼─► Deduplicação (CNPJ, domínio, telefone, e-mail)
Cadastro manual                      ─┘        │
                                               ▼
                         Enriquecimento (site + BrasilAPI)  →  Score automático
                                               ▼
                    Campanha = cadência aplicada → Tarefas na Agenda (mensagens personalizadas)
                                               ▼
           Vendedor copia/abre WhatsApp/e-mail (ou envia 1 pela API oficial) → histórico + limites
                                               ▼
      Resposta → cancela tentativas → análise (objeções) → Interessado → Reunião → Proposta → Negociação
                                               ▼
                       Parceiro (EM ATIVAÇÃO) → 1ª venda → ATIVO → indicações (portal)
                                               ▼
              Venda → comissão (regra do parceiro ou do produto) → certificado → alertas 90/60/30/15/7 dias (ou os da marca)
                                               ▼
                         Tarefa de renovação → nova venda (renovação) → receita recorrente
```

## Banco de dados (schema)

Definido em `app/modelos.py` e `app/base_receita.py`.

| Tabela | Para quê | Campos principais |
|---|---|---|
| `contas_email` | E-mail de envio de cada pessoa e o principal da MS (`app/contas_email.py`) | dono_id, endereco, senha_cripto, ler_respostas, ativa, compartilhada_todos/com |
| `usuarios` | Login e perfis | email (único), senha_hash, perfil (tipo base: admin/gestor/funcionario/vendedor/parceiro), papel_id (papel criado na tela; vazio = papel do sistema do perfil), equipe_id, parceiro_id, versao_sessao, senha_provisoria (troca no próximo login), totp_* e versao_2fa (2 etapas) |
| `papeis` / `permissoes_papel` | Papéis e o que cada um pode (`docs/permissoes.md`) | codigo, nome, base, sistema, permissoes_conhecidas · papel_id, permissao (`recurso.acao`), escopo (tudo/equipe/proprios) |
| `excecoes_permissao` | PERMITIR/NEGAR por usuário | usuario_id, permissao, efeito, escopo, ate, motivo, criado_por_id |
| `equipes` | Equipes (unidades) para o alcance "só a equipe" | nome |
| `leads` | Banco de leads | dados do escritório, critérios do score, status, score, potencial, origem, fonte_url, base_legal, opt_out, datas do funil (contatado_em, respondeu_em, interessado_em, reuniao_em, proposta_em, convertido_em), chaves de dedup (chave_cnpj, chave_dominio, chave_telefone, chave_whatsapp, chave_email) |
| `historico` | Linha do tempo do lead (registro de tratamento LGPD) | tipo (status, contato, resposta, nota, ia, sistema, reuniao, lgpd), canal, descrição, usuário |
| `buscas` | Execuções de "Encontrar novos parceiros" | critérios, fontes, status, contadores |
| `templates` | Mensagens com variáveis | canal, assunto, corpo, nome_meta (template aprovado na Meta) |
| `cadencias` / `passos_cadencia` | Sequências (Dia N, canal, ação, template, hora) | |
| `campanhas` | Cadência aplicada a um grupo de leads | cadencia_id, busca_id, personalizar_ia, cta e cta_b (a segunda pergunta do teste A/B), versoes (o texto do 1º contato escrito por uma pessoa, em uma ou duas versões: `app/versoes.py`) |
| `tarefas` | Agenda | tipo (prospeccao, followup, reuniao, renovacao, indicacao), lead/cliente/certificado/parceiro, canal, data, hora, ação, mensagem, status, versao (qual versão do 1º contato a empresa recebe: a ou b) |
| `mensagens` | Histórico de envios (base do limite diário e da frequência) | canal, modo (manual/api), direção, status, id_externo |
| `parceiros` | Escritórios parceiros | status (ATIVO, INATIVO, EM ATIVAÇÃO, BLOQUEADO), regra de comissão própria, chave_pix_cripto |
| `clientes` | Clientes finais (indicados) | parceiro_id, status (Indicado, Em contato, Emitido, Perdido) |
| `produtos` | Tabela de preços | preço, custo, comissão padrão (% ou R$), validade em meses |
| `vendas` | Vendas e comissões | valor, custo, comissão, comissao_paga, tipo (nova/renovacao), certificado_anterior_id (o certificado que a venda de renovação renovou: volta a Ativo se a venda for excluída; desde 04/12/2026) |
| `certificados` | Controle de vencimentos | data_vencimento, status, ultimo_alerta, parceiro_id |
| `logs` | Auditoria | usuário, ação, entidade, IP |
| `agente_conversas` / `agente_mensagens` | Conversas de cada pessoa com o SDR Core, o agente do balão (guardadas por 90 dias) | usuario_id, titulo, atualizado_em · conversa_id, papel (pessoa/agente), texto, situacao (pensando/pronta/erro), leads (os que a resposta consultou, `\|12\|45\|`: anonimizar um lead apaga essas conversas) |
| `agente_uso` | Quanto cada pessoa usou a IA do SDR Core em cada dia: base dos limites e do gasto estimado | tenant_id + usuario_id + dia (único), perguntas, tokens, custo (milionésimos de dólar) |
| `agente_notas` | 👍 e 👎 da equipe às respostas do SDR Core: só códigos, sem texto | mensagem_id (único), usuario_id, boa, motivos, pedido (a opção pronta) |
| `memorias_lead` | O que as conversas com um lead mostraram (`app/memoria.py`); uma por lead | resumo, intencao, interesse, urgencia, tom, fatos e objecoes (JSON, com a frase dele), acao, mensagem, retorno_*, numeros (os números de WhatsApp de onde saiu), lida_ate, espera_ate |
| `memoria_uso` | Conversas lidas pela IA por marca e dia: limite do dia e gasto do mês | tenant_id + dia (único), leituras, tokens, custo |
| `aprendizados` | O que os resultados da marca mostram (`app/aprendizado.py`): contas, códigos e a pergunta ou o texto da própria marca que ganhou | tenant_id + chave (único), tipo, titulo, sugestao, numeros (JSON), confianca, firme, status (novo/aprovado/recusado), vale, do_sistema |
| `configuracoes` | Regras alteráveis na tela | chave/valor (pesos do score, limites, textos) |
| `base_receita` | Escritórios de contabilidade da base aberta da Receita | cnpj, nome, CNAE, UF, município, endereço, telefones, e-mail, porte, socio_admin/socio_cargo/socios_qtd, regime (MEI/Simples) |

## Lead scoring (IA SDR)

`app/score.py`. Pesos padrão (alteráveis em Configurações > Score): aderência da categoria ao certificado 25,
relacionamento recorrente 10, clientes B2B 10, +100 clientes 10, porte 10, presença digital 10, possibilidade de
indicação 10, programa de parceiros 10, potencial de volume 10, capacidade comercial 10, interesse 20, contato
direto 5, comportamento na conversa 25 (desde 24/12/2026; sobe e desce, `score.SINAIS`: quem nunca respondeu fica em zero).
Faixas: 0–30 baixo, 31–60 médio, 61–80 alto, 81+ prioridade máxima. Fit: Muito alto, Alto, Médio, Baixo potencial ou Sem fit
(a pesquisa da IA pode definir o fit; sem IA, regras). Recalculado a cada alteração. "Salvar e recalcular" refaz a nota de
cada lead com os pesos e as faixas da marca dele (`score.recalcular_todos`).

## CRM (IA SDR)

Novo → Pesquisando → Abordagem criada → Contatado → Aguardando resposta → Respondeu → Interessado →
Humano assumiu → Reunião → Negociação → Parceiro → Parceiro ativo, ou Perdido (com motivo: sem interesse,
sem resposta, já possui parceiro, contato inválido, sem fit, opt-out). A IA trabalha até "Interessado".
Detalhes em [ia-sdr.md](ia-sdr.md).

## Segurança

- Senhas: PBKDF2-SHA256 com sal; troca de senha derruba as outras sessões (`versao_sessao`).
- Senha provisória (26/11/2026, pedido de `<responsável>`: "toda vez que ele entrar no sistema pela primeira vez, mande ele
  trocar a senha"): a senha que o administrador escolhe para outra pessoa (pessoa nova ou "Nova senha" em
  Configurações > Usuários, `rotas/admin.salvar_usuario`; a própria senha trocada ali não conta) e a do
  `redefinir_senha.py` deixam `Usuario.senha_provisoria` ligado. Com ele, `seguranca.usuario_logado` levanta
  `PrecisaTrocarSenha` em TODA rota (antes de conferir a permissão) e `main._precisa_trocar_senha` manda para
  `/trocar-senha` (303; JSON 403 em `/api/` e nas chamadas com `X-CSRF-Token`). A tela usa o porteiro
  `usuario_para_trocar_senha` (as mesmas conferências da sessão, sem o menu e sem ligar a AR) e vem depois da senha e
  do código do celular (`_depois_de_entrar`: também o "Já guardei, continuar" dos códigos de recuperação). A troca
  segue `problema_na_senha`, recusa a senha recebida, sobe `versao_sessao` (outros navegadores saem), mantém este
  dentro (`entrar`) e grava `trocou_senha_provisoria` no registro (na AR da pessoa); o login com a senha provisória
  fica no registro com "com a senha provisória". Na publicação, a coluna nasce desligada para todos e
  `banco.marcar_senhas_provisorias` (uma vez, quando a coluna nasce) liga só para quem nunca entrou (`ultimo_login`
  vazio), menos o Admin Master. Testes: `testes/test_troca_de_senha.py`.
- Verificação em 2 etapas (`app/dois_fatores.py`, `config.EXIGIR_2FA`): obrigatória para admin e gestor (e para quem
  já ligou). Depois da senha, a sessão só guarda `pendente_2fa` por 10 minutos; o acesso abre em `/login/codigo`
  (ou `/login/ativar-codigo` na 1ª vez, com QR code). TOTP de 6 dígitos, 30 s, tolera ±30 s; código já usado não
  vale (`totp_ultimo_passo`). Segredo criptografado (`totp_segredo`, Fernet); 8 códigos de recuperação guardados só
  como HMAC (`totp_recuperacao`). "Lembrar este computador" = cookie assinado `ms_aparelho` por 30 dias, invalidado
  por `versao_2fa`. Sessões sem a marca `2fa` de quem precisa voltam para o login. O admin zera em Configurações >
  Usuários (`/configuracoes/usuarios/{id}/zerar-2fa`); `redefinir_senha.py` também zera.
- `redefinir_senha.py` (o `redefinir_senha.bat`; 26/11/2026): a opção 1, "sistema na internet", entra no servidor
  (`ssh -t` com `BatchMode=yes`, o acesso do `servidor/pc/baixar_copias.py`: `SERVIDOR_IP` de `dados/agendador.txt` +
  chave `~/.ssh/ms_servidor`) e roda `servidor/redefinir_senha.sh`, que chama o mesmo programa como o usuário
  `prospeccao` com `--aqui --configuracoes /etc/prospeccao/ambiente` (as configurações do site, lidas pelo
  python-dotenv sem trocar `$NOME`; sem o arquivo ou sem `DATABASE_URL` ele para, em vez de abrir um banco vazio).
  No servidor prepara o banco como o site (`preparar_banco_na_nuvem`). `--conferir` só abre o banco (`SELECT 1`).
  Antes, a opção 1 usava o `dados/supabase.txt`: o banco antigo, de antes da mudança para o servidor (17/11/2026), e
  a senha do sistema no ar não mudava. Testes: `testes/test_redefinir_senha.py`.
- Sessão: cookie assinado, `SameSite=Lax`, `Secure` em produção, expira após 120 min sem uso.
- CSRF: token por sessão em todo formulário e no cabeçalho `X-CSRF-Token` das chamadas JSON.
- Rate limiting: 5 senhas erradas/15 min por IP+e-mail; 240 alterações/min por IP; 120 webhooks/min.
- SQL injection: só consultas parametrizadas do SQLAlchemy (nenhum SQL montado com texto).
- Criptografia: chave Pix com Fernet (`CHAVE_CRIPTOGRAFIA`).
- Cabeçalhos: `X-Frame-Options`, `nosniff`, `Referrer-Policy`, HSTS em produção. Documentação automática da API desligada.
- Endereços que o servidor abre a pedido de quem usa o sistema (revisão de 05/12/2026; `app/rede.py`): o site de um
  lead (`pesquisa.ler_site`, `prospeccao.dados_do_site` e `descobrir_site`) e o servidor de e-mail digitado em
  "Outro provedor" (`contas_email.servidor_da_internet`). O nome é procurado no DNS e TODOS os endereços que voltam
  precisam ser da internet (`ipaddress.is_global`): nada de localhost, 127.x, 10.x, 192.168.x, 169.254.x, `::1`,
  `.local`, nem um nome que aponte para o próprio servidor; nome que não existe também não conecta. Nos sites, a
  conferência é um gancho do httpx (`event_hooks=rede.SO_INTERNET`) que roda antes de cada pedido: o site, cada
  redirecionamento e o link de contato (só `http`/`https`). No e-mail, ao salvar (`rotas/email_contas._servidor_valido`)
  e de novo a cada conexão (`email_smtp.enviar`, `email_imap.ler_respostas`/`ler_devolucoes`/`testar`), porque o DNS do
  nome pode mudar depois; os servidores do Google, que o sistema preenche, não consultam o DNS, e a conta principal
  (Configurações > E-mail, só o Admin Master muda) não passa pela conferência. A leitura aceita só a porta 993 (IMAP com
  SSL), e o erro de conexão do teste da leitura mostra um texto simples (o detalhe fica no registro do servidor). A arte
  da Renovação tem a conferência dela (`renovacao.endereco_publico`: só `https` e nunca pelo número). Fica de fora a
  troca de DNS no meio de um pedido (o nome muda entre a conferência e a conexão). Testes:
  `testes/test_revisao_sdr_d2.py`.
- Rotas `async def` que falam com a rede (CNPJá, Assertiva, Meta, envio de teste, planilha da Renovação) chamam a parte
  demorada com `await run_in_threadpool(...)` (`starlette.concurrency`): chamada direta numa rota `async` parava o
  processo inteiro (as outras telas, o webhook da Meta e o relógio) até a resposta voltar. Rota nova que fala com a
  rede: `def` comum (o FastAPI já roda numa thread) ou `run_in_threadpool`. Desde 05/12/2026 (2ª rodada da revisão)
  também o "Enviar agora" da Minha fila (o e-mail sai na hora), as ações da campanha (`rotas/sdr.py`, `_acao_campanha`:
  conferir e-mails no DNS, testar, disparar, corrigir e-mail) e o webhook da Meta (`rotas/api.py`, `_receber_eventos`:
  a resposta entra na IA SDR). As telas Conversas e WhatsApp não falam com a rede ao enviar ou pedir: na nuvem só
  gravam na fila da ponte, que o WhatsApp Leads busca (`rotas/api.py`, `/api/ponte/troca`).
- Permissões em camadas em toda rota (`app/autorizacao.py`, ver `docs/permissoes.md`): papel + exceções por usuário +
  módulos; o registro é conferido pelo dono (trocar o ID no endereço dá 404) e as listas/exportações são filtradas.
- Logs de auditoria de login, exportações, importações, alterações e LGPD.
