using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// O canal local de uma tentativa (<c>contracts/automation-events/v1</c>, "Modo agente: canal local"): um named pipe de
/// nome aleatório, criado pelo núcleo antes de lançar a automação, que só a conta que executa abre (plano, seção 7.4).
/// </summary>
/// <remarks>
/// <list type="bullet">
/// <item>primeira instância exclusiva (ninguém cria o pipe antes), clientes remotos recusados (NETWORK negado);</item>
/// <item>o cliente tem de ser o processo lançado ou um descendente dele (PID conferido pela árvore);</item>
/// <item>o primeiro quadro traz o token da tentativa (comparação em tempo constante); depois, eventos e pings;</item>
/// <item>a automação pode reconectar: o <c>ok</c> traz a última sequência repassada e a repetida recebe <c>ack</c> sem ser repassada;</item>
/// <item>pedidos (Fase 5, etapa 3): <c>{"tipo":"pedido","id","pedido","dados"}</c> → <c>{"tipo":"resposta","id","status","corpo"}</c>
/// (segredos, e-mail, registro de e-mail e imagem de passo), atendidos pelo núcleo em nome da tentativa.</item>
/// </list>
/// Conferência mínima (versão, sequência, tipo, tamanho); o contrato inteiro é conferido no Portal.
/// </remarks>
public sealed partial class CanalDaAutomacao : IAsyncDisposable
{
    public const string Versao = "automation-events/1";

    /// <summary>Uma linha (evento, pedido): o maior pedido é um e-mail com 2,5 MB de anexos em base64.</summary>
    public const int MaximoDaLinha = 6 * 1024 * 1024;

    /// <summary>Um evento sozinho não passa disto (o resto da linha cabe só em pedido).</summary>
    public const int MaximoDoEvento = (64 * 1024) + 1024;

    private const int BufferDoPipe = 64 * 1024;

    /// <summary>Os tipos de evento do contrato (<c>automation-event.schema.json</c>).</summary>
    public static readonly IReadOnlySet<string> Tipos = new HashSet<string>(StringComparer.Ordinal)
    {
        "execucao.iniciada", "execucao.concluida", "etapa.iniciada", "etapa.concluida", "item.iniciado", "item.concluido",
        "progresso", "log", "passo", "atencao", "espera.atualizada", "pausa.iniciada", "pausa.concluida",
    };

    private readonly string _token;
    private readonly SecurityIdentifier _conta;
    private readonly Func<JsonObject, ValueTask> _aoEvento;
    private readonly Func<string, JsonObject, CancellationToken, Task<(int Status, JsonObject Corpo)>>? _aoPedido;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly object _trava = new();
    private readonly Queue<JsonObject> _comandos = new();
    private readonly CancellationTokenSource _fim = new();
    private Task? _laco;

    public CanalDaAutomacao(
        string sidDaConta,
        Func<JsonObject, ValueTask> aoEvento,
        Registro registro,
        TimeProvider relogio,
        Func<string, JsonObject, CancellationToken, Task<(int Status, JsonObject Corpo)>>? aoPedido = null)
    {
        _conta = new SecurityIdentifier(sidDaConta);
        _aoEvento = aoEvento;
        _aoPedido = aoPedido;
        _registro = registro;
        _relogio = relogio;
        Nome = $"PortalBiason.Execucao.{Guid.NewGuid():N}";
        _token = Convert.ToBase64String(RandomNumberGenerator.GetBytes(32));
    }

    /// <summary>O nome do pipe, para <c>AUTOMATION_EVENTS_PIPE</c>.</summary>
    public string Nome { get; }

    /// <summary>O token, para <c>AUTOMATION_EVENTS_TOKEN</c> (só no ambiente do processo, nunca em log nem argumento).</summary>
    public string Token => _token;

    /// <summary>O processo lançado: só ele (ou um descendente) conecta.</summary>
    public int? PidPermitido { get; set; }

    public long UltimaSequencia { get; private set; }

    /// <summary>O payload do <c>execucao.concluida</c>, se a automação declarou o fim.</summary>
    public JsonObject? FimDeclarado { get; private set; }

    public int Conexoes { get; private set; }

    /// <summary>Cria o pipe (antes de lançar: a automação conecta assim que sobe) e começa a atender.</summary>
    public void Abrir()
    {
        NamedPipeServerStream primeiro = Criar();
        _laco = Task.Run(() => AtenderAsync(primeiro, _fim.Token));
    }

