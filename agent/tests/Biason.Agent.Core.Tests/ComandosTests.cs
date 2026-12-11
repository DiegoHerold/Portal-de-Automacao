using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Comandos;
using Biason.Agent.Core.Dados;
using Biason.Agent.Core.Fila;

namespace Biason.Agent.Core.Tests;

/// <summary>Os comandos de <c>contracts/examples/valid/portal-to-agent</c> recebem o ack certo, uma vez só.</summary>
public sealed class ComandosTests : IDisposable
{
    // Antes do expires_at de todos os exemplos válidos.
    private static readonly DateTimeOffset Agora = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    private readonly PastaTemporaria _pasta = new();
    private readonly RelogioDeTeste _relogio = new(Agora);
    private readonly FilaLocal _fila;
    private readonly Registro _registro;
    private readonly DadosDasAutomacoes _dados;
    private readonly TratadorDeComandos _tratador;

    public ComandosTests()
    {
        _fila = new FilaLocal(_pasta.Caminho, _relogio);
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = _pasta.Caminho,
            NomeDaMaquina = "MAQ-TESTE",
            Hostname = "maq-teste",
            PortaDeTransferencia = 0,
        };
        // Agent 0.5.0: os pedidos dos dados recebem o ack aqui e rodam fora (sem versão instalada: o passo é recusado depois).
        _dados = new DadosDasAutomacoes(config, new RegistroDosDados(config.PastaDoEstado, _registro, TimeProvider.System),
            new RotinasDeManutencao(null, _pasta.Caminho, _registro, TimeProvider.System), new SemVersoes(), _registro, TimeProvider.System);
        _tratador = new TratadorDeComandos(_fila, () => _relogio.GetUtcNow(), () => Presenca.Capacidades(_relogio.GetUtcNow(), "0.1.0", noTpm: true),
            dados: _dados);
    }

    public static TheoryData<string> ExemplosDeComando()
    {
        var dados = new TheoryData<string>();
        foreach ((string nome, JsonObject mensagem) in Contratos.Exemplos("valid", "portal-to-agent"))
        {
            if (mensagem["command"] is not null)
            {
                dados.Add(nome);
            }
        }

        return dados;
    }

    [Theory]
    [MemberData(nameof(ExemplosDeComando))]
    public void Todo_comando_recebe_um_ack_e_o_repetido_recebe_o_mesmo(string arquivo)
    {
        JsonObject mensagem = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == arquivo).Mensagem;
        string tipo = mensagem["message_type"]!.GetValue<string>();
        JsonObject bloco = mensagem["command"]!.AsObject();

        ResultadoDoComando primeiro = _tratador.Tratar(mensagem);
        Assert.NotNull(primeiro.Ack);
        Assert.False(primeiro.Repetido);
        JsonObject ack = primeiro.Ack.Payload;
        Assert.Equal(bloco["command_id"]!.GetValue<string>(), ack["command_id"]!.GetValue<string>());
        Assert.Equal(bloco["command_sequence"]!.GetValue<long>(), ack["command_sequence"]!.GetValue<long>());
        string esperado = tipo is "agent.action.request" or "agent.update.request" or "agent.diagnostic.request" ? "rejected" : "received";
        Assert.Equal(esperado, ack["status"]!.GetValue<string>());
        if (esperado == "rejected")
        {
            Assert.Equal("UNKNOWN_ACTION", ack["reason_code"]!.GetValue<string>());
        }

        ResultadoDoComando repetido = _tratador.Tratar(mensagem);
        Assert.True(repetido.Repetido);
        Assert.Equal(primeiro.Ack.MessageId, repetido.Ack!.MessageId);
        Assert.Empty(repetido.ParaAFila);
    }

    [Fact]
    public void Oferta_vira_recusa_na_fila_sem_ser_falha_da_automacao()
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem;
        ResultadoDoComando resultado = _tratador.Tratar(oferta);
        (string tipo, JsonObject recusa) = Assert.Single(resultado.ParaAFila);
        Assert.Equal("execution.rejected", tipo);
        JsonObject payload = oferta["payload"]!.AsObject();
        Assert.Equal(payload["execution_offer_id"]!.GetValue<string>(), recusa["execution_offer_id"]!.GetValue<string>());
        Assert.Equal(payload["execution_attempt_id"]!.GetValue<string>(), recusa["execution_attempt_id"]!.GetValue<string>());
        Assert.Equal(payload["task_execution_id"]!.GetValue<string>(), recusa["task_execution_id"]!.GetValue<string>());
        Assert.Equal("CAPABILITY_UNAVAILABLE", recusa["rejection_code"]!.GetValue<string>());
        var codigos = Contratos.Ler("errors", "rejection-codes.json")["enum"]!.AsArray().Select(c => c!.GetValue<string>());
        Assert.Contains("CAPABILITY_UNAVAILABLE", codigos);
        Assert.Equal(Tempo.Formatar(Agora), recusa["rejected_at"]!.GetValue<string>());
    }

    [Fact]
    public void Pedido_de_capacidades_manda_a_lista_inteira()
    {
        JsonObject pedido = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "agent.capabilities.request.json").Mensagem;
        (string tipo, JsonObject capacidades) = Assert.Single(_tratador.Tratar(pedido).ParaAFila);
        Assert.Equal("agent.capabilities.updated", tipo);
        var chaves = capacidades["capabilities"]!.AsArray().Select(c => c!["key"]!.GetValue<string>()).ToList();
        Assert.Equal(["agent.core", "agent.execution", "agent.identity.tpm"], chaves);
        Assert.True(capacidades["revision"]!.GetValue<long>() >= 1);
    }

    [Fact]
    public void Comando_vencido_e_recusado_com_EXPIRED_e_nao_roda()
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem;
        _relogio.Avancar(TimeSpan.FromDays(3650));
        ResultadoDoComando resultado = _tratador.Tratar(oferta);
        Assert.Equal("rejected", resultado.Ack!.Payload["status"]!.GetValue<string>());
        Assert.Equal("EXPIRED", resultado.Ack.Payload["reason_code"]!.GetValue<string>());
        Assert.Empty(resultado.ParaAFila);
    }

    [Fact]
    public void O_mesmo_ack_vale_depois_de_o_nucleo_reiniciar()
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem;
        string primeiro = _tratador.Tratar(oferta).Ack!.MessageId;
        using var reaberta = new FilaLocal(_pasta.Caminho, _relogio);
        var outro = new TratadorDeComandos(reaberta, () => _relogio.GetUtcNow(), () => new JsonObject());
        ResultadoDoComando depois = outro.Tratar(oferta);
        Assert.True(depois.Repetido);
        Assert.Equal(primeiro, depois.Ack!.MessageId);
    }

    [Fact]
    public void Comando_sem_bloco_nao_e_confirmado()
    {
        JsonObject semBloco = Contratos.Exemplos("invalid", "portal-to-agent").Single(e => e.Nome == "agent.configuration.update--sem-command.json").Mensagem;
        Assert.Null(_tratador.Tratar(semBloco).Ack);
    }

    public void Dispose()
    {
        _dados.PararAsync().GetAwaiter().GetResult();
        _fila.Dispose();
        _registro.Dispose();
        _pasta.Dispose();
    }

    private sealed class SemVersoes : IVersoesParaManutencao
    {
        public Task<VersaoParaManutencao?> LocalizarAsync(string chave, string versao, CancellationToken cancelamento) =>
            Task.FromResult<VersaoParaManutencao?>(null);
    }
}
