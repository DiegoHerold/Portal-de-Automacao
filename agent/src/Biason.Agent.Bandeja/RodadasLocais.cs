using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// O Rodar das pastas locais (Fase 5b). A pessoa vê a pasta e o comando e confirma (<see cref="Guardar"/>); depois o núcleo,
/// com a execução criada no Portal, pede para lançar (<see cref="Rodar"/>) e a janela roda exatamente o que foi confirmado,
/// na conta de quem usa a máquina, com o Python da pasta (<c>.venv</c>) ou o do computador. Os eventos vão pelo SDK, pelo
/// canal do núcleo (as variáveis que o núcleo manda); a saída vai ao núcleo só para dizer por que a automação caiu.
/// </summary>
public sealed class RodadasLocais : IDisposable
{
    /// <summary>A confirmação vale para um Rodar, até isto.</summary>
    public static readonly TimeSpan ValidadeDaConfirmacao = TimeSpan.FromMinutes(5);

    private const int LinhasDeSaidaPorSegundo = 200;

    private readonly ConcurrentDictionary<string, (ComandoLocal Comando, DateTimeOffset Vence)> _confirmados = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, Process> _rodando = new(StringComparer.Ordinal);

    /// <summary>
    /// O que roda: o executável e os argumentos, na pasta; <see cref="Descricao"/> é o que a pessoa vê. <see cref="Terminal"/>:
    /// num console aberto na pasta (a saída aparece ao vivo e o console espera uma tecla para fechar).
    /// </summary>
    public sealed record ComandoLocal(string Pasta, string Executavel, IReadOnlyList<string> Argumentos, string Descricao, bool Terminal = false);

    public int Rodando => _rodando.Count;

    /// <summary>A pasta desta automação local nesta conta (a janela liga com o <see cref="PastasLocais"/> do Agent atual).</summary>
    public Func<string, string?>? PastaDe { get; set; }

    /// <summary>
    /// O comando da pasta, pelo <c>entrypoint</c> do <c>automation.yaml</c>: só Python (<c>python-module</c> ou
    /// <c>python-function</c>), que fala com o Agent pelo SDK. Python: o <c>.venv</c> (ou <c>venv</c>) da pasta; sem ele, o
    /// do computador (<c>py -3</c> ou <c>python</c> no PATH).
    /// </summary>
    public static ComandoLocal Montar(string pasta)
    {
        Dictionary<string, string> entrada = LerBloco(PastasLocais.LerManifesto(pasta), "entrypoint");
        string tipo = entrada.GetValueOrDefault("type") ?? "";
        string modulo = entrada.GetValueOrDefault("module") ?? "";
        if (!Identificador(modulo))
        {
            throw new InvalidOperationException("O automation.yaml não diz o módulo Python (entrypoint.module).");
        }

        (string python, string[] antes, string qual) = AcharPython(pasta);
        List<string> argumentos = [.. antes, "-X", "utf8"];
        string descricao;
        switch (tipo)
        {
            case "python-module":
                argumentos.AddRange(["-m", modulo]);
                descricao = $"{qual} -m {modulo}";
                break;
            case "python-function":
                string funcao = entrada.GetValueOrDefault("function") ?? entrada.GetValueOrDefault("callable") ?? "";
                if (!Identificador(funcao))
                {
                    throw new InvalidOperationException("O automation.yaml não diz a função (entrypoint.function).");
                }

                argumentos.AddRange(["-c", ChamarFuncao, modulo, funcao]);
                descricao = $"{qual}: {modulo}.{funcao}()";
                break;
            default:
                throw new InvalidOperationException($"Pasta local roda só Python (python-module ou python-function); esta é {(tipo.Length == 0 ? "sem tipo" : tipo)}.");
        }

        return new ComandoLocal(Path.GetFullPath(pasta), python, argumentos, descricao);
    }

    /// <summary>
    /// A pasta de agora é exatamente a assinada: os mesmos arquivos (nem um a mais, nem um a menos), com o mesmo tamanho e
    /// SHA-256. Senão, não roda (S7: na dúvida, não roda).
    /// </summary>
    public static void ConferirComOAssinado(string pasta, JsonArray? assinados)
    {
        if (assinados is null || assinados.Count == 0)
        {
            throw new InvalidOperationException("o manifesto assinado não lista os arquivos");
        }

        var esperados = new Dictionary<string, (string Sha256, long Tamanho)>(StringComparer.Ordinal);
        foreach (JsonNode? no in assinados)
        {
            string caminho = no?["caminho"]?.GetValue<string>() ?? throw new InvalidOperationException("arquivo assinado sem caminho");
            esperados[caminho] = ((no["sha256"]?.GetValue<string>() ?? "").ToLowerInvariant(), no["tamanho"]?.GetValue<long>() ?? -1);
        }

        List<PastasLocais.ArquivoDaPasta> agora = PastasLocais.ListarArquivos(pasta);
        foreach (PastasLocais.ArquivoDaPasta arquivo in agora)
        {
            if (!esperados.Remove(arquivo.Caminho, out var esperado))
            {
                throw new InvalidOperationException($"a pasta tem um arquivo que não foi assinado: {arquivo.Caminho}");
            }

            if (esperado.Tamanho != arquivo.Tamanho || esperado.Sha256 != arquivo.Sha256)
            {
                throw new InvalidOperationException($"{arquivo.Caminho} mudou depois de assinado");
            }
        }

        if (esperados.Count > 0)
        {
            throw new InvalidOperationException($"falta na pasta: {esperados.Keys.First()}");
        }
    }

