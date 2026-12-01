using System.Diagnostics;
using System.Text;

namespace Biason.Agent.Comum.Sessao;

/// <summary>A linha passou do tamanho máximo: quem lê derruba a conexão.</summary>
public sealed class LinhaGrandeDemaisException : IOException
{
    public LinhaGrandeDemaisException()
        : base("linha maior que o máximo do protocolo")
    {
    }

    public LinhaGrandeDemaisException(string mensagem)
        : base(mensagem)
    {
    }

    public LinhaGrandeDemaisException(string mensagem, Exception interna)
        : base(mensagem, interna)
    {
    }
}

/// <summary>
/// Linhas JSON sobre um fluxo (o pipe da sessão), dos dois lados: lê com limite de tamanho, escreve uma linha por vez
/// e mantém a conexão viva (<c>vivo</c> a cada intervalo; silêncio demais derruba).
/// </summary>
public sealed class CanalDeLinhas : IAsyncDisposable
{
    private static readonly UTF8Encoding Utf8Estrito = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    private readonly Stream _fluxo;
    private readonly int _tamanhoMaximo;
    private readonly byte[] _buffer;
    private readonly SemaphoreSlim _escrita = new(1, 1);
    private int _inicio;
    private int _fim;
    private long _ultimaLeitura = Stopwatch.GetTimestamp();

    public CanalDeLinhas(Stream fluxo, int tamanhoMaximo = ProtocoloDaSessao.TamanhoMaximoDaLinha)
    {
        ArgumentNullException.ThrowIfNull(fluxo);
        ArgumentOutOfRangeException.ThrowIfLessThan(tamanhoMaximo, 16);
        _fluxo = fluxo;
        _tamanhoMaximo = tamanhoMaximo;
        _buffer = new byte[tamanhoMaximo + 1 + 4096];
    }

    /// <summary>Quanto tempo desde a última linha recebida.</summary>
    public TimeSpan Silencio => Stopwatch.GetElapsedTime(Interlocked.Read(ref _ultimaLeitura));

    /// <summary>
    /// A próxima linha, sem o fim de linha; <c>null</c> quando o outro lado fecha. Linha maior que o máximo lança
    /// <see cref="LinhaGrandeDemaisException"/>; UTF-8 inválido lança <see cref="DecoderFallbackException"/>.
    /// </summary>
    public async Task<string?> LerLinhaAsync(CancellationToken cancelar)
    {
        while (true)
        {
            int fimDaLinha = Array.IndexOf(_buffer, (byte)'\n', _inicio, _fim - _inicio);
            if (fimDaLinha >= 0)
            {
                int tamanho = fimDaLinha - _inicio;
                if (tamanho > _tamanhoMaximo)
                {
                    throw new LinhaGrandeDemaisException();
                }

                if (tamanho > 0 && _buffer[fimDaLinha - 1] == (byte)'\r')
                {
                    tamanho--;
                }

                string linha = Utf8Estrito.GetString(_buffer, _inicio, tamanho);
                _inicio = fimDaLinha + 1;
                Interlocked.Exchange(ref _ultimaLeitura, Stopwatch.GetTimestamp());
                return linha;
            }

            if (_fim - _inicio > _tamanhoMaximo)
            {
                throw new LinhaGrandeDemaisException();
            }

            // Traz o que sobrou para o começo e lê mais.
            int pendente = _fim - _inicio;
            if (_inicio > 0)
            {
                Buffer.BlockCopy(_buffer, _inicio, _buffer, 0, pendente);
                _inicio = 0;
                _fim = pendente;
            }

            int lidos = await _fluxo.ReadAsync(_buffer.AsMemory(_fim, _buffer.Length - _fim), cancelar).ConfigureAwait(false);
            if (lidos == 0)
            {
                return null;
            }

            _fim += lidos;
            Interlocked.Exchange(ref _ultimaLeitura, Stopwatch.GetTimestamp());
        }
    }

    /// <summary>A próxima mensagem conhecida; tipos desconhecidos são pulados. <c>null</c> quando o outro lado fecha.</summary>
    public async Task<MensagemDaSessao?> LerAsync(CancellationToken cancelar)
    {
        while (true)
        {
            string? linha = await LerLinhaAsync(cancelar).ConfigureAwait(false);
            if (linha is null)
            {
                return null;
            }

            MensagemDaSessao? mensagem = ProtocoloDaSessao.Ler(linha);
            if (mensagem is not null)
            {
                return mensagem;
            }
        }
    }

    public async Task EnviarAsync(MensagemDaSessao mensagem, CancellationToken cancelar)
    {
        byte[] bytes = Utf8Estrito.GetBytes(ProtocoloDaSessao.Escrever(mensagem) + "\n");
        if (bytes.Length - 1 > _tamanhoMaximo)
        {
            throw new LinhaGrandeDemaisException($"mensagem {mensagem.Tipo} maior que o máximo do protocolo");
        }

        await _escrita.WaitAsync(cancelar).ConfigureAwait(false);
        try
        {
            await _fluxo.WriteAsync(bytes, cancelar).ConfigureAwait(false);
            await _fluxo.FlushAsync(cancelar).ConfigureAwait(false);
        }
        finally
        {
            _escrita.Release();
        }
    }

    /// <summary>
    /// Manda <c>vivo</c> a cada <paramref name="intervalo"/> e, se o outro lado ficar em silêncio mais que
    /// <paramref name="silencioMaximo"/>, cancela <paramref name="conexao"/>. Termina quando a conexão é cancelada.
    /// </summary>
    public async Task ManterVivoAsync(TimeSpan intervalo, TimeSpan silencioMaximo, CancellationTokenSource conexao)
    {
        ArgumentNullException.ThrowIfNull(conexao);
        TimeSpan passo = intervalo < TimeSpan.FromSeconds(1) ? intervalo : TimeSpan.FromSeconds(1);
        long ultimoEnvio = Stopwatch.GetTimestamp();
        try
        {
            while (!conexao.IsCancellationRequested)
            {
                await Task.Delay(passo, conexao.Token).ConfigureAwait(false);
                if (Silencio > silencioMaximo)
                {
                    await conexao.CancelAsync().ConfigureAwait(false);
                    return;
                }

                if (Stopwatch.GetElapsedTime(ultimoEnvio) >= intervalo)
                {
                    await EnviarAsync(new MensagemVivo(), conexao.Token).ConfigureAwait(false);
                    ultimoEnvio = Stopwatch.GetTimestamp();
                }
            }
        }
        catch (OperationCanceledException)
        {
        }
        catch (IOException)
        {
            await conexao.CancelAsync().ConfigureAwait(false);
        }
        catch (ObjectDisposedException)
        {
            await conexao.CancelAsync().ConfigureAwait(false);
        }
    }

    public async ValueTask DisposeAsync()
    {
        await _fluxo.DisposeAsync().ConfigureAwait(false);
        _escrita.Dispose();
    }
}
