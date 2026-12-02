using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Execucao;

/// <summary>Uma versão de automação (ou de runtime) pronta no disco, conferida pela cadeia inteira.</summary>
/// <param name="Pasta">A pasta com os arquivos do pacote (somente leitura para quem executa).</param>
public sealed record PacoteInstalado(string Pasta, ManifestoVerificado Manifesto);

public sealed class FalhaDoPacote(string codigo, string detalhe) : Exception($"{codigo}: {detalhe}")
{
    public string Codigo { get; } = codigo;
}

/// <summary>
/// Os pacotes das automações (plano, seções 5 e 9.1), em <c>automacoes\&lt;chave&gt;\&lt;versão&gt;\pacote\</c>, e os runtimes
/// (o Python, Fase 5), em <c>runtimes\&lt;chave&gt;\&lt;versão&gt;\</c>. Antes de qualquer coisa rodar: baixa o envelope
/// assinado e a declaração de chaves e confere a cadeia (raiz pinada → declaração → manifesto do tipo certo, assinado por
/// chave de papel <c>conteudo</c>), da chave e da versão pedidas. Automação: não abaixo do piso e do mesmo pacote da
/// oferta. Pasta já preparada: confere cada arquivo de novo. Senão baixa o ZIP, confere o SHA-256 e o tamanho, extrai numa
/// pasta parcial, confere cada arquivo e só então move.
/// </summary>
public sealed class PacotesDeAutomacao
{
    public const string PastaDoPacote = "pacote";

    private readonly string _dados;
    private readonly string? _arquivoDaRaiz;
    private readonly TimeProvider _relogio;
    private readonly Registro _registro;
    private readonly SemaphoreSlim _umPorVez = new(1, 1);

    public PacotesDeAutomacao(Configuracao config, TimeProvider relogio, Registro registro)
    {
        _dados = config.PastaDeDados;
        _arquivoDaRaiz = config.ArquivoDaRaiz;
        _relogio = relogio;
        _registro = registro;
    }

    public string PastaDasAutomacoes => Path.Combine(_dados, "automacoes");

    public string PastaDosRuntimes => Path.Combine(_dados, "runtimes");

    /// <summary>Os venvs das versões Python (<see cref="AmbientesPython"/>).</summary>
    public string PastaDosAmbientes => Path.Combine(_dados, "ambientes");

    private string ArquivoDoEstado => Path.Combine(_dados, "estado", "conteudo.json");

    /// <summary>O pacote da automação da tentativa (o mesmo da oferta).</summary>
    public Task<PacoteInstalado> PrepararAsync(
        PortalHttps portal,
        string sessao,
        string tentativa,
        string chave,
        string versao,
        string sha256DaOferta,
        CancellationToken cancelamento)
    {
        string rota = $"{PortalHttps.Base}/attempts/{Uri.EscapeDataString(tentativa)}/package";
        return PrepararAutomacaoAsync(portal, sessao, chave, versao, $"{rota}/manifesto", rota, sha256DaOferta, cancelamento);
    }

    public Task<PacoteInstalado> PrepararAntecipadoAsync(PortalHttps portal, string sessao, string chave, string versao,
                                                       CancellationToken cancelamento)
    {
        string rota = $"{PortalHttps.Base}/preparos/{Uri.EscapeDataString(chave)}/{Uri.EscapeDataString(versao)}";
        return PrepararAutomacaoAsync(portal, sessao, chave, versao, $"{rota}/manifesto", $"{rota}/pacote", null, cancelamento);
    }

    private Task<PacoteInstalado> PrepararAutomacaoAsync(PortalHttps portal, string sessao, string chave, string versao,
        string rotaManifesto, string rotaPacote, string? sha256Esperado, CancellationToken cancelamento)
    {
        if (!VersoesNoDisco.NomeValido(versao) || !NomeValido(chave))
        {
            throw new FalhaDoPacote("PACKAGE_PREPARATION_FAILED", "chave ou versão fora do formato");
        }

        return PrepararAsync(
            new Pedido(portal, sessao, rotaManifesto, rotaPacote, TipoDePublicacao.Automacao, chave, versao, sha256Esperado,
                Path.Combine(PastaDasAutomacoes, chave, versao), PastaDoPacote, "PACKAGE_PREPARATION_FAILED", "PACKAGE_UNAVAILABLE"),
            cancelamento);
    }

    /// <summary>
    /// Um runtime (o Python das automações) na versão que o pacote assinado da automação pede. Não tem piso: cada automação
    /// fixa a dela, e versões diferentes ficam lado a lado.
    /// </summary>
    public Task<PacoteInstalado> PrepararRuntimeAsync(PortalHttps portal, string sessao, string chave, string versao, CancellationToken cancelamento)
    {
        if (!VersoesNoDisco.NomeValido(versao) || !NomeValido(chave))
        {
            throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "chave ou versão do runtime fora do formato");
        }

