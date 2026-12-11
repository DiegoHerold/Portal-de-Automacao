using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Status;

namespace Biason.Agent.Core.Tests;

public sealed class FilaLocalTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly RelogioDeTeste _relogio = new(new DateTimeOffset(2026, 11, 30, 12, 0, 0, TimeSpan.Zero));

    [Fact]
    public void Fica_ate_o_ack_e_sobrevive_ao_reinicio_na_ordem()
    {
        string primeira;
        string segunda;
        using (var fila = new FilaLocal(_pasta.Caminho, _relogio))
        {
            primeira = fila.Enfileirar("agent.capabilities.updated", new JsonObject { ["n"] = 1 });
            _relogio.Avancar(TimeSpan.FromSeconds(1));
            segunda = fila.Enfileirar("execution.rejected", new JsonObject { ["n"] = 2 });
            fila.MarcarEnvio(primeira);
        }

        using var reaberta = new FilaLocal(_pasta.Caminho, _relogio);
        IReadOnlyList<MensagemNaFila> pendentes = reaberta.Pendentes();
        Assert.Equal([primeira, segunda], pendentes.Select(p => p.MessageId));
        Assert.Equal(1, pendentes[0].Envios);
        Assert.Equal(_relogio.GetUtcNow(), pendentes[0].UltimoEnvio);
        Assert.Equal(2, pendentes[1].Payload["n"]!.GetValue<int>());

        Assert.True(reaberta.Confirmar(primeira));
        Assert.False(reaberta.Confirmar(primeira));
        Assert.True(reaberta.PorEmQuarentena(segunda, "INVALID"));
        Assert.Empty(reaberta.Pendentes());
        Assert.Equal(1, reaberta.ContarQuarentena());
    }

    [Fact]
    public void Comandos_velhos_saem_depois_do_prazo()
    {
        using (var fila = new FilaLocal(_pasta.Caminho, _relogio))
        {
            fila.GuardarAckDoComando("cmd_1", new AckGuardado("msg_00000001", new JsonObject { ["status"] = "received" }));
            Assert.NotNull(fila.AckDoComando("cmd_1"));
        }

        _relogio.Avancar(FilaLocal.GuardarComandos + TimeSpan.FromMinutes(1));
        using var depois = new FilaLocal(_pasta.Caminho, _relogio);
        Assert.Null(depois.AckDoComando("cmd_1"));
    }

    public void Dispose() => _pasta.Dispose();
}

public sealed class StatusPublicoTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    [Fact]
    public void Grava_o_status_inteiro_sem_campo_nulo()
    {
        var relogio = new RelogioDeTeste(new DateTimeOffset(2026, 11, 30, 12, 0, 0, TimeSpan.Zero));
        var status = new StatusPublico(_pasta.Caminho, relogio, "0.1.0", new Uri("https://portal.teste/"));
        status.Mudar(Situacao.Pendente, "Aguardando aprovação", d => d.CodigoDeConferencia = "ABCDE-FGHIJ");

        JsonNode gravado = JsonNode.Parse(File.ReadAllText(Path.Combine(_pasta.Caminho, StatusPublico.Arquivo)))!;
        Assert.Equal("pendente", gravado["situacao"]!.GetValue<string>());
        Assert.Equal("ABCDE-FGHIJ", gravado["codigo_de_conferencia"]!.GetValue<string>());
        Assert.Equal("https://portal.teste", gravado["portal"]!.GetValue<string>());
        Assert.Equal("2026-11-30T12:00:00.000Z", gravado["atualizado_em"]!.GetValue<string>());
        Assert.Null(gravado["agent_id"]);
        Assert.Empty(Directory.GetFiles(_pasta.Caminho, "*.tmp"));
    }

    [Fact]
    public void Todas_as_situacoes_tem_nome_proprio()
    {
        var nomes = Enum.GetValues<Situacao>().Select(StatusPublico.NomeDa).ToList();
        Assert.Equal(nomes.Count, nomes.Distinct().Count());
        Assert.DoesNotContain("erro", nomes.Where((_, i) => Enum.GetValues<Situacao>()[i] != Situacao.Erro));
    }

    public void Dispose() => _pasta.Dispose();
}

