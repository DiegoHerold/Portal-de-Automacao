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

/// <summary>Em que passo está o preparo de uma versão (o andamento do estado desejado, Fase 3).</summary>
public enum PassoDoPreparo
{
    /// <summary>Baixando o pacote (com o progresso de 0 a 100).</summary>
    Baixando,

    /// <summary>Conferindo o pacote (tamanho, SHA-256 e cada arquivo) ou a pasta já preparada.</summary>
    Verificando,
}

/// <summary>Avisa cada passo do preparo; <paramref name="progresso"/> só em <see cref="PassoDoPreparo.Baixando"/>.</summary>
public delegate void AndamentoDoPreparo(PassoDoPreparo passo, int? progresso);

/// <summary>Fase 4: cada passo do preparo de um pacote, para as etapas do relatório da implantação.</summary>
public enum PassoDoPacote
{
    /// <summary>A pasta da versão já existe: conferindo cada arquivo com o manifesto.</summary>
    ConferindoAPasta,

    /// <summary>O pacote inteiro já estava em <c>recebidos\</c> (de uma volta anterior): nada a baixar.</summary>
    JaRecebido,

    /// <summary>Baixando: os bytes no disco (com o que já tinha chegado antes) e o total.</summary>
    Baixando,

    /// <summary>O pacote chegou inteiro: conferindo o tamanho e o SHA-256 com o manifesto assinado.</summary>
    ConferindoOPacote,

    /// <summary>Extraindo numa pasta temporária, conferindo cada arquivo e movendo para a pasta da versão.</summary>
    Extraindo,
}

/// <summary>Avisa cada <see cref="PassoDoPacote"/>; <paramref name="bytes"/> e <paramref name="total"/> são os do download.</summary>
public delegate void PassosDoPacote(PassoDoPacote passo, long bytes, long total);

/// <summary>
/// Os pacotes das automações (plano, seções 5 e 9.1), em <c>automacoes\&lt;chave&gt;\&lt;versão&gt;\pacote\</c>, e os runtimes
/// (o Python, Fase 5), em <c>runtimes\&lt;chave&gt;\&lt;versão&gt;\</c>. Antes de qualquer coisa rodar: baixa o envelope
/// assinado e a declaração de chaves e confere a cadeia (raiz pinada → declaração → manifesto do tipo certo, assinado por
/// chave de papel <c>conteudo</c>), da chave e da versão pedidas. Automação: não abaixo do piso e do mesmo pacote da
/// oferta. Pasta já preparada: confere cada arquivo de novo. Senão baixa o ZIP, confere o SHA-256 e o tamanho, extrai numa
/// pasta parcial, confere cada arquivo e só então move.
/// <para>
/// O download continua de onde parou (Fase 3): cada tipo, chave e versão tem o seu arquivo em
/// <c>recebidos\&lt;tipo&gt;-&lt;chave&gt;@&lt;versão&gt;.parcial</c>, e o pedido seguinte leva <c>Range</c>. O arquivo só sai
/// depois de preparado ou se não conferir (aí recomeça do zero).
/// </para>
/// </summary>
public sealed class PacotesDeAutomacao
{
    public const string PastaDoPacote = "pacote";

    /// <summary>Um download parado há mais que isto (a versão saiu do estado desejado) é apagado.</summary>
    public static readonly TimeSpan GuardarParcial = TimeSpan.FromDays(7);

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

    /// <summary>A pasta de dados do Agent (<c>ProgramData\Portal Biason</c>, ou a dos testes).</summary>
    public string PastaDeDados => _dados;

    public string PastaDasAutomacoes => Path.Combine(_dados, "automacoes");

    public string PastaDosRuntimes => Path.Combine(_dados, "runtimes");

    /// <summary>Os venvs das versões Python (<see cref="AmbientesPython"/>).</summary>
    public string PastaDosAmbientes => Path.Combine(_dados, "ambientes");

    /// <summary>
    /// Os dados persistentes das automações (Agent 0.5.0): <c>dados-das-automacoes\&lt;chave&gt;\</c>, fora do pacote
    /// assinado, guardados entre execuções, versões e voltas de versão. A automação recebe o caminho em
    /// <c>PORTAL_PASTA_DE_DADOS</c> (o SDK dá em <c>a.pasta_de_dados()</c>).
    /// </summary>
    public string PastaDosDadosDasAutomacoes => PastasDoServico.Pasta(_dados, "dados-das-automacoes");

    /// <summary>O que apareceu dentro de uma pasta conferida sem estar no manifesto: guardado aqui, nunca apagado.</summary>
    public string PastaDaQuarentena => PastasDoServico.Pasta(_dados, "quarentena");

