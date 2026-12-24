# LGPD e segurança no sistema

Este documento descreve o que o sistema faz. Não substitui a orientação de um advogado ou do encarregado
de dados (DPO) da MS.

| Exigência | Como o sistema atende |
|---|---|
| Minimização | Campos voltados a dados **empresariais** públicos (escritório, CNPJ, site, telefone comercial). Sócios só a partir de dados públicos da Receita: da base importada fica só o nome e o cargo do responsável (sócio-administrador ou equivalente) e a quantidade de sócios, sem CPF, idade nem os demais sócios. A IA não recebe o telefone nem o e-mail do cadastro. Os textos vão como foram escritos: o site da empresa, as anotações e o histórico do lead, as nossas últimas mensagens e a resposta dele (o SDR Core: veja "SDR Core" abaixo) |
| Origem e base legal | Cada lead grava **origem**, **fonte (URL)** e **base legal** (padrão: legítimo interesse em contato B2B; editável) |
| Consentimento | Indicações do portal exigem confirmação de que o cliente autorizou o contato |
| Opt-out | Um clique na ficha/agenda; automático com "SAIR" no WhatsApp (só na marca do número que recebeu, desde 05/12/2026); e-mails com rodapé e `List-Unsubscribe`. Opt-out cancela tarefas e bloqueia novas mensagens e campanhas |
| Histórico de tratamento | Tabela `historico` por lead (contatos, mudanças, IA, LGPD) + `logs` de auditoria (quem, quando, IP) |
| Direito de exclusão | "Excluir dados (LGPD)" anonimiza o lead e guarda só as chaves mínimas para **não contatar de novo**. Saem junto as conversas da equipe com o SDR Core que consultaram o lead |
| Retenção | "Aplicar retenção agora" (Configurações > LGPD e dados; não roda sozinha) anonimiza os leads encerrados/opt-out sem movimento há N dias: só os da marca da tela (fora das marcas, os da MS), com o prazo dela (`dias_retencao_perdidos`, padrão 365; 0 = sem prazo). Conversas com o SDR Core: 90 dias sem movimento (`agente.DIAS_GUARDA`) |
| Controle de acesso | Papéis com permissões por ação e alcance (tudo/equipe/próprios), exceções por pessoa com registro, módulos; vendedor vê só os próprios dados; parceiro só a própria carteira (`docs/permissoes.md`) |
| Segurança | Senha com hash PBKDF2, troca obrigatória da senha recebida do administrador no primeiro login, verificação em 2 etapas para administrador e gestor, chave Pix criptografada, sessão com expiração, CSRF, limite de tentativas, consultas parametrizadas (sem SQL injection), cabeçalhos de segurança, HTTPS em produção |
| Anti-spam | Sem disparo em massa; limite diário por canal; intervalo mínimo por lead; WhatsApp oficial só com templates aprovados |

## SDR Core, o agente do balão (23/12/2026)

As opções prontas são respondidas pelo próprio sistema: nada sai dele. Só a pergunta escrita vai para a IA (Anthropic,
pela API, com a IA ligada pelo Admin Master). O que vai junto:

- a pergunta como a pessoa escreveu e as últimas da mesma conversa, com as respostas;
- o primeiro nome e o papel de quem pergunta, a tela, o lead ou a campanha abertos;
- o texto da marca (apresentação, parceria, comissão, respostas prontas e instruções do administrador);
- o que o agente consultou para responder: nome da empresa e do responsável, cidade, situação e nota do lead, anotações
  da equipe, mensagens dos envios, as 12 últimas da conversa de WhatsApp com o lead (só dos números que a pessoa vê em
  Conversas; foto, áudio e arquivo não vão), números das campanhas, produtos e preços, e os clientes com certificado
  vencendo. Num e-CPF, o cliente é uma pessoa: o nome dela vai;
- os nomes da equipe que estão nessas consultas: o responsável pelo lead, o dono da campanha, o número de WhatsApp de quem
  pergunta (costuma ter o nome da pessoa) e quem assina as campanhas de Empresas novas.

**Não vão** telefone, e-mail nem CPF (`agente_ferramentas.limpo` e `nome_limpo`, `util.tirar_contatos`), nem de dentro
dos textos livres. O que a própria pessoa escrever na pergunta vai como está.

- **Quem vê:** cada pessoa, só as próprias conversas, e só na marca em que foram feitas. A consulta segue a permissão e
  o alcance das telas (`docs/ia-sdr.md`, "SDR Core").
- **Quanto tempo fica aqui:** 90 dias sem movimento; a pessoa apaga antes, se quiser. Não vão na exportação dos dados da
  marca (são de quem escreveu) e saem quando a marca é apagada.
- **Na Anthropic:** o que vai pela API não é usado para treinar modelos sem autorização expressa de quem é dono da
  conta. O modelo usado (Claude Opus 5.6) exige que ela guarde os pedidos por 30 dias. Conferido em 23/12/2026 em
  <https://platform.claude.com/docs/en/manage-claude/api-and-data-retention>.

Dados de demonstração são fictícios (domínio `.example`, DDD inexistente) e podem ser apagados em um clique.
