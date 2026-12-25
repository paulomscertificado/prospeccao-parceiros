# LGPD e segurança no sistema

Este documento descreve o que o sistema faz. Não substitui a orientação de um advogado ou do encarregado
de dados (DPO) da MS.

| Exigência | Como o sistema atende |
|---|---|
| Minimização | Campos voltados a dados **empresariais** públicos (escritório, CNPJ, site, telefone comercial). Sócios só a partir de dados públicos da Receita: da base importada fica só o nome e o cargo do responsável (sócio-administrador ou equivalente) e a quantidade de sócios, sem CPF, idade nem os demais sócios. A IA não recebe o telefone nem o e-mail do cadastro. Os textos vão como foram escritos: o site da empresa, as anotações e o histórico do lead, as nossas últimas mensagens e a resposta dele (o SDR Core e a memória dos leads: veja abaixo) |
| Origem e base legal | Cada lead grava **origem**, **fonte (URL)** e **base legal** (padrão: legítimo interesse em contato B2B; editável) |
| Consentimento | Indicações do portal exigem confirmação de que o cliente autorizou o contato |
| Opt-out | Um clique na ficha/agenda; automático com "SAIR" e os outros pedidos claros, no WhatsApp (só na marca do número que recebeu, desde 05/12/2026) e na resposta por e-mail (`docs/ia-sdr.md`, "Pedido para sair"): na dúvida, uma pessoa lê; e-mails com rodapé e `List-Unsubscribe`. Opt-out cancela tarefas e bloqueia novas mensagens e campanhas |
| Histórico de tratamento | Tabela `historico` por lead (contatos, mudanças, IA, LGPD) + `logs` de auditoria (quem, quando, IP) |
| Direito de exclusão | "Excluir dados (LGPD)" anonimiza o lead e guarda só as chaves mínimas para **não contatar de novo**. Saem junto as conversas da equipe com o SDR Core que consultaram o lead, a memória dele (`memorias_lead`), os sinais da nota e o que o retorno combinado dizia. **Apagar conversa** (tela Conversas) apaga também o que a IA tirou dela |
| Retenção | "Aplicar retenção agora" (Configurações > LGPD e dados; não roda sozinha) anonimiza os leads encerrados/opt-out sem movimento há N dias: só os da marca da tela (fora das marcas, os da MS), com o prazo dela (`dias_retencao_perdidos`, padrão 365; 0 = sem prazo). O lead com um retorno combinado para a frente espera. Conversas com o SDR Core: 90 dias sem movimento (`agente.DIAS_GUARDA`). Memória do lead que não escreve mais: sai com a cópia das conversas (`guarda_conversas_meses`) |
| Controle de acesso | Papéis com permissões por ação e alcance (tudo/equipe/próprios), exceções por pessoa com registro, módulos; vendedor vê só os próprios dados; parceiro só a própria carteira (`docs/permissoes.md`) |
| Segurança | Senha com hash PBKDF2, troca obrigatória da senha recebida do administrador no primeiro login, verificação em 2 etapas para administrador e gestor, chave Pix criptografada, sessão com expiração, CSRF, limite de tentativas, consultas parametrizadas (sem SQL injection), cabeçalhos de segurança, HTTPS em produção |
| Anti-spam | Sem disparo em massa; limite diário por canal; intervalo mínimo por lead; WhatsApp oficial só com templates aprovados |

## SDR Core, o agente do balão (23/12/2026)

As opções prontas são respondidas pelo próprio sistema: nada sai dele. A pergunta escrita vai para a IA (Anthropic, pela
API, com a IA ligada pelo Admin Master). O que vai junto:

- a pergunta como a pessoa escreveu e as últimas da mesma conversa, com as respostas;
- o primeiro nome e o papel de quem pergunta, a tela, o lead ou a campanha abertos;
- o texto da marca (apresentação, parceria, comissão, respostas prontas e instruções do administrador);
- as notas (👍 e 👎) que a pessoa deu às respostas dessa conversa, e o que a marca aprendeu e aprovou (frases e números, sem
  dado de ninguém);
