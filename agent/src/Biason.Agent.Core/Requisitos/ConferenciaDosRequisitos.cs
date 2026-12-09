using System.Globalization;
using System.Net.Sockets;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Inventario;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Requisitos;

/// <summary>Um requisito que a máquina não atende (<c>motivos[]</c> de <c>nao_atende</c> no andamento).</summary>
public sealed record MotivoDeNaoAtender(string Requisito, string Detalhe);

/// <summary>
/// Fase 3 (ADR-058): antes de preparar uma versão, a máquina confere os <c>requisitos</c> que o estado desejado traz
/// (<c>contracts/desired-state/v1/README.md</c>), com o inventário de no máximo 5 minutos:
/// <list type="bullet">
/// <item>cada programa obrigatório, pelas regras do catálogo (sem regras: não conferido, não barra; quem distribuiu
/// já viu o aviso no Portal);</item>
/// <item>modo <c>tela</c> ou <c>navegador</c> precisa de Windows com área de trabalho
/// (<c>interactive_session_supported</c>);</item>
/// <item>cada acesso, por uma conexão TCP de até 5 s (<c>https</c> sem porta usa 443, <c>http</c> usa 80), sem mandar
/// nada por ela.</item>
/// </list>
/// Faltou algo: a lista de motivos (até 20, em português), e o item fica <c>nao_atende</c> sem ser preparado.
/// </summary>
public sealed class ConferenciaDosRequisitos
{
    public const int MaximoDeMotivos = 20;
    public const int MaximoDoRequisito = 120;
    public const int MaximoDoDetalhe = 300;

    public static readonly TimeSpan EsperaDoAcesso = TimeSpan.FromSeconds(5);

    private readonly Func<JsonObject?> _perfil;
    private readonly Func<string, int, CancellationToken, Task<string?>> _conectar;

    /// <param name="perfil">O <c>agent.profile.updated</c> recente (o do coletor, com no máximo 5 min).</param>
    /// <param name="conectar">Abre a conexão e devolve <c>null</c> se deu certo, ou o detalhe da falha (nos testes, outro).</param>
    public ConferenciaDosRequisitos(Func<JsonObject?> perfil, Func<string, int, CancellationToken, Task<string?>>? conectar = null)
    {
        _perfil = perfil;
        _conectar = conectar ?? ConectarAsync;
    }

    public async Task<IReadOnlyList<MotivoDeNaoAtender>> ConferirAsync(JsonObject requisitos, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(requisitos);
        var motivos = new List<MotivoDeNaoAtender>();
        JsonObject? perfil = await Task.Run(_perfil, cancelamento);

        string? modo = P.Texto(requisitos, "modo");
        if (modo is "tela" or "navegador"
            && perfil?["interactive_session_supported"] is JsonValue sessao && sessao.TryGetValue(out bool comSessao) && !comSessao)
        {
            motivos.Add(new MotivoDeNaoAtender(
                $"modo {modo}",
                $"Esta máquina não tem área de trabalho do Windows (sessão interativa): automação de {modo} não roda aqui."));
        }

        // Sem inventário (não deu para montar) os programas não são conferidos: na dúvida, não barra.
        if (perfil?["inventario"] is JsonObject inventario)
        {
            foreach (JsonNode? no in requisitos["programas"] as JsonArray ?? [])
            {
                if (ProgramaPedido.De(no) is not { Obrigatorio: true } pedido)
                {
                    continue;
                }

                ResultadoDaDeteccao resultado = Deteccao.Avaliar(pedido, inventario);
                if (resultado.Atende == false)
                {
                    motivos.Add(MotivoDoPrograma(pedido, resultado));
                }
            }
        }

        var enderecos = (requisitos["acessos"] as JsonArray ?? [])
            .Select(no => no is JsonValue valor && valor.TryGetValue(out string? texto) ? texto.Trim() : null)
            .Where(texto => !string.IsNullOrEmpty(texto))
            .Distinct(StringComparer.Ordinal)
            .Take(30)
            .Select(texto => texto!)
            .ToList();
        string?[] falhas = await Task.WhenAll(enderecos.Select(endereco => ConferirAcessoAsync(endereco, cancelamento)));
        for (int i = 0; i < enderecos.Count; i++)
        {
            if (falhas[i] is { } detalhe)
            {
                motivos.Add(new MotivoDeNaoAtender(enderecos[i], detalhe));
            }
        }

        return motivos
            .Take(MaximoDeMotivos)
            .Select(m => new MotivoDeNaoAtender(TextoDoContrato.Cortar(m.Requisito, MaximoDoRequisito), TextoDoContrato.Cortar(m.Detalhe, MaximoDoDetalhe)))
            .ToList();
    }