    /// <summary>O comando da entrada assinada (só Python, como o Rodar da pasta), com o Python da pasta.</summary>
    public static ComandoLocal MontarDaEntrada(string pasta, JsonObject? entrada)
    {
        string tipo = entrada?["tipo"]?.GetValue<string>() ?? "";
        string modulo = entrada?["modulo"]?.GetValue<string>() ?? "";
        if (!Identificador(modulo) || tipo is not ("python-module" or "python-function"))
        {
            throw new InvalidOperationException("a entrada assinada não é Python (python-module ou python-function)");
        }

        (string python, string[] antes, string qual) = AcharPython(pasta);
        List<string> argumentos = [.. antes, "-X", "utf8"];
        if (tipo == "python-module")
        {
            argumentos.AddRange(["-m", modulo]);
            return new ComandoLocal(Path.GetFullPath(pasta), python, argumentos, $"{qual} -m {modulo}");
        }

        string funcao = entrada?["funcao"]?.GetValue<string>() ?? "";
        if (!Identificador(funcao))
        {
            throw new InvalidOperationException("a entrada assinada não diz a função");
        }

        argumentos.AddRange(["-c", ChamarFuncao, modulo, funcao]);
        return new ComandoLocal(Path.GetFullPath(pasta), python, argumentos, $"{qual}: {modulo}.{funcao}()");
    }

    /// <summary>A mesma linha fixa do Agent (<c>EntradaDaAutomacao.ChamarFuncao</c>).</summary>
    public const string ChamarFuncao =
        "import importlib, sys; m, f = sys.argv[1], sys.argv[2]; sys.argv = [m] + sys.argv[3:]; "
        + "r = getattr(importlib.import_module(m), f)(); sys.exit(r if isinstance(r, int) else 0)";

    /// <summary>A pessoa confirmou: este comando vale para o próximo Rodar desta automação.</summary>
    public void Guardar(string automationId, ComandoLocal comando) =>
        _confirmados[automationId] = (comando, DateTimeOffset.UtcNow + ValidadeDaConfirmacao);

