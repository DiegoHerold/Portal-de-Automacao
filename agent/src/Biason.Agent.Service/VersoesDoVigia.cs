using Biason.Agent.Comum;
using Biason.Agent.Confianca;

namespace Biason.Agent.Service;

/// <summary>O núcleo que sobe agora. <see cref="Versao"/> null: o que veio no instalador.</summary>
public sealed record NucleoEscolhido(string Executavel, string? Versao);

/// <summary>O que a observação decidiu num tique.</summary>
public enum DecisaoDaObservacao
{
    Seguir,
    Confirmada,
    VoltarNaoConectou,
    VoltarAutoTesteFalhou,
}

/// <summary>
/// A troca de versão pelo lado do vigia (Fase 4, plano seção 9.2). Antes de cada partida: aplica a troca que o núcleo
/// pediu, confere a assinatura e cada arquivo da versão apontada (S7: o que não confere não roda) e, se ela não
/// confere, volta para a anterior. Com a versão nova de pé, observa: ela tem de conectar ao Portal em
/// <see cref="ConectarEm"/> e ficar de pé até <see cref="ObservarPor"/>; se cair, travar ou não conectar, o vigia
/// volta para a anterior e marca a versão como ruim (o núcleo conta ao Portal, que pausa o anel).
/// </summary>
/// <remarks>
/// Cada passo grava o ponteiro de uma vez; processo morto em qualquer ponto deixa um estado do qual a próxima
/// partida continua (a troca pedida e já aplicada é só apagada; a observação continua pela hora gravada).
/// </remarks>
public sealed class VersoesDoVigia
{
    public const string ChaveDoAgent = "portal-biason";
    public const string NucleoCaiu = "NUCLEO_CAIU";
    public const string NucleoTravou = "NUCLEO_TRAVOU";
    public const string NucleoNaoConectou = "NUCLEO_NAO_CONECTOU";
    public const string AutoTesteFalhou = "AUTO_TESTE_FALHOU";
    public const string NucleoAlterado = "NUCLEO_ALTERADO";

    private readonly ConfiguracaoDoVigia _config;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly string? _versaoDoInstalador;

    public VersoesDoVigia(ConfiguracaoDoVigia config, Registro registro, TimeProvider relogio)
    {
        _config = config;
        _registro = registro;
        _relogio = relogio;
        _versaoDoInstalador = VersaoDoExecutavel(config.Nucleo);
    }

    public TimeSpan ConectarEm => _config.ConectarEm;

    public TimeSpan ObservarPor => _config.ObservarPor;

    private string Dados => _config.PastaDeDados;

    /// <summary>Qual núcleo subir agora (pode mudar o ponteiro: troca pedida, instalador mais novo, versão que não confere).</summary>
    public NucleoEscolhido Escolher()
    {
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        ponteiro = AplicarTrocaPedida(ponteiro);

        // Um instalador mais novo (ou igual) que a versão apontada passa na frente: o ponteiro volta ao do instalador.
        if (ponteiro.Atual is not null && _versaoDoInstalador is not null && VersaoSemVer.EhValida(ponteiro.Atual)
            && VersaoSemVer.Comparar(ponteiro.Atual, _versaoDoInstalador) <= 0)
        {
            _registro.Info("versao.instalador_mais_novo", "o instalador trouxe uma versão igual ou mais nova; ela passa na frente",
                new { apontada = ponteiro.Atual, instalador = _versaoDoInstalador });
            ponteiro = Gravar(ponteiro with { Atual = null, Anterior = null, ObservandoDesde = null, Conectou = false });
        }

        while (ponteiro.Atual is { } atual)
        {
            string? motivo = Conferir(atual);
            if (motivo is null)
            {
                return new NucleoEscolhido(VersoesNoDisco.NucleoDaVersao(Dados, atual), atual);
            }

            _registro.Importante(Nivel.Erro, 2010, "versao.nao_confere", $"A versão {atual} do núcleo não confere ({motivo}); voltando para a anterior",
                new { versao = atual, motivo, anterior = ponteiro.Anterior });
            ponteiro = Voltar(ponteiro, NucleoAlterado);
        }

        return new NucleoEscolhido(_config.Nucleo, null);
    }

