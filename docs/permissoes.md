# Permissões em camadas

Código: `app/autorizacao.py` (regras), `app/rotas/permissoes.py` + `templates/permissoes.html` (tela), testes em
`testes/test_permissoes.py`. Manual da usuária: `LEIAME.md` > Perfis de acesso > Permissões.

## Por que este desenho

A MS é **uma empresa só**. O modelo Plataforma > White Label > Tenant > Unidade **não** foi criado: deixaria cada
consulta e cada tela mais complicada sem ganho hoje. O que existe é a camada de **Equipes** (unidades), opcional.
Como **todo** acesso passa por um ponto só (`autorizacao.pode`/`filtrar`/`exige`), acrescentar empresas no futuro é
uma mudança localizada: uma coluna `empresa_id` nos registros e mais uma condição em `filtrar` e `dono_de`.

## Camadas

| Camada | Onde fica | O que faz |
|---|---|---|
| Papel | `papeis` + `permissoes_papel` | Conjunto de permissões, cada uma com um alcance. 5 papéis do sistema (código = perfil) + papéis criados na tela (código `p_...`, copiados de gestor/funcionário/vendedor) |
| Permissão | `autorizacao.CATALOGO` | Ação no padrão `recurso.acao` (ex.: `leads.exportar`, `usuarios.gerenciar`) |
| Alcance | coluna `escopo` | `tudo`, `abaixo` (a pessoa e quem tem papel de nível menor, na mesma AR), `equipe` (dono na mesma equipe; sem equipe = próprios) ou `proprios` — só nas permissões marcadas `com_escopo` |
| Exceção | `excecoes_permissao` | PERMITIR ou NEGAR para uma pessoa, com alcance, prazo (`ate`) e motivo |
| Módulo | `configuracoes_ar` da AR; sem valor próprio, `configuracoes` da plataforma (`mostrar_vendas`, `mostrar_agenda`, `modulo_*`) | Liga/desliga partes inteiras de cada AR (só o Admin Master muda; ver "Módulos de cada AR") |

**Ordem de decisão:** módulo desligado → NEGAR do usuário → PERMITIR do usuário → papel → nega.

Regras fixas de segurança:
- **Admin master** (`Usuario.master`; pedido de `<responsável>` em 13/11/2026, depois de validar a escalada de privilégio):
  quem fez o primeiro acesso (na MS, `<dono do sistema>`; `autorizacao.garantir_master` marca o administrador ativo mais
  antigo se faltar). Só ele cria ou promove administradores e dá papéis/permissões de administração (`SENSIVEIS`);
  o cadastro, a senha, o 2FA e as permissões dele só ele altera; os de outro administrador (ou de quem tem poder de
  administração), só o master (`motivo_para_nao_alterar`, `motivo_para_nao_dar_papel`). Ninguém muda o próprio papel,
  as próprias exceções, o próprio papel em Permissões, a própria equipe nem se desativa.
- Compartilhar WhatsApp/e-mail de outra pessoa (`motivo_para_nao_compartilhar`): quem não é o dono (nem o master)
  não se inclui, não libera para toda a equipe e não mexe nos de administradores.
- `testes/test_escalada_de_privilegio.py`: gestor, funcionário, vendedor e parceiro tentam virar admin (403 em tudo);
  admin comum tenta tomar a conta do master; gestor com "Criar e editar usuários" tenta se promover; gestor tenta se
  compartilhar o WhatsApp de um admin.
- O papel **Administrador** tem sempre tudo e não é editável; `permissoes.gerenciar` não aceita NEGAR (ninguém tranca
  o sistema).
- Papel **do sistema** (como a cadência e o modelo da plataforma) vale para todas as marcas: só o Admin Master muda, e só
  fora delas (`motivo_para_nao_mudar`; dentro de uma, a tela mostra o motivo no lugar do botão de salvar). As linhas de
  `permissoes_papel` são sempre da marca do papel (`isolamento.DO_PAI`; vazio = da plataforma).
- **Parceiro** só recebe permissões do portal; a equipe nunca recebe `portal.usar` (vale mesmo se alguém gravar uma
  exceção direto no banco).
- Quem tiver `configuracoes.alterar`, `usuarios.gerenciar` ou `permissoes.gerenciar` (pelo papel ou exceção) precisa da
  verificação em 2 etapas (`dois_fatores.precisa`).