    /// <summary>
    /// <c>https://host[:porta][/caminho]</c>, <c>http://...</c> ou <c>host:porta</c>. <c>null</c>: fora do formato (não
    /// dá para conferir, então não barra; o Portal confere o formato no cadastro).
    /// </summary>
    public static (string Host, int Porta)? Endereco(string acesso)
    {
        ArgumentNullException.ThrowIfNull(acesso);
        string texto = acesso.Trim();
        if (texto.Contains("://", StringComparison.Ordinal))
        {
            if (!Uri.TryCreate(texto, UriKind.Absolute, out Uri? uri) || uri.Scheme is not ("https" or "http") || uri.IdnHost.Length == 0)
            {
                return null;
            }

            return (uri.IdnHost.Trim('[', ']'), uri.Port);
        }

        int separador = texto.LastIndexOf(':');
        if (separador <= 0 || separador == texto.Length - 1)
        {
            return null;
        }

        string host = texto[..separador].Trim('[', ']');
        bool portaValida = int.TryParse(texto[(separador + 1)..], NumberStyles.None, CultureInfo.InvariantCulture, out int porta) && porta is >= 1 and <= 65535;
        bool hostValido = host.Length is > 0 and <= 253 && host.All(c => char.IsAsciiLetterOrDigit(c) || c is '.' or '-' or '_' or ':');
        return portaValida && hostValido ? (host, porta) : null;
    }

    /// <summary>Abre uma conexão TCP de até 5 s e fecha sem mandar nada. <c>null</c>: alcançou.</summary>
    public static async Task<string?> ConectarAsync(string host, int porta, CancellationToken cancelamento)
    {
        using var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
        prazo.CancelAfter(EsperaDoAcesso);
        using var cliente = new TcpClient();
        try
        {
            await cliente.ConnectAsync(host, porta, prazo.Token);
            return null;
        }
        catch (OperationCanceledException) when (!cancelamento.IsCancellationRequested)
        {
            return $"Sem conexão em {EsperaDoAcesso.TotalSeconds:0} s.";
        }
        catch (SocketException ex)
        {
            return ex.SocketErrorCode switch
            {
                SocketError.HostNotFound or SocketError.NoData or SocketError.TryAgain => "O nome não foi achado (DNS).",
                SocketError.ConnectionRefused => "A conexão foi recusada.",
                SocketError.TimedOut => $"Sem conexão em {EsperaDoAcesso.TotalSeconds:0} s.",
                SocketError.NetworkUnreachable or SocketError.HostUnreachable => "Sem rota até o endereço.",
                _ => $"Sem conexão ({ex.SocketErrorCode}).",
            };
        }
    }

    private async Task<string?> ConferirAcessoAsync(string acesso, CancellationToken cancelamento)
    {
        if (Endereco(acesso) is not { } endereco)
        {
            return null;
        }

        return await _conectar(endereco.Host, endereco.Porta, cancelamento);
    }

    private static MotivoDeNaoAtender MotivoDoPrograma(ProgramaPedido pedido, ResultadoDaDeteccao resultado)
    {
        string requisito = pedido.Versao is null ? pedido.Chave : $"{pedido.Chave} {pedido.Versao}";
        string detalhe;
        if (!resultado.Encontrado)
        {
            detalhe = $"{pedido.Nome ?? pedido.Chave} não foi achado nesta máquina.";
        }
        else if (resultado.Versao is null)
        {
            detalhe = $"Achado {resultado.Achado} sem versão conhecida: não dá para conferir {pedido.Versao}.";
        }
        else
        {
            detalhe = $"Achado {resultado.Achado} {resultado.Versao}: a versão não cabe em {pedido.Versao}.";
        }

        return new MotivoDeNaoAtender(requisito, detalhe);
    }
}