    private PonteiroDaVersao AplicarTrocaPedida(PonteiroDaVersao ponteiro)
    {
        string? proxima = VersoesNoDisco.LerProxima(Dados);
        if (proxima is null)
        {
            return ponteiro;
        }

        if (proxima != ponteiro.Atual)
        {
            string? motivo = Conferir(proxima);
            if (motivo is null)
            {
                ponteiro = Gravar(ponteiro with
                {
                    Anterior = ponteiro.Atual,
                    Atual = proxima,
                    ObservandoDesde = _relogio.GetUtcNow(),
                    Conectou = false,
                });
                _registro.Importante(Nivel.Info, 2011, "versao.trocada", $"Portal Biason trocando para a versão {proxima} (em observação)",
                    new { versao = proxima, anterior = ponteiro.Anterior });
                FalharSePedido("ponteiro");
            }
            else
            {
                _registro.Importante(Nivel.Erro, 2010, "versao.nao_confere", $"A versão {proxima} pedida pelo núcleo não confere ({motivo}); continua na atual",
                    new { versao = proxima, motivo, atual = ponteiro.Atual });
                ponteiro = Gravar(ComRuim(ponteiro, proxima, NucleoAlterado));
            }
        }

        VersoesNoDisco.ApagarProxima(Dados);
        return ponteiro;
    }

    /// <summary>A versão atual falhou: vai para a ruim, a anterior volta a ser a atual (ou o núcleo do instalador).</summary>
    public PonteiroDaVersao Voltar(PonteiroDaVersao ponteiro, string codigo)
    {
        if (ponteiro.Atual is null)
        {
            return ponteiro;
        }

        PonteiroDaVersao voltado = Gravar(ComRuim(ponteiro, ponteiro.Atual, codigo) with
        {
            Atual = ponteiro.Anterior,
            Anterior = null,
            ObservandoDesde = null,
            Conectou = false,
        });
        _registro.Importante(Nivel.Aviso, 2012, "versao.voltou", $"Portal Biason voltou da versão {ponteiro.Atual} para {ponteiro.Anterior ?? "a do instalador"} ({codigo})",
            new { versao = ponteiro.Atual, para = ponteiro.Anterior, codigo });
        return voltado;
    }

    /// <summary>O núcleo saiu sem ser pedido: se a versão estava em observação, volta para a anterior.</summary>
    public bool VoltarSeEmObservacao(NucleoEscolhido escolhido, string codigo)
    {
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        if (escolhido.Versao is null || !ponteiro.EmObservacao || ponteiro.Atual != escolhido.Versao)
        {
            return false;
        }

        Voltar(ponteiro, codigo);
        return true;
    }

    /// <summary>Um tique da observação da versão que está de pé.</summary>
    public DecisaoDaObservacao Observar(NucleoEscolhido escolhido)
    {
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        if (escolhido.Versao is null || !ponteiro.EmObservacao || ponteiro.Atual != escolhido.Versao)
        {
            return DecisaoDaObservacao.Seguir;
        }

        DateTimeOffset agora = _relogio.GetUtcNow();
        DateTimeOffset desde = ponteiro.ObservandoDesde!.Value;
        if (!ponteiro.Conectou && VersoesNoDisco.LerConectou(Dados) is { } conectou && conectou.Versao == ponteiro.Atual && conectou.Em >= desde)
        {
            ponteiro = Gravar(ponteiro with { Conectou = true });
            _registro.Info("versao.conectou", "a versão nova conectou ao Portal", new { versao = ponteiro.Atual });
        }

        // O eco (a automação de certificação), se o Portal mandou rodar nesta máquina durante a observação: falhou, volta.
        // Sem eco (não publicado, ou a máquina ocupada), a observação segue só pela conexão e pelo tempo.
        if (VersoesNoDisco.LerAutoTeste(Dados) is { } autoTeste && autoTeste.Versao == ponteiro.Atual && autoTeste.Em >= desde)
        {
            if (!autoTeste.Ok)
            {
                return DecisaoDaObservacao.VoltarAutoTesteFalhou;
            }
        }

        if (!ponteiro.Conectou && agora - desde > ConectarEm)
        {
            return DecisaoDaObservacao.VoltarNaoConectou;
        }

        if (ponteiro.Conectou && agora - desde >= ObservarPor)
        {
            Gravar(ponteiro with { ObservandoDesde = null });
            _registro.Importante(Nivel.Info, 2013, "versao.confirmada", $"Portal Biason {ponteiro.Atual} confirmada depois da observação");
            LimparAntigas(ponteiro.Atual!, ponteiro.Anterior);
            return DecisaoDaObservacao.Confirmada;
        }

        return DecisaoDaObservacao.Seguir;
    }

