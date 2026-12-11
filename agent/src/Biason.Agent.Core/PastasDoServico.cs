using System.Collections.Concurrent;

namespace Biason.Agent.Core;

/// <summary>
/// As pastas de topo que o núcleo cria sozinho na pasta de dados (<c>dados-das-automacoes</c>, <c>quarentena</c>,
/// <c>backups</c>, <c>transferencias</c>). O MSI dá ao serviço só leitura na raiz de <c>ProgramData\Portal Biason</c>:
/// sem a pasta criada pelo instalador, o serviço não consegue criá-la. Então: a pasta de topo, se existe ou dá para
/// criar; senão <c>estado\pastas\&lt;nome&gt;</c> (o serviço escreve em <c>estado</c>). A escolha fica: uma vez em
/// <c>estado\pastas</c>, continua lá, mesmo que um MSI novo crie a de topo depois (os dados não "somem").
/// </summary>
public static class PastasDoServico
{
    private static readonly ConcurrentDictionary<string, string> Escolhidas = new(StringComparer.OrdinalIgnoreCase);

    public static string Pasta(string raiz, string nome) =>
        Escolhidas.GetOrAdd(Path.Combine(Path.GetFullPath(raiz), nome), _ => Escolher(raiz, nome, CriarPasta));

    private static void CriarPasta(string caminho) => Directory.CreateDirectory(caminho);

    /// <param name="criar">Cria a pasta de topo (nos testes, uma que recusa como a raiz do MSI).</param>
    internal static string Escolher(string raiz, string nome, Action<string> criar)
    {
        string recuo = Path.Combine(raiz, "estado", "pastas", nome);
        if (Directory.Exists(recuo))
        {
            return recuo;
        }

        string topo = Path.Combine(raiz, nome);
        if (Directory.Exists(topo))
        {
            return topo;
        }

        try
        {
            criar(topo);
            return topo;
        }
        catch (UnauthorizedAccessException)
        {
            Directory.CreateDirectory(recuo);
            return recuo;
        }
    }
}
