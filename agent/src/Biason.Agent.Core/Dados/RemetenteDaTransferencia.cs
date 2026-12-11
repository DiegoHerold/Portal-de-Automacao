using System.Net;
using System.Net.NetworkInformation;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>Onde o outro Agent busca o arquivo (<c>resultado.ouvindo</c> do <c>exportar</c>).</summary>
public sealed record Ouvindo(IReadOnlyList<string> Enderecos, int Porta, string Impressao);

/// <summary>
/// Quem envia em <c>biason-transferencia/1</c> (<see cref="ProtocoloDaTransferencia"/>): uma porta TCP só durante a
/// validade, com TLS e o certificado da operação, uma conexão por vez. Fecha quando o arquivo foi inteiro (sucesso), na
/// validade (<c>DADOS_TRANSFERENCIA_VENCIDA</c>) ou no <c>descartar</c>. O arquivo é lido do disco a cada conexão, de
/// <c>desde</c> até o fim; o SHA-256 que vai no cabeçalho é o que o <c>exportar</c> mediu.
/// </summary>
public sealed class RemetenteDaTransferencia : IAsyncDisposable
{
    /// <summary>TLS e a prova têm este tempo; quem não termina sai e a próxima conexão entra.</summary>
    public static readonly TimeSpan PrazoDoAperto = TimeSpan.FromSeconds(15);

    /// <summary>Depois do último byte, quanto espera o outro lado fechar.</summary>
    public static readonly TimeSpan PrazoDoFim = TimeSpan.FromSeconds(10);

    private readonly string _operacaoId;
    private readonly string _token;
    private readonly string _arquivo;
    private readonly long _tamanho;
    private readonly string _sha256;
    private readonly DateTimeOffset _validade;
    private readonly int _porta;
    private readonly string _hostname;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly CancellationTokenSource _fim = new();
    private readonly TaskCompletionSource<string> _terminou = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private X509Certificate2? _certificado;
    private TcpListener? _ouvinte;
    private Task? _laco;
    private string? _impressao;
    private int _conexoes;

    public RemetenteDaTransferencia(string operacaoId, string token, string arquivo, long tamanho, string sha256, DateTimeOffset validade,
        int porta, string hostname, Registro registro, TimeProvider relogio)
    {
        _operacaoId = operacaoId;
        _token = token;
        _arquivo = arquivo;
        _tamanho = tamanho;
        _sha256 = sha256;
        _validade = validade;
        _porta = porta;
        _hostname = hostname;
        _registro = registro;
        _relogio = relogio;
    }

    public string OperacaoId => _operacaoId;

    /// <summary>Completa quando a porta fecha: <c>enviado</c>, <c>vencido</c> ou <c>descartado</c>.</summary>
    public Task<string> Terminou => _terminou.Task;

    /// <summary>Bytes mandados na conexão atual, e o total (para o registro).</summary>
    public Action<long, long>? Enviando { get; set; }

    /// <summary>Só nos testes: a primeira conexão cai de repente depois deste tanto de bytes (para conferir a retomada).</summary>
    internal long? CortarDepoisDe { get; set; }

    /// <summary>Quantas conexões passaram pela prova.</summary>
    public int Conexoes => _conexoes;

    /// <summary>Abre a porta e começa a esperar o outro Agent.</summary>
    /// <exception cref="FalhaDosDados">Validade vencida ou porta ocupada.</exception>
    public Ouvindo Abrir()
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        if (_validade <= agora)
        {
            throw new FalhaDosDados(CodigosDosDados.TransferenciaVencida, "a validade da transferência já passou");
        }

