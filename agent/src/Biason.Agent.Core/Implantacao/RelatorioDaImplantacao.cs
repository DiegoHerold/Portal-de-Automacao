using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;

namespace Biason.Agent.Core.Implantacao;

/// <summary>As dez etapas da implantação, nesta ordem (<c>contracts/desired-state/v1/README.md</c>, "Implantação").</summary>
public static class Etapas
{
    public const string Diagnostico = "diagnostico";
    public const string Download = "download";
    public const string Integridade = "integridade";
    public const string Ambiente = "ambiente";
    public const string PreInstalacao = "pre_instalacao";
    public const string Dependencias = "dependencias";
    public const string Configuracao = "configuracao";
    public const string Testes = "testes";
    public const string Registro = "registro";
    public const string Disponivel = "disponivel";

    public static readonly IReadOnlyList<string> Todas =
        [Diagnostico, Download, Integridade, Ambiente, PreInstalacao, Dependencias, Configuracao, Testes, Registro, Disponivel];
}

/// <summary>
/// Fase 4: o relatório da implantação de uma versão (<c>agent.implantacao.relatorio</c>,
/// <c>contracts/desired-state/v1/implantacao-relatorio.schema.json</c>). Cada etapa com o início, o fim e a duração de
/// verdade; o download com os bytes, o total, a velocidade e as tentativas medidos; progresso só com número real (bytes).
/// Uma volta nova recomeça as etapas (as concluídas e ainda válidas voltam como <c>reaproveitada</c>), mantendo o início
/// da implantação e as tentativas do download.
/// </summary>
public sealed class RelatorioDaImplantacao
{
    public const string EmAndamento = "em_andamento";
    public const string Disponivel = "disponivel";
    public const string Reprovada = "reprovada";
    public const string AguardandoConfiguracao = "aguardando_configuracao";
    public const string NaoAtende = "nao_atende";
    public const string Falhou = "falhou";

    /// <summary>O detalhe de cada etapa (a causa de uma falha cabe inteira: o pip e o import põem a causa no fim).</summary>
    public const int MaximoDoDetalhe = 1500;

    private readonly TimeProvider _relogio;
    private readonly Dictionary<string, Etapa> _etapas = new(StringComparer.Ordinal);

    public RelatorioDaImplantacao(string chave, string versao, long revisao, TimeProvider relogio)
    {
        Chave = chave;
        Versao = versao;
        Revisao = revisao;
        _relogio = relogio;
        IniciadaEm = relogio.GetUtcNow();
        AtualizadaEm = IniciadaEm;
        foreach (string etapa in Etapas.Todas)
        {
            _etapas[etapa] = new Etapa(etapa);
        }
    }

    public string Chave { get; }

    public string Versao { get; }

    public long Revisao { get; }

    /// <summary>
    /// A rodada desta volta (muda a cada <see cref="Recomecar"/>): o andamento, o relatório e o log da mesma volta levam a
    /// mesma, e o Portal sabe qual falha é a mais nova (Agent 0.5.0).
    /// </summary>
    public string Rodada { get; private set; } = NovaRodada();

    private static string NovaRodada() => Guid.NewGuid().ToString("N")[..16];

    public DateTimeOffset IniciadaEm { get; }

    public DateTimeOffset AtualizadaEm { get; private set; }

    public string Situacao { get; private set; } = EmAndamento;

    /// <summary>O bloco <c>testes</c> (<c>null</c> enquanto não se sabe).</summary>
    public JsonObject? Testes { get; set; }

    /// <summary>Os campos obrigatórios sem valor (só em <c>aguardando_configuracao</c>).</summary>
    public IReadOnlyList<string>? ConfiguracaoFaltando { get; set; }

    /// <summary>Quantas vezes o download do pacote começou (nesta partida do núcleo).</summary>
    public int TentativasDoDownload { get; set; }

    /// <summary>A etapa em andamento (ou a última que mudou), para o <c>etapa</c> do andamento.</summary>
    public string? EtapaAtual { get; private set; }

    /// <summary>Quando foi mandado por último e o que foi (sem <c>atualizada_em</c>): o mesmo não sai de novo.</summary>
    internal DateTimeOffset? EnviadoEm { get; set; }

    internal string? UltimoEnviado { get; set; }

    public string SituacaoDa(string etapa) => _etapas[etapa].Situacao;

    /// <summary>Uma volta nova: todas as etapas pendentes, situação em andamento.</summary>
    public void Recomecar()
    {
        foreach (Etapa etapa in _etapas.Values)
        {
            etapa.Zerar();
        }

        Situacao = EmAndamento;
        Rodada = NovaRodada();
        ConfiguracaoFaltando = null;
        Testes = null;
        EtapaAtual = null;
        Tocar();
    }

    public void Iniciar(string etapa)
    {
        Etapa e = _etapas[etapa];
        e.Zerar();
        e.Situacao = "em_andamento";
        e.Inicio = _relogio.GetUtcNow();
        e.InicioMarcado = _relogio.GetTimestamp();
        EtapaAtual = etapa;
        Tocar();
    }

