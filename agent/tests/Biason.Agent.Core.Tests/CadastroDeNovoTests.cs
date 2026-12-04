using System.Net;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Identidade;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Cadastro de novo pela janela (revogado ou recusado, sem reinstalar) e o Agent desabilitado no Portal
/// (<c>403 AGENT_DISABLED</c>, sem token), em <c>contracts/enrollment/v1</c>.
/// </summary>
public sealed class CadastroDeNovoTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;

    public CadastroDeNovoTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
    }

    [Fact]
    public void Recriar_troca_a_chave_e_apaga_o_cadastro_mas_guarda_a_instalacao()
    {
        string estado = Path.Combine(_pasta.Caminho, "estado");
        IdentidadeLocal antiga = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro);
        antiga.GuardarCadastro(new Cadastro { AgentId = "agt_revogado", EnrollmentId = "aer_1", MachineId = "mch_1" });
        string codigoAntigo = antiga.Chave.CodigoDeConferencia;
        string instalacao = antiga.Estado.InstallationId;

        string codigoNovo;
        using (IdentidadeLocal nova = antiga.Recriar(ModoDaIdentidade.Software, _registro))
        {
            Assert.Equal(instalacao, nova.Estado.InstallationId);
            codigoNovo = nova.Chave.CodigoDeConferencia;
            Assert.NotEqual(codigoAntigo, codigoNovo);
            Assert.Null(nova.Estado.Cadastro);
        }

        // A próxima partida do núcleo abre a chave nova, sem cadastro (pede o cadastro de novo).
        using IdentidadeLocal depois = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro);
        Assert.False(depois.Recriada);
        Assert.Equal(instalacao, depois.Estado.InstallationId);
        Assert.Equal(codigoNovo, depois.Chave.CodigoDeConferencia);
        Assert.Null(depois.Estado.Cadastro);
    }

    [Fact]
    public void Sessao_403_AGENT_DISABLED_vira_desabilitada_sem_token()
    {
        var desabilitado = new RespostaDoPortal(HttpStatusCode.Forbidden,
            JsonNode.Parse("""{"erro":"Agent desabilitado no Portal","codigo":"AGENT_DISABLED"}""")!.AsObject());
        Sessao sessao = RotasDoCadastro.LerSessao(desabilitado, "agt_1");
        Assert.Equal(SituacaoDaSessao.Desabilitada, sessao.Situacao);
        Assert.Null(sessao.Token);

        // Outro 403 continua recusa (sem motivo para fora).
        var outro = new RespostaDoPortal(HttpStatusCode.Forbidden, JsonNode.Parse("""{"erro":"x"}""")!.AsObject());
        Assert.Equal(HttpStatusCode.Forbidden, Assert.Throws<RecusaDoPortal>(() => RotasDoCadastro.LerSessao(outro, "agt_1")).Status);

        var revogado = new RespostaDoPortal(HttpStatusCode.OK, JsonNode.Parse("""{"status":"revoked","agent_id":"agt_1"}""")!.AsObject());
        Assert.Equal(SituacaoDaSessao.Revogada, RotasDoCadastro.LerSessao(revogado, "agt_1").Situacao);
    }

    [Fact]
    public async Task Janela_pede_cadastro_de_novo_sem_acesso_do_Portal()
    {
        using var fila = new FilaLocal(_pasta.Caminho, TimeProvider.System);
        int pedidos = 0;
        string resposta = "pedido";
        var leitura = new LeituraDaJanela(fila, (_, _, _, _) => throw new InvalidOperationException("Chamou o Portal."),
            TimeProvider.System, () => null)
        {
            PedirCadastroDeNovo = () =>
            {
                pedidos++;
                return resposta;
            },
        };

        Task<JsonObject> Pedir() => leitura.ConsultarAsync("S-1-5-21-1", new JsonObject { ["acao"] = "recadastrar" }, CancellationToken.None);
        Assert.Equal("pedido", (string?)(await Pedir())["estado"]);
        resposta = "indisponivel";  // conectado ou pendente: o núcleo não troca a chave
        Assert.Equal("indisponivel", (string?)(await Pedir())["estado"]);
        Assert.Equal(2, pedidos);

        var semNucleo = new LeituraDaJanela(fila, (_, _, _, _) => throw new InvalidOperationException("Chamou o Portal."),
            TimeProvider.System, () => null);
        JsonObject semResposta = await semNucleo.ConsultarAsync("S-1-5-21-1", new JsonObject { ["acao"] = "recadastrar" }, CancellationToken.None);
        Assert.Equal("indisponivel", (string?)semResposta["estado"]);
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }
}