    /// <summary>Um comando para a automação (<c>parar_apos_item</c> ou <c>cancelar</c>): sai antes da próxima resposta.</summary>
    public void Comandar(string tipo)
    {
        var comando = new JsonObject
        {
            ["protocol_version"] = Versao,
            ["command_id"] = $"cmd_{Guid.NewGuid():N}",
            ["type"] = tipo,
            ["issued_at"] = Tempo.Formatar(_relogio.GetUtcNow()),
        };
        lock (_trava)
        {
            _comandos.Enqueue(comando);
        }
    }

    public async ValueTask DisposeAsync()
    {
        await _fim.CancelAsync();
        if (_laco is not null)
        {
            try
            {
                await _laco;
            }
            catch (OperationCanceledException)
            {
            }
        }

        _fim.Dispose();
    }

    private NamedPipeServerStream Criar()
    {
        var seguranca = new PipeSecurity();
        using (WindowsIdentity eu = WindowsIdentity.GetCurrent())
        {
            // Pelo serviço, o dono é o SID do serviço (não LocalService, que outros serviços também são).
            SecurityIdentifier dono = LancadorPeloHost.DonoDosPipes() ?? eu.User!;
            seguranca.AddAccessRule(new PipeAccessRule(dono, PipeAccessRights.FullControl, AccessControlType.Allow));
        }

        seguranca.AddAccessRule(new PipeAccessRule(_conta, PipeAccessRights.ReadWrite, AccessControlType.Allow));
        seguranca.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid, null), PipeAccessRights.FullControl, AccessControlType.Deny));
        return NamedPipeServerStreamAcl.Create(
            Nome,
            PipeDirection.InOut,
            1,
            PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous | PipeOptions.FirstPipeInstance,
            BufferDoPipe,
            BufferDoPipe,
            seguranca);
    }

    private async Task AtenderAsync(NamedPipeServerStream pipe, CancellationToken fim)
    {
        await using (pipe)
        {
            while (!fim.IsCancellationRequested)
            {
                try
                {
                    await pipe.WaitForConnectionAsync(fim);
                }
                catch (IOException)
                {
                    // O cliente conectou e caiu antes da espera (pipe quebrado): limpa e volta a esperar; o canal não
                    // pode morrer, senão a automação não reconecta mais.
                    try
                    {
                        pipe.Disconnect();
                    }
                    catch (Exception ex) when (ex is InvalidOperationException or IOException)
                    {
                    }

                    continue;
                }

                try
                {
                    if (ClienteAceito(pipe))
                    {
                        Conexoes++;
                        await ConversarAsync(pipe, fim);
                    }
                }
                catch (IOException)
                {
                    // A automação fechou (ou caiu): espera a próxima conexão.
                }
                catch (JsonException)
                {
                    _registro.Aviso("execucao.canal_invalido", "a automação mandou algo que não é JSON; conexão fechada", new { pipe = Nome, pid_permitido = PidPermitido });
                }
                finally
                {
                    if (pipe.IsConnected)
                    {
                        pipe.Disconnect();
                    }
                }
            }
        }
    }

    private bool ClienteAceito(NamedPipeServerStream pipe)
    {
        if (!GetNamedPipeClientProcessId(pipe.SafePipeHandle, out uint pid))
        {
            _registro.Aviso("execucao.canal_recusado", "não deu para saber quem conectou no canal da execução",
                new { erro = Marshal.GetLastPInvokeError() });
            return false;
        }

        if (PidPermitido is not { } raiz || !DescendeDe((int)pid, raiz))
        {
            _registro.Aviso("execucao.canal_recusado", "um processo de fora da execução tentou o canal", new { pid });
            return false;
        }

        return true;
    }

    private async Task ConversarAsync(NamedPipeServerStream pipe, CancellationToken fim)
    {
        var leitor = new LeitorDeLinhas(pipe);
        JsonObject? ola = await leitor.LerAsync(fim);
        if (ola is null)
        {
            return;
        }

        if (Texto(ola, "tipo") != "ola" || !TokenConfere(Texto(ola, "token")))
        {
            _registro.Aviso("execucao.canal_recusado", "o primeiro quadro do canal não trouxe o token desta execução",
                new { tipo = Texto(ola, "tipo"), pipe = Nome });
            await EscreverAsync(pipe, new JsonObject { ["tipo"] = "erro", ["motivo"] = "token_invalido" }, fim);
            return;
        }

        await EscreverAsync(pipe, new JsonObject { ["tipo"] = "ok", ["ultima_sequencia"] = UltimaSequencia }, fim);
        while (!fim.IsCancellationRequested)
        {
            JsonObject? mensagem = await leitor.LerAsync(fim);
            if (mensagem is null)
            {
                return;
            }

            await MandarComandosAsync(pipe, fim);
            switch (Texto(mensagem, "tipo"))
            {
                case "evento":
                    await EscreverAsync(pipe, await ReceberEventoAsync(mensagem["evento"] as JsonObject), fim);
                    break;
                case "pedido":
                    await EscreverAsync(pipe, await AtenderPedidoAsync(mensagem, fim), fim);
                    break;
                case "ping":
                    await EscreverAsync(pipe, new JsonObject { ["tipo"] = "pong" }, fim);
                    break;
                default:
                    await EscreverAsync(pipe, new JsonObject { ["tipo"] = "erro", ["motivo"] = "tipo_desconhecido" }, fim);
                    break;
            }
        }
    }

    private async Task<JsonObject> AtenderPedidoAsync(JsonObject mensagem, CancellationToken fim)
    {
        string? id = Texto(mensagem, "id");
        string? nome = Texto(mensagem, "pedido");
        if (id is null || id.Length > 80 || nome is null || mensagem["dados"] is not JsonObject dados)
        {
            return new JsonObject { ["tipo"] = "erro", ["motivo"] = "pedido_incompleto" };
        }

        (int status, JsonObject corpo) = _aoPedido is null
            ? (501, new JsonObject { ["erro"] = "este canal não atende pedidos" })
            : await _aoPedido(nome, dados, fim);
        return new JsonObject { ["tipo"] = "resposta", ["id"] = id, ["status"] = status, ["corpo"] = corpo };
    }

    private async Task<JsonObject> ReceberEventoAsync(JsonObject? evento)
    {
        if (evento is not null && Encoding.UTF8.GetByteCount(evento.ToJsonString()) > MaximoDoEvento)
        {
            return new JsonObject { ["tipo"] = "erro", ["motivo"] = "evento_grande_demais" };
        }

        if (Motivo(evento) is { } motivo)
        {
            return new JsonObject { ["tipo"] = "erro", ["motivo"] = motivo };
        }

        long sequencia = evento!["sequence"]!.GetValue<long>();
        if (sequencia <= UltimaSequencia)
        {
            return new JsonObject { ["tipo"] = "ack", ["sequencia"] = sequencia };
        }

        // Só confirma depois de o evento estar na fila do núcleo (em disco): queda aqui não perde nada.
        await _aoEvento((JsonObject)evento.DeepClone());
        if (Texto(evento, "type") == "execucao.concluida")
        {
            FimDeclarado = evento["payload"]?.DeepClone() as JsonObject;
        }

        UltimaSequencia = sequencia;
        return new JsonObject { ["tipo"] = "ack", ["sequencia"] = sequencia };
    }

    /// <summary><c>null</c> se o envelope passa na conferência mínima; senão, o motivo.</summary>
    internal static string? Motivo(JsonObject? evento)
    {
        if (evento is null)
        {
            return "sem_evento";
        }

        if (Texto(evento, "protocol_version") != Versao)
        {
            return "versao_invalida";
        }

        if (evento["sequence"] is not JsonValue valor || !valor.TryGetValue(out long sequencia) || sequencia < 1)
        {
            return "sequencia_invalida";
        }

        if (Texto(evento, "type") is not { } tipo || !Tipos.Contains(tipo))
        {
            return "tipo_invalido";
        }

        if (Texto(evento, "event_id") is null || Texto(evento, "occurred_at") is null || evento["payload"] is not JsonObject)
        {
            return "evento_incompleto";
        }

        return null;
    }

    private async Task MandarComandosAsync(NamedPipeServerStream pipe, CancellationToken fim)
    {
        while (true)
        {
            JsonObject? comando;
            lock (_trava)
            {
                _comandos.TryDequeue(out comando);
            }

            if (comando is null)
            {
                return;
            }

            await EscreverAsync(pipe, new JsonObject { ["tipo"] = "comando", ["comando"] = comando }, fim);
        }
    }

    private bool TokenConfere(string? recebido)
    {
        if (recebido is null)
        {
            return false;
        }

        byte[] a = Encoding.UTF8.GetBytes(recebido);
        byte[] b = Encoding.UTF8.GetBytes(_token);
        return a.Length == b.Length && CryptographicOperations.FixedTimeEquals(a, b);
    }

    private static async Task EscreverAsync(NamedPipeServerStream pipe, JsonObject mensagem, CancellationToken fim)
    {
        byte[] linha = Encoding.UTF8.GetBytes(mensagem.ToJsonString() + "\n");
        await pipe.WriteAsync(linha, fim);
        await pipe.FlushAsync(fim);
    }

    private static string? Texto(JsonNode? no, string campo) => Protocolo.Protocolo.Texto(no, campo);

    /// <summary><paramref name="pid"/> é <paramref name="raiz"/> ou desce dela (até 8 gerações).</summary>
    internal static bool DescendeDe(int pid, int raiz)
    {
        if (pid == raiz)
        {
            return true;
        }

        Dictionary<int, int> pais = Pais();
        int atual = pid;
        for (int geracao = 0; geracao < 8; geracao++)
        {
            if (!pais.TryGetValue(atual, out int pai) || pai == 0 || pai == atual)
            {
                return false;
            }

            if (pai == raiz)
            {
                return true;
            }

            atual = pai;
        }

        return false;
    }

    private static Dictionary<int, int> Pais()
    {
        var pais = new Dictionary<int, int>();
        using SafeFileHandle foto = CreateToolhelp32Snapshot(0x00000002, 0);
        if (foto.IsInvalid)
        {
            return pais;
        }

        var entrada = new EntradaDeProcesso { Tamanho = (uint)Marshal.SizeOf<EntradaDeProcesso>() };
        if (!Process32FirstW(foto, ref entrada))
        {
            return pais;
        }

        do
        {
            pais[(int)entrada.Pid] = (int)entrada.PidDoPai;
        }
        while (Process32NextW(foto, ref entrada));
        return pais;
    }

    /// <summary>Lê linhas de até <see cref="MaximoDaLinha"/> bytes; mais que isso fecha a conexão.</summary>
    private sealed class LeitorDeLinhas(Stream fluxo)
    {
        private readonly byte[] _bloco = new byte[8192];
        private readonly MemoryStream _acumulado = new();

        public async Task<JsonObject?> LerAsync(CancellationToken fim)
        {
            while (true)
            {
                byte[] dados = _acumulado.GetBuffer();
                int fimDaLinha = Array.IndexOf(dados, (byte)'\n', 0, (int)_acumulado.Length);
                if (fimDaLinha >= 0)
                {
                    string linha = Encoding.UTF8.GetString(dados, 0, fimDaLinha);
                    byte[] resto = dados.AsSpan(fimDaLinha + 1, (int)_acumulado.Length - fimDaLinha - 1).ToArray();
                    _acumulado.SetLength(0);
                    _acumulado.Write(resto);
                    return JsonNode.Parse(linha, documentOptions: new JsonDocumentOptions { MaxDepth = 64 }) as JsonObject
                        ?? throw new JsonException("a linha não é um objeto");
                }

                if (_acumulado.Length > MaximoDaLinha)
                {
                    throw new IOException("linha acima do limite");
                }

                int lidos = await fluxo.ReadAsync(_bloco, fim);
                if (lidos == 0)
                {
                    return null;
                }

                _acumulado.Write(_bloco, 0, lidos);
            }
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct EntradaDeProcesso
    {
        public uint Tamanho;
        public uint Uso;
        public uint Pid;
        public nint HeapPadrao;
        public uint IdDoModulo;
        public uint Threads;
        public uint PidDoPai;
        public int Prioridade;
        public uint Flags;

        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
        public string Executavel;
    }

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool GetNamedPipeClientProcessId(SafePipeHandle pipe, out uint pid);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static partial SafeFileHandle CreateToolhelp32Snapshot(uint flags, uint pid);

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool Process32FirstW(SafeFileHandle foto, ref EntradaDeProcesso entrada);

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool Process32NextW(SafeFileHandle foto, ref EntradaDeProcesso entrada);
}
