using System.Security.Cryptography;
using Biason.Agent.Comum;
using Biason.Agent.Core.Dados;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Agent 0.5.0 (<c>contracts/dados/v1</c>, "Transferência entre Agents"): <c>biason-transferencia/1</c> de verdade, pela
/// volta da máquina (porta 0), entre um remetente e um destinatário: TLS com a impressão repassada, prova HMAC do token,
/// retomada depois de uma queda, SHA-256 no fim e a validade.
/// </summary>
public sealed class TransferenciaTests : IDisposable
{
    private const int TamanhoDoArquivo = 3 * 1024 * 1024 + 123;

    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;

    public TransferenciaTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }

    [Fact]
    public async Task Transfere_o_arquivo_inteiro_e_fecha_a_porta()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_1", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();
        Assert.Equal(["127.0.0.1"], ouvindo.Enderecos);
        Assert.NotEqual(0, ouvindo.Porta);
        Assert.Matches("^[0-9a-f]{64}$", ouvindo.Impressao);

        var progresso = new List<long>();
        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        ResultadoDoRecebimento recebido = await Destinatario().ReceberAsync("op_1", Pedido(token, ouvindo, sha256, validade), destino,
            (bytes, _) => progresso.Add(bytes), CancellationToken.None);

        Assert.Equal(sha256, recebido.Sha256);
        Assert.Equal(TamanhoDoArquivo, recebido.Tamanho);
        Assert.Equal(0, recebido.RetomadoDe);
        Assert.Equal(File.ReadAllBytes(arquivo), File.ReadAllBytes(destino));
        Assert.False(File.Exists(destino + ".parcial"));
        Assert.Equal(TamanhoDoArquivo, progresso[^1]);
        Assert.Equal("enviado", await remetente.Terminou.WaitAsync(TimeSpan.FromSeconds(20)));
        Assert.Equal(1, remetente.Conexoes);
    }

    [Fact]
    public async Task Impressao_diferente_da_repassada_e_recusada_sem_receber_nada()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_2", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();
        Ouvindo outro = ouvindo with { Impressao = new string('a', 64) };

        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_2", Pedido(token, outro, sha256, validade), destino, null, CancellationToken.None));

        Assert.Equal(CodigosDosDados.TransferenciaFalhou, falha.Codigo);
        Assert.Contains("impressão", falha.Detalhe, StringComparison.Ordinal);
        Assert.False(File.Exists(destino));
        Assert.False(File.Exists(destino + ".parcial"));
        Assert.Equal(0, remetente.Conexoes);
        Assert.False(remetente.Terminou.IsCompleted); // a porta continua esperando o Agent certo
    }

    [Fact]
    public async Task Token_errado_e_recusado_pela_prova_e_o_token_nunca_vai_na_conexao()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_3", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();

        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_3", Pedido(Token(), ouvindo, sha256, validade), destino, null, CancellationToken.None));
        Assert.Equal(CodigosDosDados.TransferenciaFalhou, falha.Codigo);
        Assert.Contains("prova", falha.Detalhe, StringComparison.Ordinal);
        Assert.Equal(0, remetente.Conexoes);
        Assert.False(File.Exists(destino));

        // Outra operação com o token certo também não passa (a prova amarra a operação).
        FalhaDosDados outraOperacao = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_outra", Pedido(token, ouvindo, sha256, validade), destino, null, CancellationToken.None));
        Assert.Equal(CodigosDosDados.TransferenciaFalhou, outraOperacao.Codigo);

        // Nem o token nem a prova vão ao registro.
        string logs = string.Concat(Directory.GetFiles(Path.Combine(_pasta.Caminho, "logs"), "*", SearchOption.AllDirectories)
            .Select(f => ReadShared(f)));
        Assert.DoesNotContain(token, logs, StringComparison.Ordinal);

        // E o Agent certo ainda consegue.
        ResultadoDoRecebimento recebido = await Destinatario().ReceberAsync("op_3", Pedido(token, ouvindo, sha256, validade), destino, null,
            CancellationToken.None);
        Assert.Equal(sha256, recebido.Sha256);
    }

    [Fact]
    public async Task Queda_no_meio_retoma_de_onde_parou_com_o_mesmo_sha256()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_4", token, arquivo, sha256, validade);
        remetente.CortarDepoisDe = 1024 * 1024;
        Ouvindo ouvindo = remetente.Abrir();

        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        ResultadoDoRecebimento recebido = await Destinatario().ReceberAsync("op_4", Pedido(token, ouvindo, sha256, validade), destino, null,
            CancellationToken.None);

        Assert.True(recebido.RetomadoDe > 0, $"retomado_de = {recebido.RetomadoDe}");
        Assert.True(recebido.RetomadoDe <= 1024 * 1024);
        Assert.Equal(sha256, recebido.Sha256);
        Assert.Equal(sha256, Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(destino))));
        Assert.Equal(2, remetente.Conexoes);
        Assert.Equal("enviado", await remetente.Terminou.WaitAsync(TimeSpan.FromSeconds(20)));
    }

    [Fact]
    public async Task Parcial_de_uma_volta_anterior_continua_de_onde_parou()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        Directory.CreateDirectory(Path.GetDirectoryName(destino)!);
        byte[] conteudo = File.ReadAllBytes(arquivo);
        File.WriteAllBytes(destino + ".parcial", conteudo[..500_000]);

        await using RemetenteDaTransferencia remetente = Remetente("op_5", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();
        ResultadoDoRecebimento recebido = await Destinatario().ReceberAsync("op_5", Pedido(token, ouvindo, sha256, validade), destino, null,
            CancellationToken.None);

        Assert.Equal(500_000, recebido.RetomadoDe);
        Assert.Equal(conteudo, File.ReadAllBytes(destino));
    }

    [Fact]
    public async Task Arquivo_adulterado_falha_com_integridade_e_o_parcial_e_apagado()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_6", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();

        // Depois de medido e anunciado, alguém muda um byte (o tamanho é o mesmo).
        using (var fluxo = new FileStream(arquivo, FileMode.Open, FileAccess.ReadWrite, FileShare.ReadWrite))
        {
            fluxo.Seek(TamanhoDoArquivo / 2, SeekOrigin.Begin);
            int antes = fluxo.ReadByte();
            fluxo.Seek(-1, SeekOrigin.Current);
            fluxo.WriteByte((byte)(antes ^ 0xFF));
        }

        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_6", Pedido(token, ouvindo, sha256, validade), destino, null, CancellationToken.None));

        Assert.Equal(CodigosDosDados.Integridade, falha.Codigo);
        Assert.False(File.Exists(destino));
        Assert.False(File.Exists(destino + ".parcial"));
    }

    [Fact]
    public async Task Sha256_diferente_do_repassado_pelo_portal_falha_antes_de_receber()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_7", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();

        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_7", Pedido(token, ouvindo, new string('b', 64), validade), destino, null, CancellationToken.None));
        Assert.Equal(CodigosDosDados.Integridade, falha.Codigo);
        Assert.False(File.Exists(destino));
    }

    [Fact]
    public async Task Validade_vencida_nao_abre_e_a_porta_fecha_quando_vence()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();

        await using (RemetenteDaTransferencia vencido = Remetente("op_8", token, arquivo, sha256, DateTimeOffset.UtcNow.AddSeconds(-1)))
        {
            Assert.Equal(CodigosDosDados.TransferenciaVencida, Assert.Throws<FalhaDosDados>(() => vencido.Abrir()).Codigo);
        }

        DateTimeOffset curta = DateTimeOffset.UtcNow.AddSeconds(2);
        await using RemetenteDaTransferencia remetente = Remetente("op_8", token, arquivo, sha256, curta);
        Ouvindo ouvindo = remetente.Abrir();
        Assert.Equal("vencido", await remetente.Terminou.WaitAsync(TimeSpan.FromSeconds(20)));

        // Quem recebe com a validade passada nem tenta.
        string destino = Path.Combine(_pasta.Caminho, "destino", "recebido.backup");
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_8", Pedido(token, ouvindo, sha256, curta), destino, null, CancellationToken.None));
        Assert.Equal(CodigosDosDados.TransferenciaVencida, falha.Codigo);

        // Com validade ainda boa do lado de quem recebe, a porta já fechada não responde.
        FalhaDosDados fechada = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            Destinatario().ReceberAsync("op_8", Pedido(token, ouvindo, sha256, DateTimeOffset.UtcNow.AddMinutes(1)), destino, null,
                CancellationToken.None));
        Assert.Equal(CodigosDosDados.TransferenciaFalhou, fechada.Codigo);
    }

    [Fact]
    public async Task Sem_espaco_no_disco_recusa_antes_de_conectar()
    {
        (string arquivo, string sha256) = CriarArquivo();
        string token = Token();
        DateTimeOffset validade = DateTimeOffset.UtcNow.AddMinutes(5);
        await using RemetenteDaTransferencia remetente = Remetente("op_9", token, arquivo, sha256, validade);
        Ouvindo ouvindo = remetente.Abrir();

        var destinatario = new DestinatarioDaTransferencia(_registro, TimeProvider.System, _ => TamanhoDoArquivo); // menos que o dobro
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() => destinatario.ReceberAsync("op_9",
            Pedido(token, ouvindo, sha256, validade), Path.Combine(_pasta.Caminho, "destino", "recebido.backup"), null, CancellationToken.None));
        Assert.Equal(CodigosDosDados.SemEspaco, falha.Codigo);
        Assert.True(falha.Recusado);
        Assert.Equal(0, remetente.Conexoes);
    }

    [Fact]
    public void Prova_amarra_token_desafio_operacao_e_impressao()
    {
        string token = Token();
        byte[] desafio = RandomNumberGenerator.GetBytes(32);
        string impressao = new('c', 64);
        string prova = ProtocoloDaTransferencia.Prova(token, desafio, "op_1", impressao);

        Assert.Matches("^[0-9a-f]{64}$", prova);
        Assert.True(ProtocoloDaTransferencia.ProvaConfere(token, desafio, "op_1", impressao, prova));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(Token(), desafio, "op_1", impressao, prova));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(token, RandomNumberGenerator.GetBytes(32), "op_1", impressao, prova));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(token, desafio, "op_2", impressao, prova));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(token, desafio, "op_1", new string('d', 64), prova));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(token, desafio, "op_1", impressao, null));
        Assert.False(ProtocoloDaTransferencia.ProvaConfere(token, desafio, "op_1", impressao, "curta"));
    }

    // ------------------------------------------------------------------ apoio

    internal static string Token() =>
        Convert.ToBase64String(RandomNumberGenerator.GetBytes(32)).TrimEnd('=').Replace('+', '-').Replace('/', '_');

    private (string Arquivo, string Sha256) CriarArquivo()
    {
        string arquivo = Path.Combine(_pasta.Caminho, "origem", $"{Guid.NewGuid():N}.backup");
        Directory.CreateDirectory(Path.GetDirectoryName(arquivo)!);
        byte[] conteudo = RandomNumberGenerator.GetBytes(TamanhoDoArquivo);
        File.WriteAllBytes(arquivo, conteudo);
        return (arquivo, Convert.ToHexStringLower(SHA256.HashData(conteudo)));
    }

    private RemetenteDaTransferencia Remetente(string operacao, string token, string arquivo, string sha256, DateTimeOffset validade) =>
        new(operacao, token, arquivo, TamanhoDoArquivo, sha256, validade, porta: 0, "maq-teste", _registro, TimeProvider.System);

    private DestinatarioDaTransferencia Destinatario() =>
        new(_registro, TimeProvider.System) { Reconexoes = 3, PrimeiraEspera = TimeSpan.FromMilliseconds(100) };

    private static TransferenciaDoPedido Pedido(string token, Ouvindo ouvindo, string sha256, DateTimeOffset validade) =>
        new(token, validade, ouvindo.Enderecos, ouvindo.Porta, ouvindo.Impressao, TamanhoDoArquivo, sha256);

    private static string ReadShared(string arquivo)
    {
        using var fluxo = new FileStream(arquivo, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        using var leitor = new StreamReader(fluxo);
        return leitor.ReadToEnd();
    }
}