        _certificado = ProtocoloDaTransferencia.CriarCertificado(agora, _validade);
        _impressao = ProtocoloDaTransferencia.Impressao(_certificado);
        // Porta 0 (testes): só na volta da própria máquina, sem pedir nada ao firewall.
        var ouvinte = new TcpListener(_porta == 0 ? IPAddress.Loopback : IPAddress.Any, _porta) { ExclusiveAddressUse = true };
        try
        {
            ouvinte.Start(backlog: 1);
        }
        catch (SocketException ex)
        {
            _certificado.Dispose();
            throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou,
                ex.SocketErrorCode == SocketError.AddressAlreadyInUse
                    ? $"a porta de transferência {_porta} está em uso (outra transferência ou outro programa)"
                    : $"não deu para abrir a porta de transferência {_porta}: {ex.SocketErrorCode}");
        }

        _ouvinte = ouvinte;
        int porta = ((IPEndPoint)ouvinte.LocalEndpoint).Port;
        var ouvindo = new Ouvindo(Enderecos(_porta == 0, _hostname), porta, _impressao);
        _registro.Info("dados.transferencia_aberta", "porta de transferência aberta", new
        {
            operacao_id = _operacaoId,
            porta,
            impressao = _impressao,
            enderecos = ouvindo.Enderecos,
            validade = Tempo.Formatar(_validade),
            tamanho = _tamanho,
        });
        _laco = Task.Run(AtenderAsync);
        return ouvindo;
    }

    /// <summary>Os IPv4 desta máquina fora da volta (interfaces ligadas) e o nome; 127.0.0.1 só nos testes. Até 8.</summary>
    public static IReadOnlyList<string> Enderecos(bool soLocal, string hostname)
    {
        if (soLocal)
        {
            return ["127.0.0.1"];
        }

        var enderecos = new List<string>();
        try
        {
            foreach (NetworkInterface placa in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (placa.OperationalStatus != OperationalStatus.Up || placa.NetworkInterfaceType == NetworkInterfaceType.Loopback)
                {
                    continue;
                }

                foreach (UnicastIPAddressInformation ip in placa.GetIPProperties().UnicastAddresses)
                {
                    if (ip.Address.AddressFamily == AddressFamily.InterNetwork && !IPAddress.IsLoopback(ip.Address)
                        && !ip.Address.ToString().StartsWith("169.254.", StringComparison.Ordinal))
                    {
                        enderecos.Add(ip.Address.ToString());
                    }
                }
            }
        }
        catch (NetworkInformationException)
        {
            // Sem a lista das placas: vai o nome.
        }

        enderecos = enderecos.Distinct(StringComparer.Ordinal).Take(7).ToList();
        if (hostname.Length is >= 2 and <= 255)
        {
            enderecos.Add(hostname);
        }

        return enderecos.Count > 0 ? enderecos : ["localhost"];
    }

    /// <summary>Fecha a porta (o <c>descartar</c>, ou o núcleo parando). Conexão no meio cai.</summary>
    public async Task FecharAsync(string desfecho = "descartado")
    {
        _terminou.TrySetResult(desfecho);
        await _fim.CancelAsync();
        _ouvinte?.Stop();
        if (_laco is not null)
        {
            try
            {
                await _laco;
            }
            catch (Exception ex) when (ex is OperationCanceledException or ObjectDisposedException or SocketException)
            {
                // Fechando.
            }
        }
    }

    public async ValueTask DisposeAsync()
    {
        await FecharAsync();
        _certificado?.Dispose();
        _fim.Dispose();
    }

    private async Task AtenderAsync()
    {
        CancellationToken fim = _fim.Token;
        TimeSpan ate = _validade - _relogio.GetUtcNow();
        Task vencer = Task.Delay(ate > TimeSpan.Zero ? ate : TimeSpan.Zero, _relogio, fim);
        _ = vencer.ContinueWith(t =>
        {
            if (t.IsCanceled || !_terminou.TrySetResult("vencido"))
            {
                return;
            }

            _registro.Info("dados.transferencia_vencida", "a validade da transferência passou; porta fechada", new { operacao_id = _operacaoId });
            try
            {
                _fim.Cancel();
                _ouvinte?.Stop();
            }
            catch (ObjectDisposedException)
            {
                // Já fechado.
            }
        }, TaskScheduler.Default);

        try
        {
            while (!fim.IsCancellationRequested)
            {
                TcpClient cliente;
                try
                {
                    cliente = await _ouvinte!.AcceptTcpClientAsync(fim);
                }
                catch (Exception ex) when (ex is OperationCanceledException or ObjectDisposedException or SocketException or InvalidOperationException)
                {
                    break;
                }

                using (cliente)
                {
                    if (await UmaConexaoAsync(cliente, fim))
                    {
                        _registro.Info("dados.transferencia_enviada", "arquivo enviado inteiro ao outro Agent; porta fechada",
                            new { operacao_id = _operacaoId, tamanho = _tamanho });
                        _terminou.TrySetResult("enviado");
                        break;
                    }
                }
            }
        }
        finally
        {
            _ouvinte?.Stop();
            _terminou.TrySetResult("descartado");
        }
    }

    /// <returns><c>true</c>: mandou até o último byte e o outro lado fechou.</returns>
    private async Task<bool> UmaConexaoAsync(TcpClient cliente, CancellationToken fim)
    {
        string remoto = cliente.Client.RemoteEndPoint?.ToString() ?? "?";
        cliente.NoDelay = true;
        try
        {
            await using var tls = new SslStream(cliente.GetStream(), leaveInnerStreamOpen: false);
            long desde;
            using (var aperto = CancellationTokenSource.CreateLinkedTokenSource(fim))
            {
                aperto.CancelAfter(PrazoDoAperto);
                await tls.AuthenticateAsServerAsync(ProtocoloDaTransferencia.OpcoesDoServidor(_certificado!), aperto.Token);
                byte[] desafio = RandomNumberGenerator.GetBytes(32);
                await ProtocoloDaTransferencia.EscreverLinhaAsync(tls, new JsonObject { ["desafio"] = Convert.ToBase64String(desafio) }, aperto.Token);
                JsonObject? resposta = await ProtocoloDaTransferencia.LerLinhaAsync(tls, aperto.Token);
                bool mesmaOperacao = P.Texto(resposta, "operacao_id") == _operacaoId;
                bool provou = ProtocoloDaTransferencia.ProvaConfere(_token, desafio, _operacaoId, _impressao!, P.Texto(resposta, "prova"));
                if (resposta is null || !mesmaOperacao || !provou)
                {
                    _registro.Aviso("dados.transferencia_prova_recusada", "conexão sem a prova certa da operação; fechada sem resposta",
                        new { operacao_id = _operacaoId, remoto, mesma_operacao = mesmaOperacao });
                    await tls.ShutdownAsync(); // fecha o TLS direito: o outro lado lê o fim, sem confundir com queda de rede
                    return false;
                }

                desde = resposta["desde"] is JsonValue d && d.TryGetValue(out long pedido) && pedido >= 0 && pedido <= _tamanho ? pedido : 0;
            }

            Interlocked.Increment(ref _conexoes);
            await ProtocoloDaTransferencia.EscreverLinhaAsync(tls,
                new JsonObject { ["tamanho"] = _tamanho, ["sha256"] = _sha256, ["desde"] = desde }, fim);
            _registro.Info("dados.transferencia_enviando", "o outro Agent provou a operação; enviando",
                new { operacao_id = _operacaoId, remoto, desde, tamanho = _tamanho });

            long? cortar = CortarDepoisDe;
            CortarDepoisDe = null;
            await using (var origem = new FileStream(_arquivo, FileMode.Open, FileAccess.Read, FileShare.Read, 1, FileOptions.SequentialScan))
            {
                origem.Seek(desde, SeekOrigin.Begin);
                byte[] bloco = new byte[81_920];
                long enviados = 0;
                long falta = _tamanho - desde;
                while (falta > 0)
                {
                    int ler = (int)Math.Min(bloco.Length, falta);
                    if (cortar is { } limite)
                    {
                        ler = (int)Math.Min(ler, Math.Max(1, limite - enviados));
                    }

                    int lidos = await origem.ReadAsync(bloco.AsMemory(0, ler), fim);
                    if (lidos == 0)
                    {
                        throw new IOException("o arquivo exportado ficou menor do que o medido");
                    }

                    await tls.WriteAsync(bloco.AsMemory(0, lidos), fim);
                    enviados += lidos;
                    falta -= lidos;
                    Enviando?.Invoke(desde + enviados, _tamanho);
                    if (cortar is { } corte && enviados >= corte)
                    {
                        await tls.FlushAsync(fim);
                        cliente.Client.LingerState = new LingerOption(true, 0);
                        cliente.Client.Close(); // queda de repente: o outro lado retoma de onde parou
                        return false;
                    }
                }
            }

            await tls.FlushAsync(fim);
            using (var espera = CancellationTokenSource.CreateLinkedTokenSource(fim))
            {
                espera.CancelAfter(PrazoDoFim);
                try
                {
                    // O outro lado fecha depois de receber tudo; qualquer coisa a mais é ignorada.
                    byte[] resto = new byte[16];
                    while (await tls.ReadAsync(resto, espera.Token) > 0)
                    {
                    }
                }
                catch (Exception ex) when (ex is OperationCanceledException or IOException)
                {
                    // Não fechou a tempo ou fechou de repente: os bytes já foram todos.
                }
            }

            return true;
        }
        catch (Exception ex) when (ex is IOException or System.Security.Authentication.AuthenticationException or OperationCanceledException
                                       or InvalidDataException or SocketException or ObjectDisposedException)
        {
            if (!fim.IsCancellationRequested)
            {
                _registro.Aviso("dados.transferencia_conexao_caiu", "a conexão com o outro Agent caiu; a porta continua aberta até a validade",
                    new { operacao_id = _operacaoId, remoto, tipo = ex.GetType().Name, erro = ex.Message });
            }

            return false;
        }
    }
}