- o que o agente consultou para responder: nome da empresa e do responsável, cidade, situação e nota do lead, a memória
  dele, anotações da equipe, mensagens dos envios, as 12 últimas da conversa de WhatsApp com o lead (só dos números que a
  pessoa vê em Conversas; foto, áudio e arquivo não vão), números das campanhas, produtos e preços, e os clientes com
  certificado vencendo. Num e-CPF, o cliente é uma pessoa: o nome dela vai;
- os nomes da equipe que estão nessas consultas: o responsável pelo lead, o dono da campanha, o número de WhatsApp de quem
  pergunta (costuma ter o nome da pessoa) e quem assina as campanhas de Empresas novas.

**Não vão** telefone, e-mail nem CPF (`agente_ferramentas.limpo` e `nome_limpo`, `util.tirar_contatos`), nem de dentro
dos textos livres. O que a própria pessoa escrever na pergunta vai como está.

- **Quem vê:** cada pessoa, só as próprias conversas, e só na marca em que foram feitas. A consulta segue a permissão e
  o alcance das telas (`docs/ia-sdr.md`, "SDR Core").
- **Quanto tempo fica aqui:** 90 dias sem movimento; a pessoa apaga antes, se quiser. As conversas e as notas não vão na
  exportação dos dados da marca (são de quem escreveu) e saem quando a marca é apagada.
- **Na Anthropic:** o que vai pela API não é usado para treinar modelos sem autorização expressa de quem é dono da
  conta. O modelo usado (Claude Opus 5.6) exige que ela guarde os pedidos por 30 dias. Conferido em 23/12/2026 em
  <https://platform.claude.com/docs/en/manage-claude/api-and-data-retention>.

## Memória dos leads (24/12/2026)

Nas marcas com o SDR Core ligado, a IA lê a conversa de cada lead uns minutos depois que ele escreve e guarda um resumo
para a equipe (`app/memoria.py`; `LEIAME.md`, "Memória dos leads"). Aqui não é só a pergunta que sai do sistema: vai a
conversa.

- **Vai:** as últimas mensagens (até 60) entre a marca e o lead, por qualquer canal, também as que a equipe escreveu no
  celular; as últimas anotações da equipe na ficha (até 5, dos últimos 90 dias) e as observações do cadastro; o nome da
  empresa e do responsável, o cargo, a cidade, o segmento, os certificados dele com a marca (tipo e vencimento) e a campanha
  que ele recebeu.
- **Não vai:** telefone, e-mail, CPF, senha, PIN e PUK (`limpo` e `_sem_senhas`); a anotação que tem senha; foto, áudio e
  arquivo aparecem só como "[áudio]"; a cópia da conversa do WhatsApp, quando o telefone é de dois leads da marca (não dá
  para saber de quem ela é); e nada de quem pediu para sair.
- **O que fica guardado:** o resumo, o nome de quem responde, o que ele contou sobre a empresa e o que quer, as objeções e
  a próxima ação. O que ele contou e as objeções levam a frase dele que comprova; sem frase, não entram. A IA é instruída
  a não anotar vida pessoal, saúde, religião, política nem família.
- **Quem vê:** quem abre a ficha do lead ou as respostas da equipe. O que passou só por um número de WhatsApp que a pessoa
  não abre, ela não vê (`memoria.visoes`). A equipe corrige ou apaga na ficha.
- **Desligar:** o Admin Master põe 0 em "Conversas de leads que a IA lê por dia" (Análise > SDR Core > Configurar o agente,
  dentro da marca), ou desliga o módulo.
- **Na exportação da marca** a memória vai com os leads. Na Anthropic vale o mesmo do balão, acima.

## O que o sistema aprende (24/12/2026)

As contas da tela Inteligência (`app/aprendizado.py`) rodam no próprio servidor, sem IA, e guardam números, códigos e nomes
da própria marca (campanha, segmento, cadência, pergunta final e os produtos mais citados): nenhuma mensagem nem dado de um
lead. Cada marca vê só o que é dela. Um aprendizado só chega às outras se o administrador ligar **Dividir com as outras
marcas** (começa desligado) e o Admin Master recomendar: vai uma frase pronta, escrita pelo sistema, sem os números e sem dizer
de quem veio. As notas da equipe às respostas do agente aparecem só somadas.

Dados de demonstração são fictícios (domínio `.example`, DDD inexistente) e podem ser apagados em um clique.
