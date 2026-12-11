#!/usr/bin/env node
// HTTPS do Portal (Agent 0.5.0, ADR-067): a porta que os Agents e o SDK usam, gerida pelo portal.ps1 e pelo portal.sh
// (serviço "https"). Termina o TLS com o certificado da CA interna da Biason e repassa para a API local em HTTP,
// com X-Forwarded-For/Proto/Host (a API confia neles só vindo de 127.0.0.1), inclusive o WebSocket do Agent.
// Sem dependências: só o Node.js que o Portal já usa.
//
//   node https-do-portal.cjs --cert C --chave K [--porta 8443] [--destino 127.0.0.1:8000]
//   node https-do-portal.cjs --conferir --cert C --chave K   (confere e mostra o certificado; 0 = pode subir)
//
// Logs: uma linha JSON por evento ({quando UTC, nivel, evento, mensagem, dados}); repetições se agrupam por minuto.
// A troca do certificado (mesmos caminhos) vale sem reiniciar: o arquivo é relido em até 10 s.
"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const net = require("node:net");

const AVISAR_ANTES_DIAS = 30;
const RELER_MS = Number(process.env.PORTAL_HTTPS_RELER_MS) > 0 ? Number(process.env.PORTAL_HTTPS_RELER_MS) : 10_000;

function argumentos(lista) {
  const saida = { porta: 8443, destino: "127.0.0.1:8000", conferir: false };
  for (let i = 0; i < lista.length; i++) {
    const nome = lista[i];
    if (nome === "--conferir") saida.conferir = true;
    else if (["--cert", "--chave", "--porta", "--destino"].includes(nome) && i + 1 < lista.length) saida[nome.slice(2)] = lista[++i];
    else throw new Error(`argumento desconhecido: ${nome}`);
  }
  if (!saida.cert || !saida.chave) throw new Error("informe --cert e --chave (PORTAL_HTTPS_CERT e PORTAL_HTTPS_KEY no backend/.env)");
  saida.porta = Number(saida.porta);
  if (!Number.isInteger(saida.porta) || saida.porta < 1 || saida.porta > 65535) throw new Error(`porta inválida: ${saida.porta}`);
  const [host, porta] = String(saida.destino).split(/:(?=\d+$)/);
  saida.destino = { host: host || "127.0.0.1", port: Number(porta || 8000) };
  return saida;
}

function registrar(nivel, evento, mensagem, dados) {
  process.stdout.write(JSON.stringify({ quando: new Date().toISOString(), nivel, evento, mensagem, dados: dados || {} }) + "\n");
}

// Repetições do mesmo evento viram uma linha por minuto com o total e a última causa.
const agrupados = new Map();
function registrarAgrupado(nivel, evento, mensagem, dados) {
  const chave = `${evento}:${dados.codigo || ""}`;
  const atual = agrupados.get(chave);
  if (atual) {
    atual.vezes += 1;
    atual.dados = dados;
    return;
  }
  registrar(nivel, evento, mensagem, dados);
  agrupados.set(chave, { nivel, evento, mensagem, dados, vezes: 0, desde: new Date().toISOString() });
}
setInterval(() => {
  for (const [chave, item] of agrupados) {
    if (item.vezes > 0) {
      registrar(item.nivel, item.evento, `${item.vezes} vezes desde ${item.desde}; a última: ${item.mensagem}`,
        { ...item.dados, vezes: item.vezes, desde: item.desde });
    }
    agrupados.delete(chave);
  }
}, 60_000).unref();

