// Gera portal-biason.ico (o ícone do PortalBiason.Icone.exe, do MSI e do Setup) e portal-biason-64.png (o logo da
// tela do Setup) a partir de portal-biason.svg, desenhado pelo Chromium do Playwright do frontend em cada tamanho.
// Uso, da raiz do repositório: node agent/marca/gerar-icone.cjs
const path = require("node:path");
const fs = require("node:fs");
const { chromium } = require(path.join(__dirname, "..", "..", "frontend", "node_modules", "playwright"));

const TAMANHOS = [16, 20, 24, 32, 40, 48, 64, 128, 256];

function ico(imagens) {
  const cabecalho = Buffer.alloc(6 + 16 * imagens.length);
  cabecalho.writeUInt16LE(0, 0);
  cabecalho.writeUInt16LE(1, 2);
  cabecalho.writeUInt16LE(imagens.length, 4);
  let deslocamento = cabecalho.length;
  imagens.forEach(({ lado, png }, i) => {
    const e = 6 + 16 * i;
    cabecalho.writeUInt8(lado >= 256 ? 0 : lado, e);
    cabecalho.writeUInt8(lado >= 256 ? 0 : lado, e + 1);
    cabecalho.writeUInt16LE(1, e + 4);
    cabecalho.writeUInt16LE(32, e + 6);
    cabecalho.writeUInt32LE(png.length, e + 8);
    cabecalho.writeUInt32LE(deslocamento, e + 12);
    deslocamento += png.length;
  });
  return Buffer.concat([cabecalho, ...imagens.map((i) => i.png)]);
}

(async () => {
  // Em base64 a partir dos bytes UTF-8 do arquivo (o btoa do navegador trataria os acentos como Latin-1).
  const svg = fs.readFileSync(path.join(__dirname, "portal-biason.svg")).toString("base64");
  const navegador = await chromium.launch();
  let pngs;
  try {
    const pagina = await navegador.newPage();
    pngs = await pagina.evaluate(async ({ svg, tamanhos }) => {
      const imagem = new Image();
      imagem.src = "data:image/svg+xml;base64," + svg;
      await imagem.decode();
      return tamanhos.map((lado) => {
        const tela = document.createElement("canvas");
        tela.width = tela.height = lado;
        tela.getContext("2d").drawImage(imagem, 0, 0, lado, lado);
        return tela.toDataURL("image/png").split(",")[1];
      });
    }, { svg, tamanhos: TAMANHOS });
  } finally {
    await navegador.close();
  }
  const imagens = TAMANHOS.map((lado, i) => ({ lado, png: Buffer.from(pngs[i], "base64") }));
  fs.writeFileSync(path.join(__dirname, "portal-biason.ico"), ico(imagens));
  fs.writeFileSync(path.join(__dirname, "portal-biason-64.png"), imagens.find((i) => i.lado === 64).png);
  console.log("portal-biason.ico:", TAMANHOS.join(", "), "px; portal-biason-64.png");
})().catch((erro) => {
  console.error(erro);
  process.exitCode = 1;
});
