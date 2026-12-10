using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Implantacao;

/// <summary>Uma versão no registro local da implantação.</summary>
/// <param name="Situacao"><see cref="Disponivel"/>, <see cref="Reprovada"/> (algum teste obrigatório não aprovou),
/// <see cref="NaoTestada"/> (os testes nem rodaram) ou <see cref="AguardandoConfiguracao"/> (falta valor obrigatório).</param>
/// <param name="Marca">A marca da configuração com que foi testada (e registrada).</param>
/// <param name="Campos">Os campos declarados da configuração (<c>null</c>: o pacote não traz a descrição).</param>
/// <param name="ComTestes">A versão tem testes de prontidão (o SDK): só assim conta aprovação.</param>
/// <param name="Testes">O bloco <c>testes</c> do relatório da última rodada (para a retomada mostrar sem rodar de novo).</param>
/// <param name="Detalhe">O resumo da etapa <c>testes</c> da última rodada.</param>
public sealed record VersaoRegistrada(
    string Chave,
    string Versao,
    string Situacao,
    string Marca,
    IReadOnlyList<string>? Campos,
    bool ComTestes,
    long Revisao,
    DateTimeOffset Em,
    JsonObject? Testes,
    string? Detalhe)
{
    public const string Disponivel = "disponivel";
    public const string Reprovada = "reprovada";
    public const string NaoTestada = "nao_testada";
    public const string AguardandoConfiguracao = "aguardando_configuracao";
}

/// <summary>
/// Fase 4, etapa <c>registro</c>: as versões desta máquina e se estão disponíveis, com a marca da configuração testada
/// (<c>estado\implantacoes.json</c>, só o serviço). A oferta de uma versão que não está aqui como disponível (ou com outra
/// configuração) é recusada (<see cref="Versoes.PreparoAntecipado.ConferirExecucao"/>).
/// </summary>
public sealed class VersoesDisponiveis
{
    /// <summary>Mais que isto, saem as mais antigas (as versões que saíram do estado desejado ficam para trás).</summary>
    public const int Maximo = 300;

    /// <summary>O bloco <c>testes</c> guardado de cada versão cabe nisto.</summary>
    public const int BytesDosTestes = 32 * 1024;

    private readonly string _arquivo;
    private readonly Registro _registro;
    private readonly Lock _trava = new();
    private Dictionary<(string, string), VersaoRegistrada>? _versoes;

    public VersoesDisponiveis(string pastaDoEstado, Registro registro)
    {
        _arquivo = Path.Combine(pastaDoEstado, "implantacoes.json");
        _registro = registro;
    }

    public VersaoRegistrada? Ler(string chave, string versao)
    {
        lock (_trava)
        {
            return Carregar().GetValueOrDefault((chave, versao));
        }
    }

    public void Gravar(VersaoRegistrada versao)
    {
        ArgumentNullException.ThrowIfNull(versao);
        lock (_trava)
        {
            Dictionary<(string, string), VersaoRegistrada> versoes = Carregar();
            versoes[(versao.Chave, versao.Versao)] = versao;
            foreach (var velha in versoes.Values.OrderBy(v => v.Em).Take(Math.Max(0, versoes.Count - Maximo)).ToList())
            {
                versoes.Remove((velha.Chave, velha.Versao));
            }

            var lista = new JsonArray();
            foreach (VersaoRegistrada v in versoes.Values.OrderBy(v => v.Chave, StringComparer.Ordinal).ThenBy(v => v.Versao, StringComparer.Ordinal))
            {
                var item = new JsonObject
                {
                    ["chave"] = v.Chave,
                    ["versao"] = v.Versao,
                    ["situacao"] = v.Situacao,
                    ["marca"] = v.Marca,
                    ["com_testes"] = v.ComTestes,
                    ["revisao"] = v.Revisao,
                    ["em"] = Tempo.Formatar(v.Em),
                };
                if (v.Campos is not null)
                {
                    item["campos"] = new JsonArray(v.Campos.Select(c => (JsonNode?)c).ToArray());
                }

                if (v.Testes is not null)
                {
                    item["testes"] = v.Testes.DeepClone();
                }

                if (v.Detalhe is not null)
                {
                    item["detalhe"] = v.Detalhe;
                }

                lista.Add(item);
            }

            ArquivoAtomico.GravarTexto(_arquivo, new JsonObject { ["versoes"] = lista }.ToJsonString());
        }
    }

    private Dictionary<(string, string), VersaoRegistrada> Carregar()
    {
        if (_versoes is not null)
        {
            return _versoes;
        }

        var versoes = new Dictionary<(string, string), VersaoRegistrada>();
        try
        {
            if (File.Exists(_arquivo) && JsonNode.Parse(File.ReadAllBytes(_arquivo))?["versoes"] is JsonArray lista)
            {
                foreach (JsonObject item in lista.OfType<JsonObject>())
                {
                    if (P.Texto(item, "chave") is not { } chave || P.Texto(item, "versao") is not { } versao || P.Texto(item, "situacao") is not { } situacao
                        || P.Texto(item, "marca") is not { } marca)
                    {
                        continue;
                    }

                    IReadOnlyList<string>? campos = item["campos"] is JsonArray nomes
                        ? nomes.Select(n => n is JsonValue v && v.TryGetValue(out string? s) ? s : null).OfType<string>().ToList()
                        : null;
                    versoes[(chave, versao)] = new VersaoRegistrada(
                        chave,
                        versao,
                        situacao,
                        marca,
                        campos,
                        item["com_testes"] is JsonValue comTestes && comTestes.TryGetValue(out bool sim) && sim,
                        item["revisao"] is JsonValue revisao && revisao.TryGetValue(out long r) ? r : 0,
                        Tempo.Ler(P.Texto(item, "em")) ?? DateTimeOffset.UnixEpoch,
                        item["testes"]?.DeepClone() as JsonObject,
                        P.Texto(item, "detalhe"));
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException)
        {
            // Ilegível: nenhuma versão disponível; a próxima volta da implantação registra de novo (o que valer é reaproveitado).
            _registro.Aviso("implantacao.registro_ilegivel", "o registro das versões não pôde ser lido; começando do zero", new { erro = ex.Message });
        }

        return _versoes = versoes;
    }
}