/** Lê e confere o par: PEM legível, chave do certificado, validade e nomes. Lança Error com a causa em português. */
function lerCertificado(caminhoCert, caminhoChave) {
  let pemCert;
  let pemChave;
  try {
    pemCert = fs.readFileSync(caminhoCert);
  } catch (erro) {
    throw new Error(`certificado não encontrado ou sem leitura: ${caminhoCert} (${erro.code || erro.message})`);
  }
  try {
    pemChave = fs.readFileSync(caminhoChave);
  } catch (erro) {
    throw new Error(`chave não encontrada ou sem leitura: ${caminhoChave} (${erro.code || erro.message})`);
  }
  let folha;
  try {
    folha = new crypto.X509Certificate(pemCert);
  } catch (erro) {
    throw new Error(`certificado ilegível (precisa ser PEM): ${caminhoCert}`);
  }
  let chave;
  try {
    chave = crypto.createPrivateKey(pemChave);
  } catch (erro) {
    throw new Error(`chave ilegível ou cifrada (precisa ser PEM sem senha, só o usuário do Portal lê): ${caminhoChave}`);
  }
  if (!folha.checkPrivateKey(chave)) throw new Error("a chave não é a deste certificado");
  const agora = Date.now();
  const ate = new Date(folha.validTo);
  if (new Date(folha.validFrom).getTime() > agora) throw new Error(`o certificado só vale a partir de ${new Date(folha.validFrom).toISOString()}`);
  if (ate.getTime() <= agora) throw new Error(`o certificado venceu em ${ate.toISOString()}`);
  const nomes = (folha.subjectAltName || "").split(",").map((n) => n.trim()).filter(Boolean);
  if (nomes.length === 0) throw new Error("o certificado não tem nomes alternativos (SAN): os Agents recusam");
  const cadeia = String(pemCert).match(/-----BEGIN CERTIFICATE-----/g).length;
  return {
    pemCert,
    pemChave,
    resumo: {
      nomes,
      emitido_por: folha.issuer.replace(/\n/g, ", "),
      para: folha.subject.replace(/\n/g, ", "),
      valido_ate: ate.toISOString(),
      dias_restantes: Math.floor((ate.getTime() - agora) / 86_400_000),
      certificados_na_cadeia: cadeia,
      sha256: folha.fingerprint256,
    },
  };
}

function avisarValidade(resumo) {
  if (resumo.dias_restantes <= AVISAR_ANTES_DIAS) {
    registrar("aviso", "https.certificado_vencendo", `O certificado do HTTPS vence em ${resumo.dias_restantes} dias: emita outro com a CA interna e troque os arquivos.`, resumo);
  }
}

// Cabeçalhos de quem chega nunca passam como "Forwarded": quem define é este repasse.
function cabecalhosParaAApi(requisicao) {
  const cabecalhos = { ...requisicao.headers };
  for (const nome of Object.keys(cabecalhos)) {
    if (/^(x-forwarded-|forwarded$|x-real-ip$)/i.test(nome)) delete cabecalhos[nome];
  }
  cabecalhos["x-forwarded-for"] = requisicao.socket.remoteAddress?.replace(/^::ffff:/, "") || "";
  cabecalhos["x-forwarded-proto"] = "https";
  if (requisicao.headers.host) cabecalhos["x-forwarded-host"] = requisicao.headers.host;
  return cabecalhos;
}

function apiForaDoAr(erro) {
  registrarAgrupado("aviso", "https.api_indisponivel", `a API em ${destinoTexto} não respondeu (${erro.code || erro.message})`,
    { codigo: erro.code || "ERRO", destino: destinoTexto });
}

function repassar(requisicao, resposta) {
  const ida = http.request({ ...destino, method: requisicao.method, path: requisicao.url, headers: cabecalhosParaAApi(requisicao) }, (volta) => {
    resposta.writeHead(volta.statusCode || 502, volta.rawHeaders);
    volta.pipe(resposta);
  });
  ida.on("error", (erro) => {
    apiForaDoAr(erro);
    if (!resposta.headersSent) {
      const corpo = Buffer.from(JSON.stringify({ detail: "A API do Portal não respondeu atrás do HTTPS.", codigo: "PORTAL_COMMUNICATION_FAILED" }));
      resposta.writeHead(502, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "content-length": corpo.length });
      resposta.end(corpo);
    } else {
      resposta.destroy();
    }
  });
  requisicao.on("aborted", () => ida.destroy());
  requisicao.pipe(ida);
}

// WebSocket: o pedido de upgrade vai inteiro (com os cabeçalhos de repasse) e depois os bytes seguem dos dois lados.
function repassarUpgrade(requisicao, cliente, inicio) {
  const api = net.connect(destino);
  cliente.setNoDelay(true);
  api.setNoDelay(true);
  api.on("connect", () => {
    const cabecalhos = cabecalhosParaAApi(requisicao);
    let cabeca = `${requisicao.method} ${requisicao.url} HTTP/${requisicao.httpVersion}\r\n`;
    for (const [nome, valor] of Object.entries(cabecalhos)) {
      for (const um of Array.isArray(valor) ? valor : [valor]) cabeca += `${nome}: ${um}\r\n`;
    }
    api.write(cabeca + "\r\n");
    if (inicio && inicio.length) api.write(inicio);
    api.pipe(cliente).pipe(api);
  });
  api.on("error", (erro) => {
    apiForaDoAr(erro);
    cliente.destroy();
  });
  cliente.on("error", () => api.destroy());
  cliente.on("close", () => api.destroy());
  api.on("close", () => cliente.destroy());
}