public sealed class RegistroTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    [Fact]
    public void Uma_linha_JSON_por_acontecimento_e_apaga_o_que_passou_do_prazo()
    {
        string velho = Path.Combine(_pasta.Caminho, "nucleo-20260101.jsonl");
        File.WriteAllText(velho, "{}\n");
        File.SetLastWriteTimeUtc(velho, DateTime.UtcNow - Registro.Prazo - TimeSpan.FromDays(1));
        var relogio = new RelogioDeTeste(DateTimeOffset.UtcNow);

        using (var registro = new Registro(_pasta.Caminho, "nucleo", relogio, noConsole: false, noWindows: false))
        {
            registro.Info("teste.um", "primeira", new { n = 1 });
            registro.Aviso("teste.dois", "segunda");
        }

        Assert.False(File.Exists(velho));
        string[] linhas = File.ReadAllLines(Directory.GetFiles(_pasta.Caminho, "nucleo-*.jsonl").Single());
        Assert.Equal(2, linhas.Length);
        using JsonDocument primeira = JsonDocument.Parse(linhas[0]);
        Assert.Equal("teste.um", primeira.RootElement.GetProperty("evento").GetString());
        Assert.Equal("info", primeira.RootElement.GetProperty("nivel").GetString());
        Assert.Equal(1, primeira.RootElement.GetProperty("dados").GetProperty("n").GetInt32());
    }

    [Fact]
    public void Aviso_repetido_vira_uma_linha_com_a_contagem_quando_a_janela_fecha()
    {
        var relogio = new RelogioDeTeste(new DateTimeOffset(2026, 12, 11, 12, 0, 0, TimeSpan.Zero));
        using (var registro = new Registro(_pasta.Caminho, "nucleo", relogio, noConsole: false, noWindows: false))
        {
            registro.Aviso("portal.inalcancavel", "Sem conexão com o Portal", new { tentativa = 1 });
            for (int i = 2; i <= 5; i++)
            {
                relogio.Avancar(TimeSpan.FromSeconds(10));
                registro.Aviso("portal.inalcancavel", "Sem conexão com o Portal", new { tentativa = i });
                registro.Info("conexao.tentando", "tentando de novo"); // info nunca é agrupada
            }

            registro.Erro("portal.inalcancavel", "Sem conexão com o Portal"); // outro nível: linha própria
            relogio.Avancar(TimeSpan.FromSeconds(30)); // a janela de 60 s fecha
            registro.Aviso("portal.inalcancavel", "Sem conexão com o Portal", new { tentativa = 6 });
            relogio.Avancar(TimeSpan.FromSeconds(5));
            registro.Aviso("portal.inalcancavel", "Sem conexão com o Portal", new { tentativa = 7 });
        } // o Dispose fecha a última janela

        List<JsonElement> linhas = File.ReadAllLines(Directory.GetFiles(_pasta.Caminho, "nucleo-*.jsonl").Single())
            .Select(l => JsonDocument.Parse(l).RootElement.Clone())
            .ToList();
        List<JsonElement> avisos = linhas.Where(l => l.GetProperty("nivel").GetString() == "aviso").ToList();
        Assert.Equal(4, linhas.Count(l => l.GetProperty("nivel").GetString() == "info"));
        Assert.Single(linhas, l => l.GetProperty("nivel").GetString() == "erro");
        Assert.Equal(4, avisos.Count);

        Assert.Equal("Sem conexão com o Portal", avisos[0].GetProperty("mensagem").GetString());
        JsonElement resumo = avisos[1];
        Assert.Equal("portal.inalcancavel", resumo.GetProperty("evento").GetString());
        Assert.StartsWith("4 repetições desde 2026-12-11T12:00:10", resumo.GetProperty("mensagem").GetString());
        JsonElement dados = resumo.GetProperty("dados");
        Assert.Equal(4, dados.GetProperty("repeticoes").GetInt32());
        Assert.StartsWith("2026-12-11T12:00:40", dados.GetProperty("ultima").GetString());
        Assert.Equal(5, dados.GetProperty("dados_da_ultima").GetProperty("tentativa").GetInt32());

        Assert.Equal(6, avisos[2].GetProperty("dados").GetProperty("tentativa").GetInt32()); // janela nova
        Assert.StartsWith("1 repetição desde", avisos[3].GetProperty("mensagem").GetString()); // fechada no Dispose
        Assert.Equal(7, avisos[3].GetProperty("dados").GetProperty("dados_da_ultima").GetProperty("tentativa").GetInt32());
    }

    public void Dispose() => _pasta.Dispose();
}

public sealed class EsperaCrescenteTests
{
    [Fact]
    public void Dobra_ate_o_teto_e_sorteia_entre_metade_e_o_total()
    {
        var espera = new EsperaCrescente(TimeSpan.FromSeconds(2), TimeSpan.FromSeconds(30), new Random(7));
        double[] limites = [2, 4, 8, 16, 30, 30, 30];
        foreach (double limite in limites)
        {
            double sorteada = espera.Proxima().TotalSeconds;
            Assert.InRange(sorteada, limite / 2, limite);
        }

        espera.Zerar();
        Assert.InRange(espera.Proxima().TotalSeconds, 1, 2);
    }
}

public sealed class ConfiguracaoTests
{
    [Fact]
    public void So_aceita_https_e_limpa_o_nome_da_maquina()
    {
        Assert.Throws<ArgumentException>(() => Configuracao.LerArgumentos(["--portal", "http://portal", "--ca", "ca.pem", "--dados", "x"]));
        Configuracao config = Configuracao.LerArgumentos(
            ["--portal", "https://portal.teste:8443/qualquer/caminho", "--ca", "ca.pem", "--dados", "x", "--nome", "PC DA SALA#1", "--console"]);
        Assert.Equal(new Uri("https://portal.teste:8443/"), config.Portal);
        Assert.Equal("PC-DA-SALA-1", config.NomeDaMaquina);
        Assert.True(config.LogNoConsole);
        Assert.Equal(TimeSpan.FromMinutes(10), config.EsperaDepoisDeSubstituida);
    }
}
