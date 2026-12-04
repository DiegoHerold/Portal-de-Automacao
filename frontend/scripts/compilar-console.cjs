const path = require("node:path");
const fs = require("node:fs/promises");
const postcss = require("postcss");
const tailwind = require("tailwindcss");
const autoprefixer = require("autoprefixer");
const webpack = require("next/dist/compiled/webpack/webpack");

const frontend = path.resolve(__dirname, "..");
const fonte = path.join(frontend, "agent-console");

async function compilar(destino) {
  // Usa o Webpack já distribuído com a versão fixada do Next, sem servidor Next no Agent.
  webpack.init();
  await new Promise((resolve, reject) => {
    webpack.webpack({
      mode: "production",
      optimization: { minimize: false },
      context: frontend,
      entry: path.join(fonte, "console.tsx"),
      output: { path: destino, filename: "console.js" },
      plugins: [new webpack.webpack.DefinePlugin({ "process.env.NEXT_PUBLIC_API_URL": "undefined" })],
      resolve: { extensions: [".tsx", ".ts", ".js"], alias: { "@": path.join(frontend, "src") } },
      module: { rules: [{ test: /\.tsx?$/, exclude: /node_modules/, use: __filename }] },
    }, (error, stats) => {
      if (error || stats.hasErrors()) {
        reject(error ?? new Error(stats.toString({ all: false, errors: true, errorDetails: true })));
        return;
      }
      resolve();
    });
  });

  const css = path.join(frontend, "src/app/globals.css");
  const config = require("tailwindcss/loadConfig")(path.join(frontend, "tailwind.config.ts"));
  config.content = [
    path.join(fonte, "*.tsx"),
    path.join(frontend, "src/components/ui/{button,card}.tsx"),
    path.join(frontend, "src/components/campos/campo-de-entrada.tsx"),
  ];
  const resultado = await postcss([tailwind(config), autoprefixer]).process(await fs.readFile(css, "utf8"), { from: css });
  await fs.writeFile(path.join(destino, "console.css"), resultado.css);
  await fs.copyFile(path.join(fonte, "index.html"), path.join(destino, "index.html"));
}

module.exports = function transformar(source) {
  const ts = require("typescript");
  return ts.transpileModule(source, {
    fileName: this.resourcePath,
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
};

if (require.main === module) {
  const destino = process.argv[2];
  if (!destino) throw new Error("Informe a pasta de saída do console.");
  compilar(path.resolve(destino)).catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
}
