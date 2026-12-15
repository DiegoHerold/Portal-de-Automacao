using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>O que chegou: o arquivo inteiro e conferido, e de onde a última conexão continuou.</summary>
public sealed record ResultadoDoRecebimento(string Arquivo, long Tamanho, string Sha256, long RetomadoDe);

/// <summary>
/// Quem recebe em <c>biason-transferencia/1</c> (<see cref="ProtocoloDaTransferencia"/>). Só aceita o certificado com a
/// impressão que o Portal repassou, prova o token por HMAC (o token não passa na conexão), grava em
/// <c>&lt;arquivo&gt;.parcial</c> e, se a conexão cair, reconecta pedindo <c>desde</c> = o que já tem (algumas vezes, com
/// espera crescente, dentro da validade). No fim confere o SHA-256 do arquivo inteiro: diferente, apaga e falha com
/// <c>DADOS_INTEGRIDADE</c>. Antes de começar confere o espaço livre (o dobro do tamanho).
/// </summary>
public sealed class DestinatarioDaTransferencia
{
    public static readonly TimeSpan PrazoDaConexao = TimeSpan.FromSeconds(10);

    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly Func<string, long> _espacoLivre;

    /// <param name="espacoLivre">Bytes livres no disco da pasta (outro só nos testes).</param>
    public DestinatarioDaTransferencia(Registro registro, TimeProvider relogio, Func<string, long>? espacoLivre = null)
    {
        _registro = registro;
        _relogio = relogio;
        _espacoLivre = espacoLivre ?? EspacoLivre;
    }

    /// <summary>Quantas vezes reconecta depois de uma queda (além da primeira conexão).</summary>
    public int Reconexoes { get; init; } = 5;

    /// <summary>A primeira espera entre reconexões (dobra a cada vez).</summary>
    public TimeSpan PrimeiraEspera { get; init; } = TimeSpan.FromSeconds(1);

    /// <param name="arquivo">O destino final (o parcial fica ao lado, com <c>.parcial</c>).</param>
    /// <param name="progresso">Bytes que já estão no disco e o total.</param>
    /// <exception cref="FalhaDosDados">Vencida, sem espaço, certificado ou prova recusados, integridade, ou caiu de vez.</exception>
    public async Task<ResultadoDoRecebimento> ReceberAsync(string operacaoId, TransferenciaDoPedido transferencia, string arquivo,
        Action<long, long>? progresso, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(transferencia);
        if (transferencia.Porta is not { } porta || transferencia.Impressao is not { } impressao || transferencia.Enderecos.Count == 0)
        {
            throw new FalhaDosDados(CodigosDosDados.PedidoInvalido, "faltam endereços, porta ou impressão do outro Agent", recusado: true);
        }

        string parcial = arquivo + ".parcial";
        Directory.CreateDirectory(Path.GetDirectoryName(arquivo)!);
        if (File.Exists(arquivo))
        {
            // Já chegou numa volta anterior: vale se confere com o que o Portal repassou; senão, recomeça.
            string jaTem = await Sha256Async(arquivo, cancelamento);
            if (transferencia.Sha256 is { } esperado && jaTem == esperado)
            {
                return new ResultadoDoRecebimento(arquivo, new FileInfo(arquivo).Length, jaTem, new FileInfo(arquivo).Length);
            }

            File.Delete(arquivo);
        }

        if (transferencia.Tamanho is { } previsto)
        {
            ConferirEspaco(arquivo, previsto, Tamanho(parcial));
        }

        string? ultimoErro = null;
        bool espacoConferido = transferencia.Tamanho is not null;
        TimeSpan espera = PrimeiraEspera;
        for (int tentativa = 0; tentativa <= Reconexoes; tentativa++)
        {
            if (tentativa > 0)
            {
                TimeSpan resta = transferencia.Validade - _relogio.GetUtcNow();
                if (resta <= TimeSpan.Zero)
                {
                    break;
                }

                await Task.Delay(espera < resta ? espera : resta, _relogio, cancelamento);
                espera += espera;
            }

            if (transferencia.Validade <= _relogio.GetUtcNow())
            {
                break;
            }

            foreach (string endereco in transferencia.Enderecos)
            {
                cancelamento.ThrowIfCancellationRequested();
                Sessao sessao;
                try
                {
                    sessao = await ConectarAsync(endereco, porta, impressao, cancelamento);
                }
                catch (Exception ex) when (ex is SocketException or IOException or OperationCanceledException && !cancelamento.IsCancellationRequested)
                {
                    ultimoErro = $"{endereco}:{porta}: {Motivo(ex)}";
                    continue;
                }

                await using (sessao)
                {
                    try
                    {
                        if (sessao.CertificadoRecusado)
                        {
                            throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou,
                                $"o certificado de {endereco}:{porta} não é o que o Portal repassou (impressão diferente); nada foi recebido");
                        }

                        ResultadoDoRecebimento? pronto = await ReceberNaSessaoAsync(sessao, operacaoId, transferencia, impressao, arquivo, parcial,
                            !espacoConferido, progresso, cancelamento);
                        if (pronto is not null)
                        {
                            return pronto;
                        }
                    }
                    catch (Exception ex) when (ex is IOException or SocketException or OperationCanceledException && !cancelamento.IsCancellationRequested)
                    {
                        ultimoErro = $"{endereco}:{porta}: {Motivo(ex)}";
                        _registro.Aviso("dados.transferencia_queda", "a conexão com o outro Agent caiu no meio; reconecta de onde parou",
                            new { operacao_id = operacaoId, endereco, porta, tem = Tamanho(parcial), erro = Motivo(ex) });
                        espacoConferido = true;
                    }
                }

                break; // conectou e caiu: a próxima volta começa pelo mesmo endereço
            }
        }