- `usuarios.perfil` continua sendo o **tipo base** (decide portal × equipe e 2FA); `papel_id` só é usado por papéis
  criados na tela.

- `oportunidades.ver` não tem alcance desde 16/11/2026 (pedido de `<responsável>`: "deixe aberto para toda equipe ver"): quem
  tem a permissão vê e atende todas as oportunidades da AR. A ficha do lead continua no alcance de `leads.ver` e o
  "Assumir lead" da ficha no de `leads.editar`.

## Módulos de cada AR

Os módulos (`autorizacao.MODULOS`: Vendas, Agenda, IA SDR, Prospecção, Assertiva, Conversas, IA Comercial, SDR Core,
Portal e E-mail em HTML) ligam e desligam partes inteiras: desligado, as permissões do módulo somem (o menu e as rotas fecham).
Quem abre uma tela de módulo desligado lê quem liga e onde (`mensagem_sem_permissao`: "Quem liga é o admin master, em
Painel master > Módulos de cada AR"; fora de uma AR, "em Permissões > Módulos (padrão da plataforma)"; até 19/11/2026
mandava todos para Permissões > Módulos, aba que só o master vê). Cada AR tem os seus e só o Admin Master muda: em
**Painel master > Módulos de cada AR** (`POST /master/ar/{id}/modulos`) ou em Permissões > Módulos estando dentro da
AR (fora de uma AR, essa tela muda o padrão da plataforma). A AR sem valor próprio usa o da plataforma; sem nenhum, o
de `config.CONFIG_PADRAO` (Vendas, Agenda e E-mail em HTML começam desligados; os outros, ligados).

**Módulo novo:** entrada em `autorizacao.MODULOS`, a chave em `banco.CHAVES_DA_AR` **e** em `banco.CHAVES_SO_MASTER`
e, se começar desligado, o "0" em `config.CONFIG_PADRAO`. Fora das duas listas, o Painel master grava na plataforma e o
que o master faz numa AR vale para todas: aconteceu com a Assertiva até 19/11/2026 (no banco de produção nenhuma AR
nem a plataforma tinham valor gravado, então não houve nada a limpar). Teste: `testes/test_modulos_por_ar.py` (toda
chave de módulo nas duas listas; desligar a Assertiva do Grupo Certy não muda a MS nem a plataforma, o painel mostra
cada AR com o seu estado, e o menu "Consulta Assertiva" e a permissão `assertiva.consultar` somem só no Grupo Certy,
com o aviso apontando o Painel master).

## Hierarquia (17/11/2026)

Pedido de `<responsável>`: "quero que quem for acima veja as coisas de quem está abaixo". O nível vem do tipo base do papel
(`autorizacao.NIVEIS`: administrador 4 > gestor 3 > funcionário 2 > vendedor 1 > parceiro 0; papel criado na tela = o
nível do papel de que foi copiado; o admin master fica acima de todos). O alcance `abaixo` ("Eu e quem está abaixo")
alcança os registros da própria pessoa e os de quem tem nível menor, na mesma AR, inclusive de quem já saiu
(`autorizacao.ids_abaixo`). Colegas do mesmo nível não se veem; quem está abaixo não vê o de quem está acima.

| Papel | Alcance padrão nas permissões com alcance |
|---|---|
| Administrador | `tudo` (vê tudo da AR) |
| Gestor | `abaixo` em todas: vê e cuida do que é dele e de quem está abaixo (não do que é do administrador) |
| Funcionário | `abaixo` nas de ver/exportar (`autorizacao.so_ver`), `proprios` nas de mexer (editar, enviar, aprovar) |
| Vendedor | `proprios` |

`autorizacao._aplicar_hierarquia` trocou uma vez só (config `permissoes_hierarquia`) os papéis Gestor e Funcionário
do sistema que ainda estavam no padrão antigo (`tudo` e `proprios`); o que o administrador tinha mudado à mão ficou.
Os filtros "de quem" das telas (Campanhas, Minha fila, Leads, Pipeline, Agenda, Dashboard) aparecem para quem alcança
outras pessoas (`autorizacao.escolhe_de_quem`) e listam só elas (`autorizacao.pessoas_visiveis`). Elas abrem no
que é da própria pessoa ("Só as minhas"). Lista de Campanhas vazia para quem alcança outras pessoas: o aviso diz quantas
campanhas a equipe tem (não arquivadas, sem as da Renovação para quem abre a tela Renovação, `_sem_as_da_renovacao`) e
leva a elas pelo botão "Ver as campanhas da equipe" (`?ver=todas&de=todos`; `rotas/sdr.lista_campanhas`, `da_equipe`).
Pedido de `<responsável>` em 26/11/2026: o usuário novo de uma pessoa do Grupo Certy abriu em "Só as minhas", ainda sem campanhas,
trocou a pessoa com a aba "Arquivadas" aberta e achou que não via as da equipe. Teste:
`test_hierarquia.test_lista_vazia_leva_as_campanhas_da_equipe`.