    /// <summary>null se a versão confere (assinatura e cada arquivo); senão, o motivo.</summary>
    private string? Conferir(string versao)
    {
        if (!VersoesNoDisco.NomeValido(versao) || !VersaoSemVer.EhValida(versao))
        {
            return "nome de versão inválido";
        }

        try
        {
            VersaoInstalada.Conferir(VersoesNoDisco.PastaDaVersao(Dados, versao), LerRaiz(), TipoDePublicacao.Agent, ChaveDoAgent, versao);
            return File.Exists(VersoesNoDisco.NucleoDaVersao(Dados, versao)) ? null : $"falta {VersoesNoDisco.NomeDoNucleo}";
        }
        catch (PublicacaoRecusada ex)
        {
            return ex.Message;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return ex.Message;
        }
    }

    private string? LerRaiz()
    {
        try
        {
            return _config.ArquivoDaRaiz is { } arquivo && File.Exists(arquivo) ? File.ReadAllText(arquivo) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    /// <summary>Fica só a atual e a anterior (e a que estiver sendo preparada, se o núcleo já pediu).</summary>
    private void LimparAntigas(string atual, string? anterior)
    {
        string pasta = VersoesNoDisco.PastaDasVersoes(Dados);
        if (!Directory.Exists(pasta))
        {
            return;
        }

        foreach (string versao in Directory.EnumerateDirectories(pasta).Select(Path.GetFileName).OfType<string>())
        {
            if (!VersoesNoDisco.NomeValido(versao) || versao == atual || versao == anterior || versao == VersoesNoDisco.LerProxima(Dados))
            {
                continue;
            }

            try
            {
                Directory.Delete(Path.Combine(pasta, versao), recursive: true);
                _registro.Info("versao.apagada", "versão antiga apagada", new { versao });
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _registro.Aviso("versao.nao_apagada", "não deu para apagar uma versão antiga", new { versao, erro = ex.Message });
            }
        }
    }

    private PonteiroDaVersao ComRuim(PonteiroDaVersao ponteiro, string versao, string codigo)
    {
        var ruins = ponteiro.Ruins.Where(r => r.Versao != versao).ToList();
        ruins.Add(new VersaoRuim(versao, codigo, _relogio.GetUtcNow()));
        return ponteiro with { Ruins = ruins };
    }

    private PonteiroDaVersao Gravar(PonteiroDaVersao ponteiro)
    {
        VersoesNoDisco.GravarPonteiro(Dados, ponteiro);
        return ponteiro;
    }

    /// <summary>Só nos testes (<c>--falhar-em</c>): o vigia morre de repente neste passo, uma vez.</summary>
    private void FalharSePedido(string passo)
    {
        if (_config.FalharEm != passo)
        {
            return;
        }

        string marca = Path.Combine(Dados, "estado", $"falhou-em-{passo}");
        if (File.Exists(marca))
        {
            return;
        }

        File.WriteAllText(marca, Tempo.Formatar(_relogio.GetUtcNow()));
        _registro.Aviso("teste.falha_injetada", "falha injetada: o vigia morre agora", new { passo });
        // Morte seca (TerminateProcess), como uma queda: o Job Object leva o núcleo junto.
        System.Diagnostics.Process.GetCurrentProcess().Kill();
    }

    private static string? VersaoDoExecutavel(string caminho)
    {
        try
        {
            string? produto = System.Diagnostics.FileVersionInfo.GetVersionInfo(caminho).ProductVersion;
            string? versao = produto?.Split('+')[0];
            return VersaoSemVer.EhValida(versao) ? versao : null;
        }
        catch (FileNotFoundException)
        {
            return null;
        }
    }
}