    /// <summary>
    /// <c>rodar</c> do núcleo: lança o comando confirmado (uma vez) com as variáveis do canal e avisa
    /// <c>lancado</c>/<c>falhou</c>; a saída vai como <c>saida</c> e o fim como <c>terminou</c>.
    /// </summary>
    public void Rodar(JsonObject pedido, Func<JsonObject, Task> enviar)
    {
        string id = Texto(pedido, "id") ?? "";
        string automacao = Texto(pedido, "automation_id") ?? "";
        if (id.Length is 0 or > 80)
        {
            return;
        }

        ComandoLocal comando;
        if (pedido["assinada"] is JsonObject assinada)
        {
            // Pasta assinada (Fase 5c): o núcleo conferiu a cadeia; aqui, cada arquivo da pasta contra a lista assinada, e o
            // comando sai da entrada assinada (não do automation.yaml de agora).
            try
            {
                string pasta = PastaDe?.Invoke(automacao) ?? throw new InvalidOperationException("esta pasta não está ligada nesta conta do Windows");
                ConferirComOAssinado(pasta, assinada["arquivos"] as JsonArray);
                comando = MontarDaEntrada(pasta, assinada["entrada"] as JsonObject);
            }
            catch (Exception ex) when (ex is InvalidOperationException or IOException or UnauthorizedAccessException)
            {
                _ = enviar(new JsonObject { ["tipo"] = "falhou", ["id"] = id, ["motivo"] = $"pasta assinada recusada: {ex.Message}" });
                return;
            }
        }
        else if (!_confirmados.TryRemove(automacao, out var confirmado) || confirmado.Vence < DateTimeOffset.UtcNow)
        {
            _ = enviar(new JsonObject { ["tipo"] = "falhou", ["id"] = id, ["motivo"] = "a janela não tem um Rodar confirmado desta pasta" });
            return;
        }
        else
        {
            comando = confirmado.Comando;
        }
        ProcessStartInfo inicio = comando.Terminal ? NoTerminal(comando) : new ProcessStartInfo(comando.Executavel)
        {
            WorkingDirectory = comando.Pasta,
            UseShellExecute = false,
            CreateNoWindow = pedido["janela"]?.GetValue<bool>() != true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        if (!comando.Terminal)
        {
            foreach (string argumento in comando.Argumentos)
            {
                inicio.ArgumentList.Add(argumento);
            }
        }

        if (pedido["ambiente"] is JsonObject ambiente)
        {
            foreach ((string chave, JsonNode? valor) in ambiente)
            {
                if (valor is JsonValue v && v.TryGetValue(out string? texto))
                {
                    inicio.Environment[chave] = texto;
                }
            }
        }

        inicio.Environment["PYTHONIOENCODING"] = "utf-8";
        Process processo;
        try
        {
            processo = Process.Start(inicio) ?? throw new InvalidOperationException("o Windows não abriu o processo");
        }
        catch (Exception ex) when (ex is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            _ = enviar(new JsonObject { ["tipo"] = "falhou", ["id"] = id, ["motivo"] = $"não deu para rodar {comando.Descricao}: {ex.Message}" });
            return;
        }

        _rodando[id] = processo;
        if (!comando.Terminal)
        {
            processo.StandardInput.Close();
        }

        _ = enviar(new JsonObject { ["tipo"] = "lancado", ["id"] = id, ["pid"] = processo.Id });
        long tempoMaximo = pedido["tempo_maximo_s"] is JsonValue t && t.TryGetValue(out long s) ? s : 7200;
        _ = Task.Run(() => AcompanharAsync(id, processo, TimeSpan.FromSeconds(Math.Clamp(tempoMaximo, 60, 86_400)), enviar));
    }

    /// <summary>
    /// No terminal: um <c>cmd</c> aberto na pasta roda o comando, mostra o código de saída e espera uma tecla; o código
    /// volta como o do <c>cmd</c> (a automação é filha dele, então o canal a aceita).
    /// </summary>
    internal static ProcessStartInfo NoTerminal(ComandoLocal comando)
    {
        // Os argumentos são caminhos do Windows, identificadores e a linha fixa do python-function: nenhum tem aspas.
        string linha = string.Join(' ', new[] { comando.Executavel }.Concat(comando.Argumentos).Select(a => $"\"{a}\""));
        string cmd = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "cmd.exe");
        return new ProcessStartInfo(cmd)
        {
            WorkingDirectory = comando.Pasta,
            UseShellExecute = false,
            CreateNoWindow = false,
            Arguments = $"/v:on /s /c \"title Portal Biason - {comando.Descricao.Replace("\"", "", StringComparison.Ordinal)} & {linha} & set PB_SAIDA=!errorlevel! & echo. & echo A automacao terminou com o codigo !PB_SAIDA!. & pause & exit !PB_SAIDA!\"",
        };
    }

    /// <summary><c>parar</c> do núcleo: a árvore inteira cai.</summary>
    public void Parar(string id)
    {
        if (_rodando.TryGetValue(id, out Process? processo))
        {
            Matar(processo);
        }
    }

    public void Dispose()
    {
        foreach (Process processo in _rodando.Values)
        {
            Matar(processo);
        }
    }

    private async Task AcompanharAsync(string id, Process processo, TimeSpan tempoMaximo, Func<JsonObject, Task> enviar)
    {
        var limite = new Limite();
        bool redirecionada = processo.StartInfo.RedirectStandardOutput;
        Task saida = redirecionada ? RepassarAsync(id, processo.StandardOutput, erro: false, limite, enviar) : Task.CompletedTask;
        Task erro = redirecionada ? RepassarAsync(id, processo.StandardError, erro: true, limite, enviar) : Task.CompletedTask;
        string motivo = "normal";
        using (var prazo = new CancellationTokenSource(tempoMaximo))
        {
            try
            {
                await processo.WaitForExitAsync(prazo.Token);
            }
            catch (OperationCanceledException)
            {
                motivo = "tempo";
                Matar(processo);
                await processo.WaitForExitAsync();
            }
        }

        await Task.WhenAll(saida, erro);
        int? codigo = processo.HasExited ? processo.ExitCode : null;
        if (motivo == "normal" && _parados.ContainsKey(id))
        {
            motivo = "parado";
        }

        _rodando.TryRemove(id, out _);
        _parados.TryRemove(id, out _);
        processo.Dispose();
        await enviar(new JsonObject { ["tipo"] = "terminou", ["id"] = id, ["codigo"] = codigo, ["motivo"] = motivo });
    }

    private readonly ConcurrentDictionary<string, bool> _parados = new(StringComparer.Ordinal);

    private void Matar(Process processo)
    {
        try
        {
            foreach ((string id, Process p) in _rodando)
            {
                if (ReferenceEquals(p, processo))
                {
                    _parados[id] = true;
                }
            }

            processo.Kill(entireProcessTree: true);
        }
        catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception or NotSupportedException)
        {
            // Já saiu.
        }
    }

    private static async Task RepassarAsync(string id, StreamReader leitor, bool erro, Limite limite, Func<JsonObject, Task> enviar)
    {
        try
        {
            while (await leitor.ReadLineAsync() is { } linha)
            {
                if (!limite.Pode())
                {
                    continue;
                }

                await enviar(new JsonObject { ["tipo"] = "saida", ["id"] = id, ["erro"] = erro, ["texto"] = linha.Length > 2000 ? linha[..2000] : linha });
            }
        }
        catch (IOException)
        {
            // O processo caiu.
        }
    }

    /// <summary>Um bloco de primeiro nível do YAML (<c>chave:</c> e as linhas recuadas <c>campo: valor</c>, ou <c>{a: b}</c>).</summary>
    internal static Dictionary<string, string> LerBloco(string yaml, string bloco)
    {
        var campos = new Dictionary<string, string>(StringComparer.Ordinal);
        bool dentro = false;
        foreach (string bruta in yaml.Replace("\r", "", StringComparison.Ordinal).Split('\n'))
        {
            string linha = SemComentario(bruta);
            if (linha.Trim().Length == 0)
            {
                continue;
            }

            bool raiz = !char.IsWhiteSpace(linha[0]);
            if (raiz)
            {
                if (dentro)
                {
                    break;
                }

                int doisPontos = linha.IndexOf(':', StringComparison.Ordinal);
                if (doisPontos > 0 && linha[..doisPontos].Trim() == bloco)
                {
                    dentro = true;
                    string resto = linha[(doisPontos + 1)..].Trim();
                    if (resto.StartsWith('{') && resto.EndsWith('}'))
                    {
                        foreach (string par in resto[1..^1].Split(','))
                        {
                            Guardar(campos, par);
                        }

                        break;
                    }
                }

                continue;
            }

            if (dentro)
            {
                Guardar(campos, linha.Trim());
            }
        }

        return campos;

        static void Guardar(Dictionary<string, string> campos, string par)
        {
            int doisPontos = par.IndexOf(':', StringComparison.Ordinal);
            if (doisPontos > 0)
            {
                campos[par[..doisPontos].Trim()] = par[(doisPontos + 1)..].Trim().Trim('"', '\'');
            }
        }

        static string SemComentario(string linha)
        {
            int marca = linha.IndexOf(" #", StringComparison.Ordinal);
            return linha.TrimStart().StartsWith('#') ? "" : marca >= 0 ? linha[..marca] : linha;
        }
    }

    private static (string Python, string[] Antes, string Qual) AcharPython(string pasta)
    {
        foreach (string venv in new[] { ".venv", "venv" })
        {
            string python = Path.Combine(pasta, venv, "Scripts", "python.exe");
            if (File.Exists(python))
            {
                return (python, [], $@"{venv}\Scripts\python");
            }
        }

        string[] caminhos = (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        foreach ((string exe, string[] antes, string qual) in new[] { ("py.exe", new[] { "-3" }, "py -3"), ("python.exe", Array.Empty<string>(), "python") })
        {
            foreach (string pastaDoPath in caminhos)
            {
                string candidato = Path.Combine(pastaDoPath, exe);
                // O python.exe do WindowsApps só abre a Microsoft Store.
                if (File.Exists(candidato) && !candidato.Contains(@"\WindowsApps\", StringComparison.OrdinalIgnoreCase))
                {
                    return (candidato, antes, qual);
                }
            }
        }

        throw new InvalidOperationException("Não achei o Python: crie um .venv na pasta (com o SDK do Portal) ou instale o Python.");
    }

    private static bool Identificador(string nome) =>
        nome.Length is > 0 and <= 200 && nome.Split('.').All(parte =>
            parte.Length > 0 && (char.IsAsciiLetter(parte[0]) || parte[0] == '_') && parte.All(c => char.IsAsciiLetterOrDigit(c) || c == '_'));

    private static string? Texto(JsonObject objeto, string campo) =>
        objeto[campo] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;

    private sealed class Limite
    {
        private long _segundo;
        private int _linhas;

        public bool Pode()
        {
            long agora = Environment.TickCount64 / 1000;
            lock (this)
            {
                if (agora != _segundo)
                {
                    _segundo = agora;
                    _linhas = 0;
                }

                return ++_linhas <= LinhasDeSaidaPorSegundo;
            }
        }
    }
}
