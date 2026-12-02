using System.Collections.Concurrent;
using System.IO.Pipes;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela falando com o núcleo (Fase 5b), pelo pipe <c>PortalBiason.Janela</c> (só as contas que executam conectam): leva
/// a confirmação do Rodar e atende o <c>rodar</c>/<c>parar</c> das pastas locais (<see cref="RodadasLocais"/>). Reconecta
/// sozinha; sem o núcleo, o Rodar avisa que o serviço não respondeu.
/// </summary>
public sealed class ConexaoComONucleo : IDisposable
{
    public const string NomeDoPipe = "PortalBiason.Janela";
    public const int Versao = 1;

    private readonly string _nome;
    private readonly RodadasLocais _rodadas;
    private readonly CancellationTokenSource _parar = new();
    private readonly SemaphoreSlim _escrita = new(1, 1);
    private readonly ConcurrentDictionary<string, TaskCompletionSource> _confirmacoes = new(StringComparer.Ordinal);
    private NamedPipeClientStream? _pipe;

    public ConexaoComONucleo(RodadasLocais rodadas, string nome = NomeDoPipe)
    {
        _rodadas = rodadas;
        _nome = nome;
        _ = Task.Run(ManterAsync);
    }

    public bool Conectada => Volatile.Read(ref _pipe) is { IsConnected: true };

    /// <summary>Passa ao núcleo que a pessoa confirmou o Rodar desta automação local; espera a resposta.</summary>
    public async Task ConfirmarAsync(string automationId)
    {
        var resposta = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        _confirmacoes[automationId] = resposta;
        if (!await EnviarAsync(new JsonObject { ["tipo"] = "confirmar", ["automation_id"] = automationId }))
        {
            throw new InvalidOperationException("O serviço do Portal Biason não está respondendo nesta máquina.");
        }

        if (await Task.WhenAny(resposta.Task, Task.Delay(TimeSpan.FromSeconds(10))) != resposta.Task)
        {
            throw new InvalidOperationException("O serviço do Portal Biason não confirmou o Rodar.");
        }
    }

    public void Dispose()
    {
        _parar.Cancel();
        Volatile.Read(ref _pipe)?.Dispose();
    }

    private async Task<bool> EnviarAsync(JsonObject mensagem)
    {
        NamedPipeClientStream? pipe = Volatile.Read(ref _pipe);
        if (pipe is not { IsConnected: true })
        {
            return false;
        }

        byte[] linha = Encoding.UTF8.GetBytes(mensagem.ToJsonString() + "\n");
        await _escrita.WaitAsync();
        try
        {
            await pipe.WriteAsync(linha);
            await pipe.FlushAsync();
            return true;
        }
        catch (Exception ex) when (ex is IOException or ObjectDisposedException)
        {
            return false;
        }
        finally
        {
            _escrita.Release();
        }
    }

    private async Task ManterAsync()
    {
        while (!_parar.IsCancellationRequested)
        {
            // Identificação: o núcleo confere a conta pelo token, sem poder agir em nome dela.
            var pipe = new NamedPipeClientStream(".", _nome, PipeDirection.InOut, PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
            try
            {
                await pipe.ConnectAsync(2000, _parar.Token);
                Volatile.Write(ref _pipe, pipe);
                using var leitor = new StreamReader(pipe, new UTF8Encoding(false), detectEncodingFromByteOrderMarks: false, bufferSize: 4096, leaveOpen: true);
                await EnviarAsync(new JsonObject { ["tipo"] = "ola", ["versao"] = Versao });
                while (await leitor.ReadLineAsync(_parar.Token) is { } linha)
                {
                    if (linha.Length > 64 * 1024 || JsonNode.Parse(linha) is not JsonObject mensagem)
                    {
                        continue;
                    }

                    Tratar(mensagem);
                }
            }
            catch (Exception ex) when (ex is IOException or TimeoutException or OperationCanceledException or JsonException or UnauthorizedAccessException or ObjectDisposedException)
            {
                // Sem o núcleo (serviço parado, conta sem permissão): tenta de novo daqui a pouco.
            }
            finally
            {
                Volatile.Write(ref _pipe, null);
                await pipe.DisposeAsync();
            }

            try
            {
                await Task.Delay(TimeSpan.FromSeconds(5), _parar.Token);
            }
            catch (OperationCanceledException)
            {
                return;
            }
        }
    }

    private void Tratar(JsonObject mensagem)
    {
        string? tipo = mensagem["tipo"]?.GetValue<string>();
        switch (tipo)
        {
            case "confirmado" when mensagem["automation_id"]?.GetValue<string>() is { } automacao:
                if (_confirmacoes.TryRemove(automacao, out TaskCompletionSource? resposta))
                {
                    resposta.TrySetResult();
                }

                break;
            case "rodar":
                _rodadas.Rodar(mensagem, EnviarAsync);
                break;
            case "parar" when mensagem["id"]?.GetValue<string>() is { } id:
                _rodadas.Parar(id);
                break;
        }
    }
}