    /// <summary>A pasta de dados persistente de uma automação (a chave já passou pelo contrato: só letras, números, ponto, hífen e sublinhado).</summary>
    public string PastaDeDadosDa(string chave)
    {
        if (string.IsNullOrEmpty(chave) || chave.Length > 180 || chave.Any(c => !(char.IsAsciiLetterOrDigit(c) || c is '.' or '-' or '_')) || chave.Contains(".."))
        {
            throw new FalhaDoPacote(CodigosDeErro.ChaveInvalida, "chave de automação inválida para a pasta de dados");
        }

        return Path.Combine(PastaDosDadosDasAutomacoes, chave);
    }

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
        return PrepararAutomacaoAsync(portal, sessao, chave, versao, $"{rota}/manifesto", rota, sha256DaOferta, null, null, cancelamento);
    }

    public Task<PacoteInstalado> PrepararAntecipadoAsync(PortalHttps portal, string sessao, string chave, string versao,
                                                       CancellationToken cancelamento) =>
        PrepararAntecipadoAsync(portal, sessao, chave, versao, null, cancelamento);

    /// <param name="andamento">Cada passo (baixando com o progresso, verificando), para o andamento do estado desejado.</param>
    public Task<PacoteInstalado> PrepararAntecipadoAsync(PortalHttps portal, string sessao, string chave, string versao,
                                                       AndamentoDoPreparo? andamento, CancellationToken cancelamento) =>
        PrepararAntecipadoAsync(portal, sessao, chave, versao, andamento, null, cancelamento);

    /// <param name="passos">Fase 4: cada passo com os bytes de verdade (as etapas download, integridade e ambiente).</param>
    public Task<PacoteInstalado> PrepararAntecipadoAsync(PortalHttps portal, string sessao, string chave, string versao,
                                                       AndamentoDoPreparo? andamento, PassosDoPacote? passos, CancellationToken cancelamento)
    {
        string rota = $"{PortalHttps.Base}/preparos/{Uri.EscapeDataString(chave)}/{Uri.EscapeDataString(versao)}";
        return PrepararAutomacaoAsync(portal, sessao, chave, versao, $"{rota}/manifesto", $"{rota}/pacote", null, andamento, passos, cancelamento);
    }

    private Task<PacoteInstalado> PrepararAutomacaoAsync(PortalHttps portal, string sessao, string chave, string versao,
        string rotaManifesto, string rotaPacote, string? sha256Esperado, AndamentoDoPreparo? andamento, PassosDoPacote? passos,
        CancellationToken cancelamento)
    {
        if (!VersoesNoDisco.NomeValido(versao) || !NomeValido(chave))
        {
            throw new FalhaDoPacote(CodigosDeErro.ChaveInvalida, "chave ou versão fora do formato");
        }

        return PrepararAsync(
            new Pedido(portal, sessao, rotaManifesto, rotaPacote, TipoDePublicacao.Automacao, chave, versao, sha256Esperado,
                Path.Combine(PastaDasAutomacoes, chave, versao), PastaDoPacote, "PACKAGE_PREPARATION_FAILED", "PACKAGE_UNAVAILABLE", andamento, passos),
            cancelamento);
    }

    /// <summary>
    /// Um runtime (o Python das automações) na versão que o pacote assinado da automação pede. Não tem piso: cada automação
    /// fixa a dela, e versões diferentes ficam lado a lado.
    /// </summary>
    public Task<PacoteInstalado> PrepararRuntimeAsync(PortalHttps portal, string sessao, string chave, string versao, CancellationToken cancelamento) =>
        PrepararRuntimeAsync(portal, sessao, chave, versao, null, cancelamento);

    public Task<PacoteInstalado> PrepararRuntimeAsync(PortalHttps portal, string sessao, string chave, string versao, AndamentoDoPreparo? andamento,
                                                      CancellationToken cancelamento) =>
        PrepararRuntimeAsync(portal, sessao, chave, versao, andamento, null, cancelamento);

    /// <param name="passos">Fase 4: se o runtime foi baixado ou já estava pronto (a etapa pre_instalacao).</param>
    public Task<PacoteInstalado> PrepararRuntimeAsync(PortalHttps portal, string sessao, string chave, string versao, AndamentoDoPreparo? andamento,
                                                      PassosDoPacote? passos, CancellationToken cancelamento)
    {
        if (!VersoesNoDisco.NomeValido(versao) || !NomeValido(chave))
        {
            throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "chave ou versão do runtime fora do formato");
        }

        string rota = $"{PortalHttps.Base}/runtimes/{Uri.EscapeDataString(chave)}/{Uri.EscapeDataString(versao)}";
        return PrepararAsync(
            new Pedido(portal, sessao, $"{rota}/manifesto", $"{rota}/pacote", TipoDePublicacao.Runtime, chave, versao, null,
                Path.Combine(PastaDosRuntimes, chave, versao), "", "RUNTIME_PREPARATION_FAILED", "RUNTIME_UNAVAILABLE", andamento, passos),
            cancelamento);
    }

    /// <summary>O download (parcial ou inteiro) de um pacote em <c>recebidos\</c>.</summary>
    public string ArquivoRecebido(TipoDePublicacao tipo, string chave, string versao) =>
        Path.Combine(_dados, "recebidos", $"{tipo.ParaContrato()}-{chave}@{versao}.parcial");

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
            // Os dois pedidos ao mesmo tempo (0.5.3): um não depende do outro.
            Task<byte[]?> pedidoDoEnvelope = pedido.Portal.ObterAsync(pedido.RotaDoManifesto, pedido.Sessao, Limites.BytesDoEnvelope, cancelamento);
            Task<byte[]?> pedidoDaDeclaracao = pedido.Portal.ObterAsync($"{PortalHttps.Base}/confianca/declaracao", pedido.Sessao, Limites.BytesDaDeclaracao, cancelamento);
            byte[] envelope = await pedidoDoEnvelope
                ?? throw new FalhaDoPacote(pedido.CodigoIndisponivel, $"o Portal não entregou o manifesto assinado de {pedido.Chave} {pedido.Versao}");
            byte[] declaracao = await pedidoDaDeclaracao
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
            if (Directory.Exists(arquivos))
            {
                pedido.Andamento?.Invoke(PassoDoPreparo.Verificando, null);
                pedido.Passos?.Invoke(PassoDoPacote.ConferindoAPasta, 0, 0);
            }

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

        // Agent 0.5.0: o que a automação (ou um Python sem -B) deixou na pasta conferida vai para a quarentena, com os
        // caminhos, e nunca é apagado: era assim que o empresas.db da Integração sumia a cada volta. O que é assinado
        // continua conferido arquivo a arquivo; se ainda conferir, o pacote não é baixado de novo.
        GuardarOsAMais(arquivos, manifesto);
        try
        {
            VersaoInstalada.ConferirArquivos(arquivos, manifesto.Manifesto.Arquivos!);
            return true;
        }
        catch (PublicacaoRecusada ex)
        {
            _registro.Aviso("pacote.pasta_diferente", $"a pasta da versão não confere com o manifesto assinado ({ex.Message}); baixando de novo",
                new { pasta = arquivos, erro = ex.Message, chave = manifesto.Manifesto.Chave, versao = manifesto.Manifesto.Versao });
            ApagarPasta(destino);
            return false;
        }
    }

    /// <summary>Move para <c>quarentena\</c> os arquivos da pasta que o manifesto não lista (e as pastas vazias que sobrarem).</summary>
    private void GuardarOsAMais(string arquivos, ManifestoVerificado manifesto)
    {
        IReadOnlyList<string> aMais;
        try
        {
            aMais = VersaoInstalada.ArquivosAMais(arquivos, manifesto.Manifesto.Arquivos!);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return; // a conferência logo abaixo diz o que houve
        }

        if (aMais.Count == 0)
        {
            return;
        }

        string raiz = Path.GetFullPath(arquivos);
        string destino = Path.Combine(PastaDaQuarentena, manifesto.Manifesto.Chave, manifesto.Manifesto.Versao,
            _relogio.GetUtcNow().ToString("yyyyMMdd-HHmmss", System.Globalization.CultureInfo.InvariantCulture));
        var movidos = new List<string>();
        var falharam = new List<string>();
        foreach (string relativo in aMais)
        {
            string origem = Path.GetFullPath(Path.Combine(raiz, relativo));
            string alvo = Path.GetFullPath(Path.Combine(destino, relativo));
            if (!origem.StartsWith(raiz + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
                || !alvo.StartsWith(Path.GetFullPath(destino) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(alvo)!);
                File.SetAttributes(origem, FileAttributes.Normal);
                File.Move(origem, alvo);
                movidos.Add(relativo);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                falharam.Add($"{relativo}: {ex.Message}");
            }
        }

        foreach (string pasta in Directory.EnumerateDirectories(raiz, "*", SearchOption.AllDirectories).OrderByDescending(p => p.Length))
        {
            try
            {
                if (!Directory.EnumerateFileSystemEntries(pasta).Any())
                {
                    Directory.Delete(pasta);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // fica; a conferência não olha pastas vazias
            }
        }

        _registro.Aviso("pacote.arquivos_a_mais",
            $"{aMais.Count} arquivo(s) que o manifesto assinado não lista estavam na pasta da versão (a automação gravou dentro do pacote); " +
            $"foram guardados em {destino}. A automação deve gravar na pasta de dados (PORTAL_PASTA_DE_DADOS).",
            new
            {
                chave = manifesto.Manifesto.Chave,
                versao = manifesto.Manifesto.Versao,
                quarentena = destino,
                arquivos = movidos.Take(30).ToList(),
                total = aMais.Count,
                nao_movidos = falharam.Take(10).ToList(),
            });
    }

    private async Task BaixarEPrepararAsync(Pedido pedido, ManifestoVerificado manifesto, CancellationToken cancelamento)
    {
        string recebido = ArquivoRecebido(pedido.Tipo, pedido.Chave, pedido.Versao);
        Directory.CreateDirectory(Path.GetDirectoryName(recebido)!);
        ApagarParciaisVelhos(recebido);
        long tamanho = manifesto.Manifesto.Pacote!.Tamanho;

        // Fica para a próxima vez (continua com Range) se o download for cortado ou o Portal não entregar; sai depois de
        // preparado, ou se não conferir (o que está nele não serve: recomeça do zero).
        bool apagar = false;
        try
        {
            await using (var arquivo = new FileStream(recebido, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
            {
                int contado = Percentual(Math.Min(arquivo.Length, tamanho), tamanho);
                bool jaRecebido = tamanho > 0 && arquivo.Length == tamanho;
                pedido.Andamento?.Invoke(PassoDoPreparo.Baixando, contado);
                pedido.Passos?.Invoke(jaRecebido ? PassoDoPacote.JaRecebido : PassoDoPacote.Baixando, Math.Min(arquivo.Length, tamanho), tamanho);
                bool entregue = await pedido.Portal.BaixarRetomandoAsync(pedido.RotaDoPacote, pedido.Sessao, arquivo, tamanho, bytes =>
                {
                    int progresso = Percentual(bytes, tamanho);
                    if (progresso != contado)
                    {
                        contado = progresso;
                        pedido.Andamento?.Invoke(PassoDoPreparo.Baixando, progresso);
                    }

                    if (!jaRecebido)
                    {
                        pedido.Passos?.Invoke(PassoDoPacote.Baixando, bytes, tamanho);
                    }
                }, cancelamento);
                if (!entregue)
                {
                    throw new FalhaDoPacote(pedido.CodigoIndisponivel, $"o Portal não entregou o pacote de {pedido.Chave} {pedido.Versao}");
                }
            }

            pedido.Andamento?.Invoke(PassoDoPreparo.Verificando, null);
            pedido.Passos?.Invoke(PassoDoPacote.ConferindoOPacote, tamanho, tamanho);
            try
            {
                VerificadorDePublicacao.VerificarPacote(manifesto, recebido);
            }
            catch (PublicacaoRecusada ex)
            {
                apagar = true;
                throw new FalhaDoPacote(pedido.CodigoDeFalha, $"o pacote não confere com o manifesto: {ex.Message}");
            }

            pedido.Passos?.Invoke(PassoDoPacote.Extraindo, tamanho, tamanho);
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
                        apagar = true;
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
                apagar = true;
                throw new FalhaDoPacote(pedido.CodigoDeFalha, $"o que foi extraído não confere: {ex.Message}");
            }

            Directory.Move(parcial, pedido.Destino);
            apagar = true;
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
            if (apagar)
            {
                File.Delete(recebido);
            }
        }
    }

    private static int Percentual(long bytes, long tamanho) =>
        tamanho <= 0 ? 100 : (int)Math.Clamp(bytes * 100 / tamanho, 0, 100);

    /// <summary>Downloads parados há mais de <see cref="GuardarParcial"/> (a versão saiu do estado desejado) saem.</summary>
    private void ApagarParciaisVelhos(string menos)
    {
        try
        {
            foreach (string velho in Directory.EnumerateFiles(Path.GetDirectoryName(menos)!, "*.parcial"))
            {
                if (!string.Equals(velho, menos, StringComparison.OrdinalIgnoreCase)
                    && _relogio.GetUtcNow() - File.GetLastWriteTimeUtc(velho) > GuardarParcial)
                {
                    File.Delete(velho);
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _registro.Aviso("pacote.limpeza", "downloads parados não puderam ser apagados agora", new { erro = ex.Message });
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
        string CodigoIndisponivel,
        AndamentoDoPreparo? Andamento = null,
        PassosDoPacote? Passos = null);

    private sealed record EstadoDoConteudo(long SequenciaVista, IReadOnlyDictionary<string, string> Pisos)
    {
        public static readonly EstadoDoConteudo Vazio = new(0, new Dictionary<string, string>(StringComparer.Ordinal));
    }
}