**Leads: ver é uma coisa, mexer é outra.** A ficha do lead abre no alcance de `leads.ver`; tudo o que mexe no lead
confere o alcance de `leads.editar` **naquele lead** (`rotas/leads._lead`, padrão `leads.editar`): salvar, mudar o
status (também arrastando no Pipeline), qualificar, próximo passo, buscar dados públicos, registrar contato, resposta,
nota ou tarefa, converter em parceiro, opt-out, liberar para a base, excluir os dados (LGPD: `leads.excluir`, que não tem
alcance, mais o alcance de `leads.editar` no lead), copiar/registrar mensagem e enviar pela integração. As ações em lote
da lista (`/leads/acoes`) deixam de fora os leads que a pessoa só vê e avisam quantos ficaram de fora. Quem só vê o lead
(ex.: o funcionário, no lead de um vendedor) não vê os botões de mexer na ficha e lê "Você pode ver este lead, mas não
mexer nele"; no Pipeline e no "Copiar mensagem", o aviso diz o mesmo. Até a revisão de 04/12/2026 essas rotas
conferiam só o `leads.ver`, e o funcionário mudava o status, convertia, registrava opt-out e mandava mensagem nos leads
dos vendedores. Teste: `testes/test_revisao_sdr_c1.py`.

**Renovação e Empresas novas** valem para a AR toda (planilha da certificadora, busca paga na CNPJá), cada marca com a sua
configuração. As Empresas novas (tela, busca automática, textos da marca, "Buscar agora") exigem `campanhas.configurar`
na marca; a chave da CNPJá, que é da plataforma, só o Admin Master troca. A **Renovação tem grupo próprio** desde
26/11/2026 (pedido de `<responsável>`: "o módulo de renovação não está aparecendo" nas Exceções por pessoa; antes vinha
dentro de `campanhas.configurar`, e dar a Renovação a alguém dava também a busca paga): `renovacao.ver` abre a tela
e `renovacao.gerenciar` mexe nela (planilha, "Montar", teste, textos, configurações e a situação dos
certificados). As três são de administrador e gestor por padrão. A separação (`autorizacao._separar_renovacao`, uma
vez só, config `permissoes_renovacao_separada`) deu as duas novas a cada papel que tinha `campanhas.configurar`, com
o mesmo alcance, tirou dos que não tinham e copiou as exceções: ninguém ganhou nem perdeu acesso. Teste:
`testes/test_renovacao_permissoes.py`. As campanhas dessas telas seguem a hierarquia (`campanhas.ver`) e o
APROVAR só aparece para quem pode aprovar aquela campanha. Quem não configura vê as campanhas de renovação que alcança na
lista de Campanhas. Teste: `testes/test_hierarquia.py`.

## Padrões (migração sem ninguém ganhar nem perder acesso)

O campo `padrao` de cada permissão reproduz o acesso de antes: `A` = só administrador, `G` = administrador e gestor,
`F` = + Funcionário MS, `E` = toda a equipe, `P` = parceiro. Administrador recebe `tudo`; desde a hierarquia de
17/11/2026 o gestor recebe `abaixo`, o funcionário `abaixo` nas de ver e `proprios` nas de mexer, e o vendedor
`proprios` nas permissões com alcance. `autorizacao.preparar` (chamado por `banco.criar_tabelas`)
cria os papéis que faltam e, para cada permissão **nova** do catálogo (ainda fora de `permissoes_conhecidas`), dá o
padrão do perfil base — nunca desfaz o que o administrador escolheu. O catálogo entra na versão do esquema, então a
nuvem prepara o banco de novo quando uma permissão nova aparece. Mudar o `padrao` de uma permissão que os papéis já
conhecem não chega a eles sozinho: precisa de um ajuste de uma vez só, guardado por uma configuração, como
`_aplicar_hierarquia` (`permissoes_hierarquia`, 17/11/2026) e `_liberar_apagar_conversa`
(`permissoes_apagar_conversa_todos`, 25/11/2026: "Apagar conversa" de administrador e gestor para a equipe toda).