    /// <summary>Concluída agora (com o tempo desde <see cref="Iniciar"/>; sem ele, começa e termina agora).</summary>
    public void Concluir(string etapa, string? detalhe = null) => Fechar(etapa, "concluida", null, detalhe);

    public void Falhar(string etapa, string? codigo, string detalhe) => Fechar(etapa, "falhou", codigo, detalhe);

    /// <summary>Esperando algo de fora (alguém entrar no Windows, a máquina ficar livre, um valor da configuração).</summary>
    public void Aguardar(string etapa, string detalhe)
    {
        Etapa e = _etapas[etapa];
        if (e.Situacao != "em_andamento")
        {
            Iniciar(etapa);
        }

        e.Situacao = "aguardando";
        e.Detalhe = Cortar(detalhe, MaximoDoDetalhe);
        EtapaAtual = etapa;
        Tocar();
    }

    /// <summary>Concluída antes e ainda válida: a retomada não refaz (sem horários: nada rodou agora).</summary>
    public void Reaproveitar(string etapa, string detalhe) => Marcar(etapa, "reaproveitada", detalhe);

    /// <summary>Não se aplica a esta versão (ex.: sem Python, sem requisitos).</summary>
    public void Pular(string etapa, string detalhe) => Marcar(etapa, "pulada", detalhe);

    /// <summary>A etapa volta a pendente (a pasta da versão não conferiu: o pacote é baixado de novo).</summary>
    public void Reabrir(string etapa)
    {
        _etapas[etapa].Zerar();
        Tocar();
    }

    /// <summary>O download, medido: bytes no disco, o total, a velocidade desta tentativa e as tentativas.</summary>
    public void Baixando(long bytes, long total, long? bytesPorSegundo)
    {
        Etapa e = _etapas[Etapas.Download];
        e.Bytes = Math.Max(0, bytes);
        e.Total = Math.Max(0, total);
        e.Progresso = total > 0 ? (int)Math.Clamp(bytes * 100 / total, 0, 100) : null;
        e.BytesPorSegundo = bytesPorSegundo is >= 0 ? bytesPorSegundo : e.BytesPorSegundo;
        e.Tentativas = TentativasDoDownload;
        Tocar();
    }

    public void Terminar(string situacao)
    {
        Situacao = situacao;
        Tocar();
    }

    /// <summary>
    /// O payload de <c>agent.implantacao.relatorio</c>, dentro de <paramref name="limite"/> bytes: passou, os testes perdem
    /// mensagens, textos longos, evidências e por fim itens (primeiro os aprovados), sempre dentro do contrato.
    /// </summary>
    public JsonObject ParaOPortal(int limite)
    {
        var etapas = new JsonArray();
        foreach (string nome in Etapas.Todas)
        {
            etapas.Add(_etapas[nome].ParaOPortal());
        }

        var relatorio = new JsonObject
        {
            ["key"] = Chave,
            ["version"] = Versao,
            ["revision"] = Revisao,
            ["rodada"] = Rodada,
            ["situacao"] = Situacao,
            ["iniciada_em"] = Tempo.Formatar(IniciadaEm),
            ["atualizada_em"] = Tempo.Formatar(AtualizadaEm),
            ["etapas"] = etapas,
        };
        if (ConfiguracaoFaltando is { Count: > 0 } faltando)
        {
            relatorio["configuracao_faltando"] = new JsonArray(faltando.Take(60).Select(c => (JsonNode?)c).ToArray());
        }

        if (Testes is not null)
        {
            relatorio["testes"] = Testes.DeepClone();
        }

        Caber(relatorio, limite);
        return relatorio;
    }

    /// <summary>
    /// O relatório cabe em <paramref name="limite"/> bytes (como sai no fio: o JSON padrão escapa o que não é ASCII). Só o
    /// bloco <c>testes</c> diminui: as dez etapas ficam sempre.
    /// </summary>
    internal static void Caber(JsonObject relatorio, int limite)
    {
        if (Tamanho(relatorio) <= limite || relatorio["testes"]?["itens"] is not JsonArray itens)
        {
            return;
        }

        IEnumerable<JsonObject> Itens() => itens.OfType<JsonObject>();
        var passos = new List<Action>
        {
            () => Limitar(Itens(), "mensagens", 5),
            () => Limitar(Itens(), "mensagens", 1),
            () => { foreach (JsonObject item in Itens()) item.Remove("mensagens"); },
            () => { foreach (JsonObject item in Itens()) Encurtar(item, "erro", 500); },
            () => { foreach (JsonObject item in Itens()) item.Remove("evidencias"); },
            () =>
            {
                foreach (JsonObject item in Itens())
                {
                    Encurtar(item, "descricao", 120);
                    Encurtar(item, "esperado", 120);
                    Encurtar(item, "obtido", 120);
                    Encurtar(item, "erro", 120);
                }
            },
        };
        foreach (Action passo in passos)
        {
            passo();
            if (Tamanho(relatorio) <= limite)
            {
                return;
            }
        }

        // Por fim, itens: primeiro os aprovados (do fim para o começo), depois os outros.
        for (int i = itens.Count - 1; i >= 0 && Tamanho(relatorio) > limite; i--)
        {
            if (itens[i]?["situacao"]?.GetValue<string>() == "aprovado")
            {
                itens.RemoveAt(i);
            }
        }

        while (itens.Count > 0 && Tamanho(relatorio) > limite)
        {
            itens.RemoveAt(itens.Count - 1);
        }
    }