let destino;
let destinoTexto;

function principal() {
  let opcoes;
  try {
    opcoes = argumentos(process.argv.slice(2));
  } catch (erro) {
    process.stderr.write(`ERRO: ${erro.message}\n`);
    process.exit(2);
  }
  let lido;
  try {
    lido = lerCertificado(opcoes.cert, opcoes.chave);
  } catch (erro) {
    if (opcoes.conferir) {
      process.stderr.write(`ERRO: ${erro.message}\n`);
      process.exit(1);
    }
    registrar("erro", "https.certificado_invalido", erro.message, { cert: opcoes.cert, codigo: "HTTPS_CERTIFICADO_INVALIDO" });
    process.exit(1);
  }
  if (opcoes.conferir) {
    process.stdout.write(JSON.stringify(lido.resumo) + "\n");
    return;
  }
  destino = opcoes.destino;
  destinoTexto = `${destino.host}:${destino.port}`;

  const servidor = https.createServer({ cert: lido.pemCert, key: lido.pemChave, minVersion: "TLSv1.2" }, repassar);
  servidor.requestTimeout = 0; // pacotes grandes em rede lenta: quem limita é a API
  servidor.on("upgrade", repassarUpgrade);
  servidor.on("tlsClientError", (erro, socket) => {
    registrarAgrupado("aviso", "https.tls_recusado", `conexão TLS recusada (${erro.code || erro.message})`,
      { codigo: erro.code || "TLS", de: socket?.remoteAddress?.replace(/^::ffff:/, "") || null });
  });

  // Troca do certificado sem reiniciar (os mesmos caminhos): relê e só aplica um par que confere.
  let atual = lido.resumo.sha256;
  const reler = () => {
    try {
      const novo = lerCertificado(opcoes.cert, opcoes.chave);
      if (novo.resumo.sha256 === atual) return;
      servidor.setSecureContext({ cert: novo.pemCert, key: novo.pemChave, minVersion: "TLSv1.2" });
      atual = novo.resumo.sha256;
      registrar("info", "https.certificado_trocado", "Certificado novo do HTTPS em uso.", novo.resumo);
      avisarValidade(novo.resumo);
    } catch (erro) {
      registrarAgrupado("erro", "https.certificado_novo_recusado", `o certificado novo não foi aplicado; continua o anterior: ${erro.message}`,
        { codigo: "HTTPS_CERTIFICADO_INVALIDO" });
    }
  };
  fs.watchFile(opcoes.cert, { interval: RELER_MS }, reler);
  fs.watchFile(opcoes.chave, { interval: RELER_MS }, reler);
  setInterval(() => {
    try { avisarValidade(lerCertificado(opcoes.cert, opcoes.chave).resumo); } catch { /* o reler já registra */ }
  }, 86_400_000).unref();

  const escutar = (host) => {
    servidor.once("error", (erro) => {
      if (host === "::" && ["EAFNOSUPPORT", "EADDRNOTAVAIL"].includes(erro.code)) {
        escutar("0.0.0.0");
        return;
      }
      registrar("erro", "https.porta_ocupada", `não deu para ouvir na porta ${opcoes.porta} (${erro.code || erro.message})`,
        { porta: opcoes.porta, codigo: erro.code || "ERRO" });
      process.exit(1);
    });
    // "::" ouve IPv6 e IPv4 juntos: "localhost" no Windows tenta ::1 primeiro e não espera o IPv4.
    servidor.listen({ port: opcoes.porta, host, ipv6Only: false }, () => {
      registrar("info", "https.no_ar", `HTTPS do Portal na porta ${opcoes.porta}, repassando para ${destinoTexto}.`,
        { porta: opcoes.porta, destino: destinoTexto, ...lido.resumo });
      avisarValidade(lido.resumo);
    });
  };
  escutar("::");
  const parar = () => servidor.close(() => process.exit(0));
  process.on("SIGTERM", parar);
  process.on("SIGINT", parar);
}

principal();