## Como proteger uma rota nova

1. Acrescente a permissão em `CATALOGO` (grupo, nome, `com_escopo`, `modulo`, `padrao`).
2. Na rota: `usuario: Usuario = Depends(exige("recurso.acao"))`.
3. Registro com dono: `autorizacao.garantir(usuario, "recurso.acao", obj)` (404 se não alcança). Novo tipo de registro:
   ensine o dono em `dono_de`.
4. Listas, relatórios e exportações: `autorizacao.filtrar(consulta, usuario, "recurso.acao", Modelo.coluna_dono)`.
5. Botões nas telas: `{% if pode('recurso.acao') %}` (e `ve_tudo_em('...')` para filtros "de todos"). É só conforto: a
   rota confere de novo.
6. Menu: `web.PERMISSAO_DO_MENU`.
7. O teste `test_toda_rota_da_equipe_confere_permissao` falha se uma rota ficar sem porteiro (`exige(...)` ou
   `usuario_logado`; só a tela `/trocar-senha` usa `usuario_para_trocar_senha`, que deixa entrar quem está com a senha
   provisória). Com a senha provisória, `usuario_logado` manda toda rota para `/trocar-senha` antes de olhar a permissão.

## Donos de cada registro (`dono_de`)

| Registro | Dono |
|---|---|
| Lead, Parceiro, Venda | `vendedor_id` |
| Cliente, Certificado | vendedor do parceiro (sem parceiro = sem dono; vencimentos sem parceiro aparecem para todos, como antes). Os certificados da planilha da Renovação (`origem` "planilha", sem parceiro) ficam só na tela Renovação: as telas do módulo Vendas (Vencimentos e a mudança de situação, exportação, quadro do Dashboard, renovação pela venda) não os mostram nem mexem neles (`vendas_servico.certificados_visiveis` e `sem_os_da_renovacao`, revisão de 04/12/2026) |
| Campanha, Busca | `usuario_id` |
| Tarefa | `usuario_id` ou o vendedor do lead. A do certificado que vai vencer e a do cliente indicado no Portal nascem com o vendedor do parceiro ou, sem ele, com um administrador da marca, um gestor dela ou o Admin Master, nesta ordem (`vendas_servico.responsavel_padrao`); a que ficou pendente com quem saiu ou é de outra marca passa para essa pessoa |
| Oportunidade | vendedor do lead (sem vendedor = qualquer um da equipe pode assumir, como antes) |

Os números do Dashboard, relatórios e IA Comercial usam o alcance de `painel.ver` (`metricas.NUMEROS`). A exceção é a
lista de certificados da IA Comercial ("Quais clientes precisam renovar?", que vai também para a pergunta livre): os
do módulo Vendas com o alcance da tela Vencimentos (`vencimentos.ver`) e os da Renovação só para quem tem
`renovacao.ver`; sem nenhuma das duas, a resposta diz que a pessoa não tem acesso (até a revisão de 04/12/2026 a lista
ia inteira para qualquer um com `ia.usar`). O SDR Core, o agente do balão (23/12/2026), segue a tela de cada dado: a
consulta de leads exige `leads.ver`, a de campanhas `campanhas.ver`, a das vagas de envio `campanhas.criar` ou
`campanhas.configurar` (as telas com os quadros de vagas), e assim por diante, com o mesmo alcance
(`agente_ferramentas.FERRAMENTAS`; "SDR Core" em `docs/ia-sdr.md`). `agente.usar` só abre o balão e a tela dele, e nasce para
a equipe toda, também nos papéis que as marcas criaram; `agente.configurar` (nome, saudação e instruções da marca) nasce só do
Administrador. `inteligencia.aprovar` (24/12/2026; administrador e gestor) aprova ou recusa o que a marca aprendeu e aceita o
que o sistema recomenda; quem só tem `inteligencia.ver` lê. "Dividir com as outras marcas" pede `configuracoes.alterar`. A
**memória do lead** segue a ficha (`leads.ver`) e as Oportunidades (`oportunidades.ver`); corrigir e pedir a leitura pedem
`leads.editar` naquele lead, e o que passou só por um número de WhatsApp que a pessoa não abre fica escondido dela
(`memoria.visoes`). O quadro "Certificados vencendo" do Dashboard segue a tela Vencimentos. E-mail e
WhatsApp continuam com as regras de dono/compartilhamento de `contas_email.py` e `conexoes.py`; o "gerenciar de
todos" e o "compartilhar de todos" viraram `email.gerenciar_todas`/`email.compartilhar_todas` e
`whatsapp.gerenciar_todos`/`whatsapp.compartilhar_todos`. As regras de envio do WhatsApp Leads (pausas, limite por dia,
horário e palavras de SAIR; `whatsapp.regras`) são uma só para os números de todas as marcas: só o Admin Master muda;
os outros administradores veem as regras sem poder mudar (`rotas/whatsapp.comando_whatsapp`; até a revisão de
04/12/2026 o administrador de qualquer marca mudava). Ter mais de um número também é só dele (`conexoes.pode_adicionar`,
23/12/2026). `campanhas.whatsapp_sozinho` (só admin) liga o WhatsApp
que sai sozinho depois da aprovação numa campanha de parceiros. `email.outro_dominio` (admin e gestor) libera cadastrar o
próprio e-mail em outro domínio/servidor (ver `docs/configuracao.md`); é conferida a cada envio.