        if (transferencia.Validade <= _relogio.GetUtcNow())
        {
            throw new FalhaDosDados(CodigosDosDados.TransferenciaVencida,
                $"a validade da transferência passou antes de o arquivo chegar inteiro (no disco: {Tamanho(parcial)} bytes, para retomar)");
        }

        throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou,
            $"não deu para buscar o arquivo do outro Agent ({ultimoErro ?? "sem resposta"}); sem rota direta entre as máquinas, use um backup numa pasta de rede autorizada");
    }

    /// <returns><c>null</c> se a conexão acabou antes do fim (a próxima volta retoma).</returns>
    private async Task<ResultadoDoRecebimento?> ReceberNaSessaoAsync(Sessao sessao, string operacaoId, TransferenciaDoPedido transferencia,
        string impressao, string arquivo, string parcial, bool conferirEspaco, Action<long, long>? progresso, CancellationToken cancelamento)
    {
        SslStream tls = sessao.Tls;
        JsonObject? desafioNaLinha;
        using (var aperto = CancellationTokenSource.CreateLinkedTokenSource(cancelamento))
        {
            aperto.CancelAfter(RemetenteDaTransferencia.PrazoDoAperto);
            desafioNaLinha = await LerLinhaAsync(tls, aperto.Token);
        }

        byte[] desafio;
        try
        {
            desafio = Convert.FromBase64String(P.Texto(desafioNaLinha, "desafio") ?? "");
        }
        catch (FormatException)
        {
            desafio = [];
        }

        if (desafioNaLinha is null || desafio.Length != 32)
        {
            throw new IOException("o outro Agent não mandou o desafio");
        }

        long tem = Tamanho(parcial);
        if (transferencia.Tamanho is { } previsto && tem > previsto)
        {
            File.Delete(parcial);
            tem = 0;
        }

        await ProtocoloDaTransferencia.EscreverLinhaAsync(tls, new JsonObject
        {
            ["operacao_id"] = operacaoId,
            ["prova"] = ProtocoloDaTransferencia.Prova(transferencia.Token, desafio, operacaoId, impressao),
            ["desde"] = tem,
        }, cancelamento);

        JsonObject? cabecalho;
        using (var aperto = CancellationTokenSource.CreateLinkedTokenSource(cancelamento))
        {
            aperto.CancelAfter(RemetenteDaTransferencia.PrazoDoAperto);
            cabecalho = await LerLinhaAsync(tls, aperto.Token);
        }

        if (cabecalho is null)
        {
            // Fechou sem responder: a prova não valeu (token ou operação diferentes). Tentar de novo não muda nada.
            throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou,
                "o outro Agent recusou a prova da operação (token ou operação diferentes); peça uma nova autorização no Portal");
        }

        if (cabecalho["tamanho"] is not JsonValue t || !t.TryGetValue(out long tamanho) || tamanho < 0
            || P.Texto(cabecalho, "sha256") is not { } sha256 || !PedidoDeDados.Sha256Valido(sha256)
            || cabecalho["desde"] is not JsonValue d || !d.TryGetValue(out long desde) || desde < 0 || desde > tem)
        {
            throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou, "o outro Agent respondeu fora do protocolo biason-transferencia/1");
        }

        if ((transferencia.Sha256 is { } esperado && esperado != sha256) || (transferencia.Tamanho is { } combinado && combinado != tamanho))
        {
            throw new FalhaDosDados(CodigosDosDados.Integridade, "o arquivo que o outro Agent oferece não é o que o Portal repassou (tamanho ou SHA-256)");
        }

        if (conferirEspaco)
        {
            ConferirEspaco(arquivo, tamanho, tem);
        }

        await using (var destino = new FileStream(parcial, FileMode.OpenOrCreate, FileAccess.Write, FileShare.None))
        {
            destino.SetLength(desde); // o outro lado decide de onde continua (nunca além do que já está aqui)
            destino.Seek(desde, SeekOrigin.Begin);
            long recebidos = desde;
            progresso?.Invoke(recebidos, tamanho);
            byte[] bloco = new byte[81_920];
            while (recebidos < tamanho)
            {
                int lidos = await tls.ReadAsync(bloco.AsMemory(0, (int)Math.Min(bloco.Length, tamanho - recebidos)), cancelamento);
                if (lidos == 0)
                {
                    await destino.FlushAsync(cancelamento);
                    _registro.Aviso("dados.transferencia_queda", "a conexão com o outro Agent fechou antes do fim; reconecta de onde parou",
                        new { operacao_id = operacaoId, tem = recebidos, tamanho });
                    return null;
                }

                await destino.WriteAsync(bloco.AsMemory(0, lidos), cancelamento);
                recebidos += lidos;
                progresso?.Invoke(recebidos, tamanho);
            }

            await destino.FlushAsync(cancelamento);
            destino.Flush(flushToDisk: true);
        }

        string medido = await Sha256Async(parcial, cancelamento);
        if (!CryptographicOperations.FixedTimeEquals(System.Text.Encoding.ASCII.GetBytes(medido), System.Text.Encoding.ASCII.GetBytes(sha256)))
        {
            File.Delete(parcial);
            _registro.Aviso("dados.transferencia_integridade", "o arquivo recebido não confere com o SHA-256 do outro Agent; apagado",
                new { operacao_id = operacaoId, tamanho });
            throw new FalhaDosDados(CodigosDosDados.Integridade, "o arquivo recebido não confere com o SHA-256 anunciado; foi apagado");
        }

        File.Move(parcial, arquivo, overwrite: true);
        _registro.Info("dados.transferencia_recebida", "arquivo recebido inteiro e conferido",
            new { operacao_id = operacaoId, tamanho, retomado_de = desde });
        return new ResultadoDoRecebimento(arquivo, tamanho, medido, desde);
    }

    private static async Task<Sessao> ConectarAsync(string endereco, int porta, string impressao, CancellationToken cancelamento)
    {
        var cliente = new TcpClient { NoDelay = true };
        try
        {
            using (var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento))
            {
                prazo.CancelAfter(PrazoDaConexao);
                await cliente.ConnectAsync(endereco, porta, prazo.Token);
            }

            var sessao = new Sessao(cliente, impressao);
            try
            {
                using var aperto = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
                aperto.CancelAfter(RemetenteDaTransferencia.PrazoDoAperto);
                await sessao.Tls.AuthenticateAsClientAsync(sessao.Opcoes, aperto.Token);
            }
            catch (AuthenticationException) when (sessao.CertificadoRecusado)
            {
                // Quem chama vê CertificadoRecusado e para de vez.
            }
            catch (AuthenticationException ex)
            {
                await sessao.DisposeAsync();
                throw new IOException($"o TLS com o outro Agent falhou: {ex.Message}", ex);
            }
            catch
            {
                await sessao.DisposeAsync();
                throw;
            }

            return sessao;
        }
        catch
        {
            cliente.Dispose();
            throw;
        }
    }

    private static async Task<JsonObject?> LerLinhaAsync(Stream fluxo, CancellationToken cancelamento)
    {
        try
        {
            return await ProtocoloDaTransferencia.LerLinhaAsync(fluxo, cancelamento);
        }
        catch (InvalidDataException ex)
        {
            throw new FalhaDosDados(CodigosDosDados.TransferenciaFalhou, $"o outro Agent respondeu fora do protocolo: {ex.Message}");
        }
    }

    /// <summary>
    /// Há espaço para <paramref name="tamanho"/> bytes e para restaurá-los (o dobro, menos o que já está no disco)? Senão,
    /// <c>DADOS_SEM_ESPACO</c> (recusado se nada chegou ainda). Vale também para o arquivo enviado pelo Portal (ADR-075).
    /// </summary>
    internal void ConferirEspaco(string arquivo, long tamanho, long jaTem)
    {
        long livre = _espacoLivre(Path.GetDirectoryName(Path.GetFullPath(arquivo))!);
        long precisa = Math.Max(0, 2 * tamanho - jaTem);
        if (livre < precisa)
        {
            throw new FalhaDosDados(CodigosDosDados.SemEspaco,
                $"espaço livre insuficiente para receber: precisa de {precisa} bytes (o dobro do arquivo), há {livre}", recusado: jaTem == 0);
        }
    }

    public static long EspacoLivre(string pasta)
    {
        try
        {
            return new DriveInfo(Path.GetPathRoot(Path.GetFullPath(pasta))!).AvailableFreeSpace;
        }
        catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException)
        {
            return long.MaxValue; // sem como medir: a gravação diz se faltar
        }
    }

    public static async Task<string> Sha256Async(string arquivo, CancellationToken cancelamento)
    {
        await using var fluxo = new FileStream(arquivo, FileMode.Open, FileAccess.Read, FileShare.Read, 81_920, FileOptions.SequentialScan);
        return Convert.ToHexStringLower(await SHA256.HashDataAsync(fluxo, cancelamento));
    }

    private static long Tamanho(string arquivo) => File.Exists(arquivo) ? new FileInfo(arquivo).Length : 0;

    private static string Motivo(Exception ex) => ex switch
    {
        SocketException s => s.SocketErrorCode.ToString(),
        OperationCanceledException => "tempo esgotado",
        _ => ex.Message,
    };

    /// <summary>Uma conexão TLS com o outro Agent e se o certificado foi recusado pela impressão.</summary>
    private sealed class Sessao : IAsyncDisposable
    {
        private readonly TcpClient _cliente;

        public Sessao(TcpClient cliente, string impressao)
        {
            _cliente = cliente;
            SslClientAuthenticationOptions padrao = ProtocoloDaTransferencia.OpcoesDoCliente(impressao);
            RemoteCertificateValidationCallback conferir = padrao.RemoteCertificateValidationCallback!;
            padrao.RemoteCertificateValidationCallback = (origem, certificado, cadeia, erros) =>
            {
                bool aceito = conferir(origem, certificado, cadeia, erros);
                CertificadoRecusado = !aceito;
                return aceito;
            };
            Opcoes = padrao;
            Tls = new SslStream(cliente.GetStream(), leaveInnerStreamOpen: false);
        }

        public SslStream Tls { get; }

        public SslClientAuthenticationOptions Opcoes { get; }

        public bool CertificadoRecusado { get; private set; }

        public async ValueTask DisposeAsync()
        {
            await Tls.DisposeAsync();
            _cliente.Dispose();
        }
    }
}
