using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;

namespace Biason.Agent.Core.Dados;

/// <summary>Acha a versão instalada cujas rotinas de manutenção rodam (outra só nos testes).</summary>
public interface IVersoesParaManutencao
{
    /// <returns><c>null</c>: a versão não está instalada nesta máquina (pacote e venv prontos).</returns>
    /// <exception cref="FalhaDosDados">A pasta da versão não confere com o manifesto assinado e não deu para refazer.</exception>
    Task<VersaoParaManutencao?> LocalizarAsync(string chave, string versao, CancellationToken cancelamento);
}

/// <summary>
/// A versão como a implantação deixou: <c>automacoes\&lt;chave&gt;\&lt;versão&gt;\pacote</c> e o venv marcado como pronto. Antes
/// de rodar, a pasta é conferida de novo com o manifesto assinado do Portal (o mesmo do preparo; nada é baixado se
/// conferir): a rotina roda código do pacote na conta que executa, e só o que foi assinado roda.
/// </summary>
public sealed class VersoesInstaladas(PacotesDeAutomacao pacotes, AmbientesPython python, Func<ISaidaParaOPortal?> saida) : IVersoesParaManutencao
{
    public async Task<VersaoParaManutencao?> LocalizarAsync(string chave, string versao, CancellationToken cancelamento)
    {
        string pasta = Path.Combine(pacotes.PastaDasAutomacoes, chave, versao, PacotesDeAutomacao.PastaDoPacote);
        string venv = AmbientesPython.PastaDoAmbiente(pacotes.PastaDosAmbientes, chave, versao);
        string executavel = Path.Combine(venv, "Scripts", "python.exe");
        if (!Directory.Exists(pasta) || !File.Exists(executavel) || !File.Exists(venv + ".pronto"))
        {
            return null;
        }

        if (saida() is not { Sessao: { } sessao } conectada)
        {
            throw new FalhaDosDados(CodigosDosDados.VersaoNaoInstalada, "sem conexão com o Portal para conferir a versão instalada antes de rodar a rotina",
                recusado: true);
        }

        PacoteInstalado pacote;
        try
        {
            pacote = await pacotes.PrepararAntecipadoAsync(conectada.Https, sessao, chave, versao, cancelamento);
        }
        catch (FalhaDoPacote ex)
        {
            throw new FalhaDosDados(CodigosDosDados.VersaoNaoInstalada, $"a versão {versao} não confere com o manifesto assinado: {ex.Message}", recusado: true);
        }

        if (!python.Pronto(pacote))
        {
            return null;
        }

        return new VersaoParaManutencao(pacote.Pasta, executavel, DescricaoDaVersao.Ler(pacote.Pasta));
    }
}