        string rota = $"{PortalHttps.Base}/runtimes/{Uri.EscapeDataString(chave)}/{Uri.EscapeDataString(versao)}";
        return PrepararAsync(
            new Pedido(portal, sessao, $"{rota}/manifesto", $"{rota}/pacote", TipoDePublicacao.Runtime, chave, versao, null,
                Path.Combine(PastaDosRuntimes, chave, versao), "", "RUNTIME_PREPARATION_FAILED", "RUNTIME_UNAVAILABLE"),
            cancelamento);
    }

    /// <summary>
    /// Pasta local assinada (Fase 5c): o envelope da versão da tentativa, conferido pela cadeia inteira (raiz embutida,
    /// declaração, chave de conteúdo, assinatura) e pela identidade (tipo pasta, chave e versão da oferta). Os arquivos,
    /// quem confere é a janela, na pasta da máquina, antes de rodar (o núcleo não lê a pasta da pessoa).
    /// </summary>
    public async Task<ManifestoVerificado> VerificarPastaAsync(PortalHttps portal, string sessao, string tentativa, string chave, string versao,
        CancellationToken cancelamento)
    {
        string rota = $"{PortalHttps.Base}/attempts/{Uri.EscapeDataString(tentativa)}/pasta/manifesto";
        byte[] envelope = await portal.ObterAsync(rota, sessao, Limites.BytesDoEnvelope, cancelamento)
            ?? throw new FalhaDoPacote("PACKAGE_UNAVAILABLE", $"o Portal não entregou o manifesto assinado da pasta {chave} {versao}");
        byte[] declaracao = await portal.ObterAsync($"{PortalHttps.Base}/confianca/declaracao", sessao, Limites.BytesDaDeclaracao, cancelamento)
            ?? throw new FalhaDoPacote("PACKAGE_UNAVAILABLE", "o Portal não tem declaração de chaves");
        await _umPorVez.WaitAsync(cancelamento);
        try
        {
            EstadoDoConteudo estado = Ler();
            ManifestoVerificado manifesto;
            DeclaracaoVerificada declarada;
            try
            {
                var verificador = new VerificadorDePublicacao(LerRaiz(), _relogio);
                declarada = verificador.VerificarDeclaracao(declaracao, estado.SequenciaVista);
                manifesto = VerificadorDePublicacao.VerificarManifesto(envelope, declarada, null);
                VersaoInstalada.ConferirIdentidade(manifesto.Manifesto, TipoDePublicacao.Pasta, chave, versao);
            }
            catch (PublicacaoRecusada ex)
            {
                throw new FalhaDoPacote("PACKAGE_PREPARATION_FAILED", $"pasta assinada recusada ({ex.Codigo.ParaContrato()}): {ex.Message}");
            }

            Gravar(estado with { SequenciaVista = Math.Max(estado.SequenciaVista, declarada.Sequencia) });
            return manifesto;
        }
        finally
        {
            _umPorVez.Release();
        }
    }

    /// <summary>Antes de cada lançamento: cada arquivo da pasta ainda é o do manifesto (S7: na dúvida, não roda).</summary>
    public static void ConferirDeNovo(PacoteInstalado pacote)
    {
        try
        {
            VersaoInstalada.ConferirArquivos(pacote.Pasta, pacote.Manifesto.Manifesto.Arquivos!);
        }
        catch (PublicacaoRecusada ex)
        {
            throw new FalhaDoPacote("PACKAGE_PREPARATION_FAILED", $"a pasta da versão mudou depois de conferida: {ex.Message}");
        }
    }

    /// <summary>Apaga uma pasta mesmo com arquivos somente leitura (os pacotes são extraídos assim).</summary>
    public static void ApagarPasta(string pasta)
    {
        if (!Directory.Exists(pasta))
        {
            return;
        }

        foreach (string arquivo in Directory.EnumerateFiles(pasta, "*", SearchOption.AllDirectories))
        {
            File.SetAttributes(arquivo, FileAttributes.Normal);
        }

        Directory.Delete(pasta, recursive: true);
    }

    private async Task<PacoteInstalado> PrepararAsync(Pedido pedido, CancellationToken cancelamento)
    {
        await _umPorVez.WaitAsync(cancelamento);
        try
        {
            byte[] envelope = await pedido.Portal.ObterAsync(pedido.RotaDoManifesto, pedido.Sessao, Limites.BytesDoEnvelope, cancelamento)
                ?? throw new FalhaDoPacote(pedido.CodigoIndisponivel, $"o Portal não entregou o manifesto assinado de {pedido.Chave} {pedido.Versao}");
            byte[] declaracao = await pedido.Portal.ObterAsync($"{PortalHttps.Base}/confianca/declaracao", pedido.Sessao, Limites.BytesDaDeclaracao, cancelamento)
                ?? throw new FalhaDoPacote(pedido.CodigoIndisponivel, "o Portal não tem declaração de chaves");

            bool comPiso = pedido.Tipo == TipoDePublicacao.Automacao;
            EstadoDoConteudo estado = Ler();
            string? piso = comPiso ? estado.Pisos.GetValueOrDefault(pedido.Chave) : null;
            ManifestoVerificado manifesto;
            DeclaracaoVerificada declarada;
            try
            {
                var verificador = new VerificadorDePublicacao(LerRaiz(), _relogio);
                declarada = verificador.VerificarDeclaracao(declaracao, estado.SequenciaVista);
                manifesto = VerificadorDePublicacao.VerificarManifesto(envelope, declarada, piso);
                VersaoInstalada.ConferirIdentidade(manifesto.Manifesto, pedido.Tipo, pedido.Chave, pedido.Versao);
            }
            catch (PublicacaoRecusada ex)
            {
                throw new FalhaDoPacote(pedido.CodigoDeFalha, $"publicação recusada ({ex.Codigo.ParaContrato()}): {ex.Message}");
            }

            if (pedido.Sha256Esperado is { } esperado && !string.Equals(manifesto.Manifesto.Pacote!.Sha256, esperado, StringComparison.OrdinalIgnoreCase))
            {
                throw new FalhaDoPacote(pedido.CodigoDeFalha, "o manifesto assinado é de outro pacote que não o da oferta");
            }

            string arquivos = Path.Combine(pedido.Destino, pedido.Subpasta);
            if (!Conferida(pedido.Destino, arquivos, manifesto))
            {
                await BaixarEPrepararAsync(pedido, manifesto, cancelamento);
            }

            Gravar(estado with
            {
                SequenciaVista = Math.Max(estado.SequenciaVista, declarada.Sequencia),
                Pisos = comPiso
                    ? new Dictionary<string, string>(estado.Pisos, StringComparer.Ordinal) { [pedido.Chave] = Maior(piso, manifesto.Manifesto.VersaoMinima) }
                    : estado.Pisos,
            });
            return new PacoteInstalado(Path.GetFullPath(arquivos), manifesto);
        }
        finally
        {
            _umPorVez.Release();
        }
    }

    private bool Conferida(string destino, string arquivos, ManifestoVerificado manifesto)
    {
        if (!Directory.Exists(arquivos))
        {
            return false;
        }

        try
        {
            VersaoInstalada.ConferirArquivos(arquivos, manifesto.Manifesto.Arquivos!);
            return true;
        }
        catch (PublicacaoRecusada ex)
        {
            _registro.Aviso("pacote.pasta_diferente", "a pasta da versão não confere; baixando de novo", new { pasta = arquivos, erro = ex.Message });
            ApagarPasta(destino);
            return false;
        }
    }

    private async Task BaixarEPrepararAsync(Pedido pedido, ManifestoVerificado manifesto, CancellationToken cancelamento)
    {
        string recebidos = Path.Combine(_dados, "recebidos");
        Directory.CreateDirectory(recebidos);
        string recebido = Path.Combine(recebidos, $"{manifesto.Manifesto.Tipo.ParaContrato()}-{Guid.NewGuid():N}.zip");
        try
        {
            await using (var arquivo = new FileStream(recebido, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                if (!await pedido.Portal.BaixarAsync(pedido.RotaDoPacote, pedido.Sessao, arquivo, manifesto.Manifesto.Pacote!.Tamanho, cancelamento))
                {
                    throw new FalhaDoPacote(pedido.CodigoIndisponivel, $"o Portal não entregou o pacote de {pedido.Chave} {pedido.Versao}");
                }
            }

            try
            {
                VerificadorDePublicacao.VerificarPacote(manifesto, recebido);
            }
            catch (PublicacaoRecusada ex)
            {
                throw new FalhaDoPacote(pedido.CodigoDeFalha, $"o pacote não confere com o manifesto: {ex.Message}");
            }

            Directory.CreateDirectory(Path.GetDirectoryName(pedido.Destino)!);
            string parcial = Path.Combine(Path.GetDirectoryName(pedido.Destino)!, $".{Path.GetFileName(pedido.Destino)}.parcial");
            ApagarPasta(parcial);

            string arquivos = Path.GetFullPath(Path.Combine(parcial, pedido.Subpasta)).TrimEnd(Path.DirectorySeparatorChar);
            Directory.CreateDirectory(arquivos);
            using (ZipArchive zip = ZipFile.OpenRead(recebido))
            {
                foreach (ZipArchiveEntry entrada in zip.Entries)
                {
                    if (entrada.FullName.EndsWith('/'))
                    {
                        continue;
                    }

                    string caminho = Path.GetFullPath(Path.Combine(arquivos, entrada.FullName));
                    if (!caminho.StartsWith(arquivos + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new FalhaDoPacote(pedido.CodigoDeFalha, $"caminho fora da pasta: {entrada.FullName}");
                    }

                    Directory.CreateDirectory(Path.GetDirectoryName(caminho)!);
                    entrada.ExtractToFile(caminho, overwrite: false);
                    File.SetAttributes(caminho, FileAttributes.ReadOnly);
                }
            }

            try
            {
                VersaoInstalada.ConferirArquivos(arquivos, manifesto.Manifesto.Arquivos!);
            }
            catch (PublicacaoRecusada ex)
            {
                throw new FalhaDoPacote(pedido.CodigoDeFalha, $"o que foi extraído não confere: {ex.Message}");
            }

            Directory.Move(parcial, pedido.Destino);
            _registro.Info(pedido.Tipo == TipoDePublicacao.Runtime ? "runtime.preparado" : "pacote.preparado", "versão conferida e preparada", new
            {
                tipo = manifesto.Manifesto.Tipo.ParaContrato(),
                chave = manifesto.Manifesto.Chave,
                versao = manifesto.Manifesto.Versao,
                assinado_por = manifesto.AssinadoPor,
            });
        }
        finally
        {
            File.Delete(recebido);
        }
    }

    private static bool NomeValido(string chave) =>
        chave.Length is > 0 and <= 120 && chave.All(c => char.IsAsciiLetterLower(c) || char.IsAsciiDigit(c) || c is '.' or '_' or '-') && !chave.Contains("..", StringComparison.Ordinal);

    private static string Maior(string? a, string b)
    {
        return a is not null && VersaoSemVer.EhValida(a) && VersaoSemVer.Comparar(a, b) > 0 ? a : b;
    }

    private string? LerRaiz()
    {
        try
        {
            return _arquivoDaRaiz is { } arquivo && File.Exists(arquivo) ? File.ReadAllText(arquivo) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private EstadoDoConteudo Ler()
    {
        try
        {
            if (!File.Exists(ArquivoDoEstado))
            {
                return EstadoDoConteudo.Vazio;
            }

            JsonObject? lido = JsonNode.Parse(File.ReadAllText(ArquivoDoEstado)) as JsonObject;
            long sequencia = lido?["sequencia_vista"]?.GetValue<long>() ?? 0;
            var pisos = new Dictionary<string, string>(StringComparer.Ordinal);
            if (lido?["pisos"] is JsonObject guardados)
            {
                foreach ((string chave, JsonNode? valor) in guardados)
                {
                    if (valor?.GetValue<string>() is { } piso)
                    {
                        pisos[chave] = piso;
                    }
                }
            }

            return new EstadoDoConteudo(sequencia, pisos);
        }
        catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException or FormatException)
        {
            // Estado ilegível: começa do zero; a sequência e os pisos só sobem de novo.
            _registro.Aviso("pacote.estado_ilegivel", "o estado do conteúdo não pôde ser lido", new { erro = ex.Message });
            return EstadoDoConteudo.Vazio;
        }
    }

    private void Gravar(EstadoDoConteudo estado)
    {
        var pisos = new JsonObject();
        foreach ((string chave, string piso) in estado.Pisos)
        {
            pisos[chave] = piso;
        }

        ArquivoAtomico.GravarTexto(ArquivoDoEstado, new JsonObject { ["sequencia_vista"] = estado.SequenciaVista, ["pisos"] = pisos }.ToJsonString());
    }

    private sealed record Pedido(
        PortalHttps Portal,
        string Sessao,
        string RotaDoManifesto,
        string RotaDoPacote,
        TipoDePublicacao Tipo,
        string Chave,
        string Versao,
        string? Sha256Esperado,
        string Destino,
        string Subpasta,
        string CodigoDeFalha,
        string CodigoIndisponivel);

    private sealed record EstadoDoConteudo(long SequenciaVista, IReadOnlyDictionary<string, string> Pisos)
    {
        public static readonly EstadoDoConteudo Vazio = new(0, new Dictionary<string, string>(StringComparer.Ordinal));
    }
}