## Furos fechados com esta mudança

- `POST /clientes/{id}`: editava cliente de outro vendedor e ligava a qualquer parceiro.
- `POST /vencimentos/{id}/status`: mudava a situação de qualquer certificado.
- `GET /exportar/vencimentos.*`: exportava todos os certificados para qualquer perfil.
- `POST /vendas/nova`: aceitava cliente, parceiro e certificado de outro vendedor; a tela listava os clientes de todos.
- `POST /leads/{id}/agendar`: marcava reunião em lead de outro vendedor.
- Módulos Vendas e Agenda desligados só sumiam do menu; agora a rota também fica bloqueada.

## Tela (Configurações > Pessoas e acesso, `permissoes.gerenciar`)

Desde 15/11/2026 as telas de Permissões ficam dentro das Configurações (moldura `templates/_configuracoes.html`, menu de
seções à esquerda; cada rota passa `secao`). No menu de cima do sistema, "Permissões", "WhatsApp" e "E-mail" só aparecem
para quem não vê as Configurações (`web.DENTRO_DAS_CONFIGURACOES`); para essa pessoa a moldura mostra só a tela, sem o
menu das Configurações (`self.config()` em `_configuracoes.html`). Papéis: grupos de permissões que abrem e fecham (`.grupo-permissao`). Exceções: a lista de
pessoas separada por marca (`permissoes._pessoas_por_ar`). Configurações > Usuários: um quadro por marca
(`admin._grupos_de_usuarios`); a pessoa nova criada pelo Admin Master fora das ARs vai para a marca do quadro (`ar`),
e equipe, parceiro e papel precisam ser da mesma marca (`salvar_usuario`). O e-mail é único no sistema todo: o de
uma pessoa de outra marca é recusado com o aviso "Este e-mail já é usado no sistema. Fale com o suporte da
plataforma.", sem dizer a marca (até a revisão de 04/12/2026 dava erro 500). Testes: `testes/test_usuarios_por_marca.py`
e `testes/test_revisao_sdr_c2.py`.

- `GET /permissoes?aba=papeis&papel=<codigo>` · `POST /permissoes/papel/{id}` (campos `p__<permissao>` = alcance ou
  `tudo`) · `POST /permissoes/papel/novo` (`nome`, `copiar_de`) · `POST /permissoes/papel/{id}/excluir`
- `GET /permissoes?aba=usuarios&pessoa=<id>` (exceções + acesso real) · `POST /permissoes/excecao` · `POST
  /permissoes/excecao/{id}/remover`
- `GET /permissoes?aba=equipes` · `POST /permissoes/equipes/{id}` (0 = nova; `excluir=1`)
- `GET /permissoes?aba=modulos` · `POST /permissoes/modulos` (`m__<modulo>=on`)

Toda gravação vai para o Registro de atividades (`alterou_papel`, `criou_papel`, `excecao_permissao`, ...).
