using System.Diagnostics;
using System.IO.Pipes;
using System.Security.Principal;
using System.Text;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session.Tests;

/// <summary>Quem pode falar no pipe e o que o host aceita lançar.</summary>
public sealed class SegurancaTests
{
    [Fact]
    public async Task Executavel_fora_das_pastas_permitidas_e_recusado()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        string cmd = Path.Combine(Environment.SystemDirectory, "cmd.exe");

        Assert.Equal(CodigosDeFalha.ForaDasPastasPermitidas, await FalhaAsync(bancada, "fora", cmd));
        // Com "..", mesmo que o caminho normalizado caísse dentro de uma pasta permitida.
        Assert.Equal(CodigosDeFalha.ForaDasPastasPermitidas, await FalhaAsync(bancada, "pontos", Path.Combine(bancada.Raiz, "..", Path.GetFileName(bancada.Raiz), "x.exe")));
        Assert.Equal(CodigosDeFalha.ForaDasPastasPermitidas, await FalhaAsync(bancada, "relativo", @"trabalho\x.exe"));
        Assert.Equal(CodigosDeFalha.ForaDasPastasPermitidas, await FalhaAsync(bancada, "unc", @"\\localhost\c$\Windows\System32\cmd.exe"));
        Assert.Equal(CodigosDeFalha.ExecutavelNaoEncontrado, await FalhaAsync(bancada, "nao-existe", Path.Combine(bancada.Raiz, "nao-existe.exe")));
    }

    [Fact]
    public async Task Juncao_que_aponta_para_fora_e_recusada()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        string juncao = Path.Combine(bancada.Raiz, "escape");
        if (!CriarJuncao(juncao, Environment.SystemDirectory))
        {
            // Sem junção (política da máquina): o resto já foi coberto.
            return;
        }

        try
        {
            Assert.True(File.Exists(Path.Combine(juncao, "cmd.exe")));
            Assert.Equal(CodigosDeFalha.ForaDasPastasPermitidas, await FalhaAsync(bancada, "juncao", Path.Combine(juncao, "cmd.exe")));
        }
        finally
        {
            // Apaga só a junção, nunca o destino.
            Directory.Delete(juncao, recursive: false);
        }
    }

    [Fact]
    public async Task Executavel_copiado_para_a_pasta_permitida_roda()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        string copia = Path.Combine(bancada.Raiz, "copia-do-cmd.exe");
        File.Copy(Path.Combine(Environment.SystemDirectory, "cmd.exe"), copia);
        var saida = new System.Collections.Concurrent.ConcurrentQueue<LinhaDeSaida>();

        Lancamento lancamento = await bancada.Servidor.LancarAsync(
            new PedidoDeLancamento
            {
                Id = "copia",
                Executavel = copia,
                Argumentos = ["/d", "/c", "echo ola& exit 3"],
                PastaDeTrabalho = bancada.PastaDeTrabalho("copia"),
                Limites = Bancada.Limites(),
                CapturarSaida = true,
                AoReceberSaida = saida.Enqueue,
            },
            CancellationToken.None);
        Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.Equal(new Termino(3, MotivoDoTermino.Normal), termino);
        Assert.Contains(new LinhaDeSaida(FluxoDeSaida.Stdout, "ola"), saida);
    }

    [Fact]
    public async Task Limite_ou_pasta_de_trabalho_invalidos_sao_recusados()
    {
        await using Bancada bancada = await Bancada.CriarAsync();

        PedidoDeLancamento semMemoria = bancada.PowerShellCom("memoria-zero", "exit 0", Bancada.Limites(memoriaMb: 0));
        PedidoDeLancamento semPasta = bancada.PowerShellCom("sem-pasta", "exit 0") with { PastaDeTrabalho = Path.Combine(bancada.Raiz, "nao-existe") };

        Assert.Equal(CodigosDeFalha.LimiteInvalido, (await Assert.ThrowsAsync<FalhaAoLancarException>(() => bancada.Servidor.LancarAsync(semMemoria, CancellationToken.None))).Codigo);
        Assert.Equal(CodigosDeFalha.PastaDeTrabalhoInvalida, (await Assert.ThrowsAsync<FalhaAoLancarException>(() => bancada.Servidor.LancarAsync(semPasta, CancellationToken.None))).Codigo);
    }

    [Fact]
    public async Task Cliente_com_conta_nao_permitida_e_recusado()
    {
        await using Bancada bancada = await Bancada.CriarAsync(clientesPermitidos: [Bancada.Outro], conectarHost: false);

        ResultadoDaConexao resultado = await bancada.Host.ConectarUmaVezAsync(CancellationToken.None).WaitAsync(Bancada.Espera);

        Assert.Equal(ResultadoDaConexao.RecusadoPeloNucleo, resultado);
        Assert.Empty(bancada.Servidor.HostsConectados);
    }

    [Fact]
    public async Task Host_recusa_servidor_que_nao_e_o_esperado()
    {
        await using Bancada bancada = await Bancada.CriarAsync(servidoresEsperados: [Bancada.Outro], conectarHost: false);

        ResultadoDaConexao resultado = await bancada.Host.ConectarUmaVezAsync(CancellationToken.None).WaitAsync(Bancada.Espera);

        Assert.Equal(ResultadoDaConexao.ServidorNaoConfiavel, resultado);
        await Task.Delay(500);
        Assert.Empty(bancada.Servidor.HostsConectados);
    }

    [Fact]
    public async Task Host_conectado_aparece_com_a_sessao_e_o_usuario()
    {
        await using Bancada bancada = await Bancada.CriarAsync();

        HostConectado host = Assert.Single(bancada.Servidor.HostsConectados);

        using Process atual = Process.GetCurrentProcess();
        Assert.Equal(atual.SessionId, host.SessaoWindows);
        Assert.Equal(Bancada.Eu.Value, host.UsuarioSid);
        Assert.Equal(Environment.ProcessId, host.Pid);
    }

    [Fact]
    public async Task Linha_maior_que_o_maximo_derruba_a_conexao()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        await using var cliente = new NamedPipeClientStream(".", bancada.Pipe, PipeDirection.InOut, PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
        await cliente.ConnectAsync(10_000);

        byte[] grande = Encoding.UTF8.GetBytes(new string('a', ProtocoloDaSessao.TamanhoMaximoDaLinha + 10));
        try
        {
            await cliente.WriteAsync(grande);
            await cliente.FlushAsync();
        }
        catch (IOException)
        {
            // O servidor pode fechar antes de terminar de escrever: também é queda.
        }

        Assert.Equal(0, await LerAteFecharAsync(cliente));
        Assert.Empty(bancada.Servidor.HostsConectados);
    }

    [Fact]
    public async Task Primeira_mensagem_que_nao_e_ola_derruba_a_conexao()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        await using var cliente = new NamedPipeClientStream(".", bancada.Pipe, PipeDirection.InOut, PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
        await cliente.ConnectAsync(10_000);

        await cliente.WriteAsync(Encoding.UTF8.GetBytes("{\"tipo\":\"vivo\"}\n"));
        await cliente.FlushAsync();

        Assert.Equal(0, await LerAteFecharAsync(cliente));
    }

    [Fact]
    public async Task Ola_com_sessao_errada_recebe_erro()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        await using var cliente = new NamedPipeClientStream(".", bancada.Pipe, PipeDirection.InOut, PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
        await cliente.ConnectAsync(10_000);
        await using var canal = new CanalDeLinhas(cliente);

        await canal.EnviarAsync(new MensagemOla { Versao = 1, UsuarioSid = Bancada.Eu.Value, SessaoWindows = 9999, Interativa = false }, CancellationToken.None);
        MensagemDaSessao? resposta = await canal.LerAsync(CancellationToken.None).WaitAsync(Bancada.Espera);

        Assert.Equal("sessao_nao_confere", Assert.IsType<MensagemErro>(resposta).Motivo);
    }

    [Fact]
    public async Task O_nome_do_pipe_nao_pode_ser_tomado_por_outro_servidor()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        await using var outro = new ServidorDaSessao(new OpcoesDoServidorDaSessao { NomeDoPipe = bancada.Pipe, ClientesPermitidos = [Bancada.Eu] });

        await Assert.ThrowsAsync<IOException>(() => outro.IniciarAsync());
    }

    [Fact]
    public void Cliente_so_com_leitura_e_escrita_conecta_mas_nao_cria_instancia()
    {
        // O controle total é de outra conta (LocalService); o usuário atual é só cliente. Ele fica como dono só porque
        // ninguém sem admin consegue pôr outro dono, e dono tem apenas ler e mudar a ACL, não abrir instância.
        string nome = $"PortalBiason.Sessao.Acl.{Guid.NewGuid():N}";
        PipeSecurity seguranca = SegurancaDoPipe.Montar(dono: Bancada.Eu, controleTotal: Bancada.Outro, clientes: [Bancada.Eu]);
        using NamedPipeServerStream servidor = SegurancaDoPipe.CriarInstancia(nome, seguranca, primeira: true, maximoDeInstancias: 4);

        using var cliente = new NamedPipeClientStream(".", nome, PipeDirection.InOut, PipeOptions.None, TokenImpersonationLevel.Identification);
        cliente.Connect(5_000);
        Assert.True(cliente.IsConnected);

        Assert.ThrowsAny<Exception>(() => SegurancaDoPipe.CriarInstancia(nome, seguranca, primeira: false, maximoDeInstancias: 4));
        Assert.Contains(
            seguranca.GetAccessRules(true, false, typeof(SecurityIdentifier)).Cast<PipeAccessRule>(),
            r => r.AccessControlType == System.Security.AccessControl.AccessControlType.Deny
                && ((SecurityIdentifier)r.IdentityReference).IsWellKnown(WellKnownSidType.NetworkSid));
    }

    [Fact]
    public void O_sid_do_servico_e_o_mesmo_do_instalador()
    {
        Assert.Equal("S-1-5-80-3129694435-1493378452-2990256762-587556904-2656322019", SidDoServico.PortalBiason.Value);
    }

    [Theory]
    [InlineData(@"C:\Program Files\x.exe", true)]
    [InlineData(@"C:\a\..\b.exe", false)]
    [InlineData(@"C:\a\.\b.exe", false)]
    [InlineData(@"C:\a\b.exe:fluxo", false)]
    [InlineData(@"\\servidor\c$\b.exe", false)]
    [InlineData(@"\\?\C:\b.exe", false)]
    [InlineData(@"C:/a/b.exe", false)]
    [InlineData(@"b.exe", false)]
    [InlineData(@"C:\a\b.exe.", false)]
    [InlineData(@"C:\a\\b.exe", false)]
    public void Caminho_bem_formado(string caminho, bool esperado)
    {
        Assert.Equal(esperado, PastasPermitidas.CaminhoBemFormado(caminho));
    }

    private static async Task<string> FalhaAsync(Bancada bancada, string id, string executavel)
    {
        PedidoDeLancamento pedido = bancada.PowerShellCom(id, "exit 0") with { Executavel = executavel, Argumentos = [] };
        FalhaAoLancarException falha = await Assert.ThrowsAsync<FalhaAoLancarException>(() => bancada.Servidor.LancarAsync(pedido, CancellationToken.None));
        return falha.Codigo;
    }

    private static async Task<int> LerAteFecharAsync(Stream fluxo)
    {
        byte[] buffer = new byte[4096];
        using var limite = new CancellationTokenSource(Bancada.Espera);
        try
        {
            while (true)
            {
                int lidos = await fluxo.ReadAsync(buffer, limite.Token);
                if (lidos == 0)
                {
                    return 0;
                }
            }
        }
        catch (IOException)
        {
            return 0;
        }
    }

    private static bool CriarJuncao(string juncao, string destino)
    {
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        info.ArgumentList.Add("/c");
        info.ArgumentList.Add("mklink");
        info.ArgumentList.Add("/J");
        info.ArgumentList.Add(juncao);
        info.ArgumentList.Add(destino);
        using Process processo = Process.Start(info)!;
        processo.WaitForExit(10_000);
        return processo.ExitCode == 0 && Directory.Exists(juncao);
    }
}