    /// <summary>Texto até <paramref name="maximo"/> caracteres (contados como o schema conta), sem partir um par de surrogates.</summary>
    public static string Cortar(string texto, int maximo)
    {
        ArgumentNullException.ThrowIfNull(texto);
        if (texto.EnumerateRunes().Count() <= maximo)
        {
            return texto;
        }

        var saida = new StringBuilder();
        int contados = 0;
        foreach (Rune rune in texto.EnumerateRunes())
        {
            if (contados == maximo - 1)
            {
                break;
            }

            saida.Append(rune.ToString());
            contados++;
        }

        return saida.Append('…').ToString();
    }

    private static void Limitar(IEnumerable<JsonObject> itens, string campo, int maximo)
    {
        foreach (JsonObject item in itens)
        {
            if (item[campo] is JsonArray lista)
            {
                while (lista.Count > maximo)
                {
                    lista.RemoveAt(lista.Count - 1);
                }
            }
        }
    }

    private static void Encurtar(JsonObject item, string campo, int maximo)
    {
        if (item[campo] is JsonValue valor && valor.TryGetValue(out string? texto))
        {
            item[campo] = Cortar(texto, maximo);
        }
    }

    private static int Tamanho(JsonNode no) => Encoding.UTF8.GetByteCount(no.ToJsonString());

    private void Marcar(string etapa, string situacao, string detalhe)
    {
        Etapa e = _etapas[etapa];
        e.Zerar();
        e.Situacao = situacao;
        e.Detalhe = Cortar(detalhe, MaximoDoDetalhe);
        Tocar();
    }

    private void Fechar(string etapa, string situacao, string? codigo, string? detalhe)
    {
        Etapa e = _etapas[etapa];
        if (e.Situacao is not ("em_andamento" or "aguardando"))
        {
            Iniciar(etapa);
        }

        e.Situacao = situacao;
        e.Fim = _relogio.GetUtcNow();
        e.DuracaoMs = (long)Math.Max(0, _relogio.GetElapsedTime(e.InicioMarcado).TotalMilliseconds);
        e.Codigo = codigo;
        e.Detalhe = detalhe is null ? null : Cortar(detalhe, MaximoDoDetalhe);
        EtapaAtual = etapa;
        Tocar();
    }

    private void Tocar() => AtualizadaEm = _relogio.GetUtcNow();

    private sealed class Etapa(string nome)
    {
        public string Nome { get; } = nome;

        public string Situacao { get; set; } = "pendente";

        public DateTimeOffset? Inicio { get; set; }

        public long InicioMarcado { get; set; }

        public DateTimeOffset? Fim { get; set; }

        public long? DuracaoMs { get; set; }

        public int? Progresso { get; set; }

        public long? Bytes { get; set; }

        public long? Total { get; set; }

        public long? BytesPorSegundo { get; set; }

        public int? Tentativas { get; set; }

        public string? Detalhe { get; set; }

        public string? Codigo { get; set; }

        public void Zerar()
        {
            Situacao = "pendente";
            Inicio = null;
            Fim = null;
            DuracaoMs = null;
            Progresso = null;
            Bytes = null;
            Total = null;
            BytesPorSegundo = null;
            Tentativas = null;
            Detalhe = null;
            Codigo = null;
        }

        public JsonObject ParaOPortal()
        {
            var etapa = new JsonObject { ["etapa"] = Nome, ["situacao"] = Situacao };
            if (Inicio is { } inicio)
            {
                etapa["inicio"] = Tempo.Formatar(inicio);
            }

            if (Fim is { } fim)
            {
                etapa["fim"] = Tempo.Formatar(fim);
            }

            if (DuracaoMs is { } duracao)
            {
                etapa["duracao_ms"] = duracao;
            }

            if (Progresso is { } progresso)
            {
                etapa["progresso"] = progresso;
            }

            if (Bytes is { } bytes)
            {
                etapa["bytes"] = bytes;
            }

            if (Total is { } total)
            {
                etapa["total_bytes"] = total;
            }

            if (BytesPorSegundo is { } velocidade)
            {
                etapa["bytes_por_segundo"] = velocidade;
            }

            if (Tentativas is { } tentativas)
            {
                etapa["tentativas"] = Math.Clamp(tentativas, 0, 1000);
            }

            if (Detalhe is not null)
            {
                etapa["detalhe"] = Detalhe;
            }

            if (Codigo is not null)
            {
                etapa["error_code"] = Codigo;
            }

            return etapa;
        }
    }
}
