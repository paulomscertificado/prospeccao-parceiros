// Aviso quando o sistema fica fora do ar (pedido de <responsável> em 28/11/2026: um aviso também para quando o servidor
// inteiro cair, que o próprio servidor não consegue mandar).
//
// Roda no Google (Apps Script da conta Google da MS), fora do servidor: a cada 5 minutos abre a tela de entrada do
// sistema, que também consulta o banco de dados. Se não abrir em 2 conferências seguidas (cerca de 10 minutos), manda
// um e-mail; lembra a cada 3 horas enquanto durar e avisa quando voltar. Uma queda de segundos (publicação, reinício
// da manutenção de domingo) não vira aviso.
//
// Instalar (uma vez só): escolha a função "instalar" no alto da tela e clique em Executar.
// E-mail de teste: escolha "testar" e clique em Executar. Parar: escolha "desligar" e clique em Executar.
// Código guardado em prospeccao-parceiros/servidor/aviso_google.gs; doc em docs/manutencao-servidor.md.

var SITE = "https://sistema.mscertificados.com.br";
var ENDERECO = SITE + "/login";
var AVISAR = [];             // e-mails que recebem o aviso, ex.: ["a@empresa.com.br", "b@empresa.com.br"]; vazio = o dono desta conta
var FALHAS_PARA_AVISAR = 2;  // conferências seguidas sem resposta (uma a cada 5 minutos) antes do e-mail
var LEMBRETE_HORAS = 3;
var FUSO = "America/Sao_Paulo";

function conferir() {
  var propriedades = PropertiesService.getScriptProperties();
  var estado = lerEstado_(propriedades);
  var erro = erroAoAbrir_(ENDERECO);
  if (erro && !estado.falhas) {
    // Primeira falha: tenta de novo 20 segundos depois. Já fora do ar, uma tentativa só: o Google limita o tempo que
    // o aviso pode rodar por dia, e com o servidor desligado cada tentativa espera até 1 minuto pela resposta.
    Utilities.sleep(20000);
    erro = erroAoAbrir_(ENDERECO);
  }
  var novo = proximoEstado_(estado, erro, new Date());
  if (novo.mandar) {
    enviar_(novo.mandar.assunto, novo.mandar.texto);
    delete novo.mandar;
  }
  propriedades.setProperty("estado", JSON.stringify(novo));
}

function instalar() {
  desligar();
  ScriptApp.newTrigger("conferir").timeBased().everyMinutes(5).create();
  PropertiesService.getScriptProperties().deleteProperty("estado");
  var erro = erroAoAbrir_(ENDERECO);
  enviar_("Aviso do servidor ligado: " + nomeDoSite_(),
    "Pronto: a partir de agora o Google confere o sistema " + SITE + " a cada 5 minutos. Se ele ficar fora do ar " +
    "por cerca de 10 minutos, chega um e-mail de aviso, um lembrete a cada " + LEMBRETE_HORAS + " horas enquanto durar " +
    "e outro e-mail quando voltar.\n\nAgora há pouco o sistema " +
    (erro ? "NÃO respondeu (" + erro + ")." : "respondeu normalmente.") +
    "\n\nEste e-mail é só para confirmar que o aviso chega.\n\n" + RODAPE_);
}

function testar() {
  var erro = erroAoAbrir_(ENDERECO);
  enviar_("[TESTE] Aviso do servidor: " + nomeDoSite_(),
    "Teste do aviso: se você está lendo isto, o e-mail de aviso chega.\n\nAgora o sistema " +
    (erro ? "NÃO está respondendo (" + erro + ")." : "está respondendo normalmente.") + "\n\n" + RODAPE_);
}

function desligar() {
  ScriptApp.getProjectTriggers().forEach(function (gatilho) {
    if (gatilho.getHandlerFunction() === "conferir") {
      ScriptApp.deleteTrigger(gatilho);
    }
  });
}

// ---------------------------------------------------------------- O que decide o aviso (testado no computador)

var RODAPE_ = "(Aviso automático do Google, fora do servidor: confere o sistema a cada 5 minutos.)";

function proximoEstado_(estado, erro, agora) {
  var novo;
  if (!erro) {
    novo = {falhas: 0, ultimoOk: agora.toISOString()};
    if (estado.avisadoEm) {
      novo.mandar = {
        assunto: "✅ Sistema de volta: " + nomeDoSite_(),
        texto: "O sistema " + SITE + " voltou a responder às " + hora_(agora) + ", depois de ficar fora do ar cerca de " +
          duracao_(new Date(estado.desde), agora) + ".\n\nVale abrir o sistema e conferir se está tudo normal.\n\n" +
          RODAPE_
      };
    }
    return novo;
  }
  novo = {falhas: (estado.falhas || 0) + 1, desde: estado.desde || agora.toISOString(), erro: erro,
          avisadoEm: estado.avisadoEm || "", ultimoOk: estado.ultimoOk || ""};
  if (novo.falhas >= FALHAS_PARA_AVISAR) {
    var ultimo = novo.avisadoEm ? new Date(novo.avisadoEm) : null;
    if (!ultimo || agora.getTime() - ultimo.getTime() >= LEMBRETE_HORAS * 3600 * 1000) {
      novo.mandar = {assunto: (ultimo ? "⚠️ Continua fora do ar: " : "⚠️ Sistema fora do ar: ") + nomeDoSite_(),
                     texto: textoDoAviso_(novo, agora)};
      novo.avisadoEm = agora.toISOString();
    }
  }
  return novo;
}

function textoDoAviso_(estado, agora) {
  return "O sistema " + SITE + " não responde desde " + hora_(new Date(estado.desde)) +
    (estado.ultimoOk ? " (a última resposta foi " + hora_(new Date(estado.ultimoOk)) + ")" : "") +
    ". Erro: " + estado.erro + ".\n\n" +
    "Enquanto isso ficam parados: as telas e as campanhas da Prospecção, os WhatsApps e e-mails automáticos, o " +
    "WhatsApp Leads e a conta e as licenças do Assinador MS (os clientes que já entraram continuam assinando por até " +
    "72 horas).\n\n" +
    "O que fazer:\n" +
    "1. Abrir " + SITE + " no navegador, para confirmar.\n" +
    "2. Entrar no painel da Hostinger (https://hpanel.hostinger.com), abrir o servidor (VPS) e ver se ele está " +
    "ligado. Se estiver desligado, clicar em Iniciar.\n" +
    "3. Avisar quem cuida do sistema (pode pedir ao Claude para conferir o servidor).\n\n" +
    "Conferido " + hora_(agora) + ". Enquanto durar, chega um lembrete a cada " + LEMBRETE_HORAS +
    " horas; quando voltar, chega outro e-mail.\n\n" + RODAPE_;
}

function erroAoAbrir_(endereco) {
  try {
    var resposta = UrlFetchApp.fetch(endereco, {muteHttpExceptions: true, followRedirects: true,
                                                validateHttpsCertificates: true});
    var codigo = resposta.getResponseCode();
    return codigo === 200 ? "" : "respondeu com o erro " + codigo;
  } catch (e) {
    return "não respondeu (" + String(e && e.message ? e.message : e).slice(0, 160) + ")";
  }
}

function enviar_(assunto, texto) {
  var para = AVISAR.length ? AVISAR.join(",") : Session.getEffectiveUser().getEmail();
  MailApp.sendEmail(para, assunto, texto);
}

function lerEstado_(propriedades) {
  try {
    return JSON.parse(propriedades.getProperty("estado") || "{}") || {};
  } catch (e) {
    return {};
  }
}

function nomeDoSite_() {
  return SITE.replace(/^https?:\/\//, "");
}

function hora_(data) {
  return Utilities.formatDate(data, FUSO, "dd/MM 'às' HH:mm");
}

function duracao_(inicio, fim) {
  var minutos = Math.max(Math.round((fim.getTime() - inicio.getTime()) / 60000), 0);
  if (minutos < 60) {
    return minutos + " min";
  }
  var horas = Math.floor(minutos / 60);
  var resto = minutos % 60;
  return horas < 48 ? horas + " h " + (resto < 10 ? "0" : "") + resto + " min" : Math.floor(horas / 24) + " dias";
}
